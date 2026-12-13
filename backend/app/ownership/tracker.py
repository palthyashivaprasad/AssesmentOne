"""Ownership lifecycle: ticket tracking, follow-ups, validation, and reopening."""

import json
import sqlite3
from typing import Any

from ..db import new_id, record_audit_event, utc_now_iso
from ..knowledge.store import add_knowledge_item
from ..schemas import CaseStatus, Role


def create_ticket(
    conn: sqlite3.Connection,
    case_id: str,
    ticket_type: str,
    title: str,
    description: str,
    assignee_team: str,
    priority: str = "P1",
    blockers: list[str] | None = None,
    dependencies: list[str] | None = None,
) -> dict[str, Any]:
    tid = new_id("tkt")
    now = utc_now_iso()
    status = "blocked" if blockers else "open"
    conn.execute(
        """
        INSERT INTO tickets (
            id, case_id, ticket_type, title, description, assignee_team, priority,
            status, blockers_json, dependencies_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            tid,
            case_id,
            ticket_type,
            title,
            description,
            assignee_team,
            priority,
            status,
            json.dumps(blockers or []),
            json.dumps(dependencies or []),
            now,
            now,
        ),
    )
    record_audit_event(
        conn,
        case_id,
        "AI Agent",
        "system",
        "ticket_created",
        {"ticket_id": tid, "ticket_type": ticket_type, "priority": priority, "status": status},
    )
    return {
        "id": tid,
        "case_id": case_id,
        "ticket_type": ticket_type,
        "title": title,
        "assignee_team": assignee_team,
        "priority": priority,
        "status": status,
        "blockers": blockers or [],
        "dependencies": dependencies or [],
    }


def create_follow_up(
    conn: sqlite3.Connection,
    case_id: str,
    target_stakeholder: str,
    target_role: str,
    reason: str,
    message: str,
) -> dict[str, Any]:
    fid = new_id("fup")
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO follow_ups (
            id, case_id, target_stakeholder, target_role, reason, message, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)
        """,
        (fid, case_id, target_stakeholder, target_role, reason, message, now, now),
    )
    record_audit_event(
        conn,
        case_id,
        "AI Agent",
        "system",
        "follow_up_scheduled",
        {"follow_up_id": fid, "target": target_stakeholder, "reason": reason},
    )
    return {
        "id": fid,
        "target_stakeholder": target_stakeholder,
        "target_role": target_role,
        "reason": reason,
        "message": message,
        "status": "pending",
    }


def run_ownership_sweep(conn: sqlite3.Connection, case_id: str) -> list[dict[str, Any]]:
    """Inspect pending approvals, conflicts, and blockers and generate missing follow-ups."""
    created: list[dict[str, Any]] = []
    existing_reasons = {
        r["reason"]
        for r in conn.execute(
            "SELECT reason FROM follow_ups WHERE case_id = ? AND status IN ('pending', 'sent')",
            (case_id,),
        ).fetchall()
    }

    open_prs = conn.execute(
        "SELECT id, title FROM pull_requests WHERE case_id = ? AND status = 'open_pending_review'",
        (case_id,),
    ).fetchall()
    for pr in open_prs:
        reason = f"pr_review:{pr['id']}"
        if reason not in existing_reasons:
            created.append(
                create_follow_up(
                    conn,
                    case_id,
                    "Engineering Reviewer",
                    Role.ENGINEER.value,
                    reason,
                    f"Pull request {pr['id']} ({pr['title']}) is awaiting human engineering review and merge approval.",
                )
            )

    pending_prds = conn.execute(
        "SELECT id, version FROM prd_versions WHERE case_id = ? AND status = 'pending_approval'",
        (case_id,),
    ).fetchall()
    for prd in pending_prds:
        reason = f"prd_signoff:{prd['id']}"
        if reason not in existing_reasons:
            created.append(
                create_follow_up(
                    conn,
                    case_id,
                    "Product Manager",
                    Role.PRODUCT_MANAGER.value,
                    reason,
                    f"PRD v{prd['version']} ({prd['id']}) is ready for stakeholder sign-off.",
                )
            )

    open_conflicts = conn.execute(
        "SELECT id, topic, stakeholder_a, stakeholder_b FROM conflicts WHERE case_id = ? AND status = 'open'",
        (case_id,),
    ).fetchall()
    for c in open_conflicts:
        reason = f"conflict:{c['id']}"
        if reason not in existing_reasons:
            created.append(
                create_follow_up(
                    conn,
                    case_id,
                    f"{c['stakeholder_a']} & {c['stakeholder_b']}",
                    Role.PRODUCT_MANAGER.value,
                    reason,
                    f"Unresolved requirement conflict on '{c['topic']}'. Awaiting arbitration before finalizing PRD/delivery.",
                )
            )

    return created


def record_validation_outcome(
    conn: sqlite3.Connection,
    case_id: str,
    actor_name: str,
    actor_role: Role,
    resolved_successfully: bool,
    notes: str,
) -> dict[str, Any]:
    """Validate whether delivered resolution solved the original issue; reopen if failed."""
    now = utc_now_iso()
    case_row = conn.execute("SELECT title, status, belief_state_json FROM cases WHERE id = ?", (case_id,)).fetchone()
    if not case_row:
        raise ValueError(f"Case {case_id} not found")

    if resolved_successfully:
        conn.execute(
            "UPDATE cases SET status = ?, updated_at = ? WHERE id = ?",
            (CaseStatus.CLOSED.value, now, case_id),
        )
        conn.execute(
            "UPDATE tickets SET status = 'closed', updated_at = ? WHERE case_id = ?",
            (now, case_id),
        )
        conn.execute(
            "UPDATE follow_ups SET status = 'resolved', updated_at = ? WHERE case_id = ?",
            (now, case_id),
        )
        belief = json.loads(case_row["belief_state_json"])
        if belief.get("classification") == "bug":
            add_knowledge_item(
                conn,
                title=f"Resolved Case {case_id}: {case_row['title']}",
                kind="resolved_bug",
                content=f"Validated closure by {actor_name}. Rationale: {belief.get('classification_rationale', '')}. Notes: {notes}",
                tags=["resolved", "validated", case_id],
                status="active",
            )
        record_audit_event(
            conn,
            case_id,
            actor_name,
            actor_role.value,
            "case_validated_closed",
            {"notes": notes},
        )
        return {"case_id": case_id, "status": CaseStatus.CLOSED.value, "reopened": False}

    # Unsuccessful validation -> Reopen case and tickets
    conn.execute(
        "UPDATE cases SET status = ?, updated_at = ? WHERE id = ?",
        (CaseStatus.REOPENED.value, now, case_id),
    )
    conn.execute(
        "UPDATE tickets SET status = 'reopened', updated_at = ? WHERE case_id = ?",
        (now, case_id),
    )
    fup = create_follow_up(
        conn,
        case_id,
        "On-Call Engineering & Requester",
        Role.ENGINEER.value,
        f"reopened:{now}",
        f"Validation failed according to {actor_name}: {notes or 'Issue still reproduces.'} Reopening investigation.",
    )
    record_audit_event(
        conn,
        case_id,
        actor_name,
        actor_role.value,
        "case_reopened",
        {"notes": notes, "follow_up_id": fup["id"]},
    )
    return {"case_id": case_id, "status": CaseStatus.REOPENED.value, "reopened": True, "follow_up": fup}
