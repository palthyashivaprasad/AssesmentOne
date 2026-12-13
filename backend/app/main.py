"""FastAPI Control Plane for the Autonomous AI Product & Engineering Agent."""

from contextlib import asynccontextmanager
import json
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .agent.runtime import process_user_turn
from .config import ROOT_DIR, settings
from .db import get_db, init_db, new_id, record_audit_event, utc_now_iso
from .knowledge.store import add_knowledge_item, search_knowledge, seed_default_knowledge
from .ownership.tracker import record_validation_outcome
from .rbac import require_authorized
from .schemas import (
    ApprovalDecisionRequest,
    BeliefState,
    CaseStatus,
    ConflictResolutionRequest,
    CreateCaseRequest,
    CreateThreadRequest,
    FeedbackRequest,
    FollowUpUpdateRequest,
    KnowledgeIngestRequest,
    PostMessageRequest,
    Role,
    TicketStatusUpdateRequest,
    ValidationOutcomeRequest,
)


def _notify_requester(conn, case_id: str, content: str) -> None:
    """Post a progress update to the original requester's primary thread."""
    thr = conn.execute(
        "SELECT id FROM threads WHERE case_id = ? ORDER BY created_at ASC LIMIT 1",
        (case_id,),
    ).fetchone()
    if not thr:
        return
    conn.execute(
        """
        INSERT INTO messages (
            id, case_id, thread_id, sender_type, sender_name, sender_role, content, tool_trace_json, created_at
        ) VALUES (?, ?, ?, 'system', 'Ownership Tracker', 'system', ?, '[]', ?)
        """,
        (new_id("msg"), case_id, thr["id"], content, utc_now_iso()),
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    conn = get_db()
    try:
        seed_default_knowledge(conn)
    finally:
        conn.close()
    yield


app = FastAPI(
    title="Autonomous AI Product & Engineering Agent",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.allowed_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def db_dep():
    conn = get_db()
    try:
        yield conn
    finally:
        conn.close()


@app.get("/api/health")
def health(conn=Depends(db_dep)) -> dict[str, Any]:
    kn_count = conn.execute("SELECT COUNT(*) AS cnt FROM knowledge_items").fetchone()["cnt"]
    case_count = conn.execute("SELECT COUNT(*) AS cnt FROM cases").fetchone()["cnt"]
    return {
        "status": "ok",
        "llm_mode": "gemini" if settings.gemini_api_key else "deterministic-fallback",
        "fast_model": settings.gemini_fast_model,
        "reasoning_model": settings.gemini_reasoning_model,
        "knowledge_items": kn_count,
        "total_cases": case_count,
    }


@app.get("/api/cases")
def list_cases(conn=Depends(db_dep)) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM cases ORDER BY updated_at DESC").fetchall()
    result = []
    for r in rows:
        belief = json.loads(r["belief_state_json"])
        result.append(
            {
                "id": r["id"],
                "title": r["title"],
                "status": r["status"],
                "classification": belief.get("classification", "unknown"),
                "confidence": belief.get("classification_confidence", 0.0),
                "reporter_name": r["reporter_name"],
                "reporter_role": r["reporter_role"],
                "total_tokens": r["total_tokens"],
                "total_cost_usd": r["total_cost_usd"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
        )
    return result


@app.post("/api/cases")
def create_case(req: CreateCaseRequest, conn=Depends(db_dep)) -> dict[str, Any]:
    try:
        require_authorized(req.reporter_role, "case:create")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    case_id = new_id("case")
    thread_id = new_id("thr")
    now = utc_now_iso()
    belief = BeliefState()

    conn.execute(
        """
        INSERT INTO cases (
            id, title, status, reporter_name, reporter_role, belief_state_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            case_id,
            req.title,
            CaseStatus.GATHERING_CONTEXT.value,
            req.reporter_name,
            req.reporter_role.value,
            belief.model_dump_json(),
            now,
            now,
        ),
    )
    conn.execute(
        """
        INSERT INTO threads (id, case_id, title, stakeholder_name, stakeholder_role, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (thread_id, case_id, req.thread_title, req.reporter_name, req.reporter_role.value, now),
    )
    record_audit_event(
        conn,
        case_id,
        req.reporter_name,
        req.reporter_role.value,
        "case_created",
        {"title": req.title},
    )
    conn.commit()

    turn = process_user_turn(
        conn,
        case_id=case_id,
        thread_id=thread_id,
        content=req.initial_message,
        sender_name=req.reporter_name,
        sender_role=req.reporter_role,
    )
    return {"case": get_case_detail(case_id, conn), "turn": turn}


@app.get("/api/cases/{case_id}")
def get_case_detail(case_id: str, conn=Depends(db_dep)) -> dict[str, Any]:
    case_row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    if not case_row:
        raise HTTPException(status_code=404, detail="Case not found")

    threads = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM threads WHERE case_id = ? ORDER BY created_at ASC", (case_id,)
        ).fetchall()
    ]
    messages = []
    for r in conn.execute(
        "SELECT * FROM messages WHERE case_id = ? ORDER BY created_at ASC", (case_id,)
    ).fetchall():
        d = dict(r)
        d["tool_trace"] = json.loads(d.pop("tool_trace_json") or "[]")
        messages.append(d)

    prds = []
    for r in conn.execute(
        "SELECT * FROM prd_versions WHERE case_id = ? ORDER BY version DESC", (case_id,)
    ).fetchall():
        d = dict(r)
        d["agreed_decisions"] = json.loads(d.pop("agreed_decisions_json") or "[]")
        d["acceptance_criteria"] = json.loads(d.pop("acceptance_criteria_json") or "[]")
        d["success_metrics"] = json.loads(d.pop("success_metrics_json") or "[]")
        prds.append(d)

    conflicts = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM conflicts WHERE case_id = ? ORDER BY created_at DESC", (case_id,)
        ).fetchall()
    ]
    pull_requests = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM pull_requests WHERE case_id = ? ORDER BY created_at DESC", (case_id,)
        ).fetchall()
    ]
    tickets = []
    for r in conn.execute(
        "SELECT * FROM tickets WHERE case_id = ? ORDER BY created_at DESC", (case_id,)
    ).fetchall():
        d = dict(r)
        d["blockers"] = json.loads(d.pop("blockers_json") or "[]")
        d["dependencies"] = json.loads(d.pop("dependencies_json") or "[]")
        tickets.append(d)

    follow_ups = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM follow_ups WHERE case_id = ? ORDER BY created_at DESC", (case_id,)
        ).fetchall()
    ]
    audit_events = []
    for r in conn.execute(
        "SELECT * FROM audit_events WHERE case_id = ? ORDER BY id DESC LIMIT 60", (case_id,)
    ).fetchall():
        d = dict(r)
        d["detail"] = json.loads(d.pop("detail_json") or "{}")
        audit_events.append(d)

    telemetry = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM llm_telemetry WHERE case_id = ? ORDER BY id DESC", (case_id,)
        ).fetchall()
    ]

    return {
        "id": case_row["id"],
        "title": case_row["title"],
        "status": case_row["status"],
        "reporter_name": case_row["reporter_name"],
        "reporter_role": case_row["reporter_role"],
        "belief_state": json.loads(case_row["belief_state_json"]),
        "total_tokens": case_row["total_tokens"],
        "total_cost_usd": case_row["total_cost_usd"],
        "created_at": case_row["created_at"],
        "updated_at": case_row["updated_at"],
        "threads": threads,
        "messages": messages,
        "prd_versions": prds,
        "conflicts": conflicts,
        "pull_requests": pull_requests,
        "tickets": tickets,
        "follow_ups": follow_ups,
        "audit_events": audit_events,
        "telemetry": telemetry,
    }


@app.post("/api/cases/{case_id}/threads")
def create_thread(case_id: str, req: CreateThreadRequest, conn=Depends(db_dep)) -> dict[str, Any]:
    if not conn.execute("SELECT id FROM cases WHERE id = ?", (case_id,)).fetchone():
        raise HTTPException(status_code=404, detail="Case not found")
    tid = new_id("thr")
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO threads (id, case_id, title, stakeholder_name, stakeholder_role, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (tid, case_id, req.title, req.stakeholder_name, req.stakeholder_role.value, now),
    )
    record_audit_event(
        conn,
        case_id,
        req.stakeholder_name,
        req.stakeholder_role.value,
        "thread_created",
        {"thread_id": tid, "title": req.title},
    )
    conn.commit()
    return {
        "id": tid,
        "case_id": case_id,
        "title": req.title,
        "stakeholder_name": req.stakeholder_name,
        "stakeholder_role": req.stakeholder_role.value,
        "created_at": now,
    }


@app.post("/api/cases/{case_id}/messages")
def post_message(case_id: str, req: PostMessageRequest, conn=Depends(db_dep)) -> dict[str, Any]:
    try:
        require_authorized(req.sender_role, "case:message")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    thread_id = req.thread_id
    if not thread_id:
        row = conn.execute(
            "SELECT id FROM threads WHERE case_id = ? ORDER BY created_at ASC LIMIT 1", (case_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="No thread found for case")
        thread_id = row["id"]

    turn = process_user_turn(
        conn,
        case_id=case_id,
        thread_id=thread_id,
        content=req.content,
        sender_name=req.sender_name,
        sender_role=req.sender_role,
    )
    return {"case": get_case_detail(case_id, conn), "turn": turn}


@app.post("/api/cases/{case_id}/prs/{pr_id}/decide")
def decide_pr(
    case_id: str, pr_id: str, req: ApprovalDecisionRequest, conn=Depends(db_dep)
) -> dict[str, Any]:
    try:
        require_authorized(req.actor_role, "approval:pr_merge")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    pr = conn.execute(
        "SELECT * FROM pull_requests WHERE id = ? AND case_id = ?", (pr_id, case_id)
    ).fetchone()
    if not pr:
        raise HTTPException(status_code=404, detail="Pull request not found")

    now = utc_now_iso()
    new_pr_status = "approved_merged" if req.decision == "approved" else "rejected"
    new_case_status = CaseStatus.VALIDATING.value if req.decision == "approved" else CaseStatus.INVESTIGATING.value

    conn.execute(
        """
        UPDATE pull_requests
        SET status = ?, reviewed_by = ?, review_comment = ?, reviewed_at = ?
        WHERE id = ?
        """,
        (new_pr_status, req.actor_name, req.comment, now, pr_id),
    )
    conn.execute(
        "UPDATE cases SET status = ?, updated_at = ? WHERE id = ?",
        (new_case_status, now, case_id),
    )
    conn.execute(
        "UPDATE follow_ups SET status = 'resolved', updated_at = ? WHERE case_id = ? AND reason = ?",
        (now, case_id, f"pr_review:{pr_id}"),
    )
    record_audit_event(
        conn,
        case_id,
        req.actor_name,
        req.actor_role.value,
        f"pr_{req.decision}",
        {"pr_id": pr_id, "comment": req.comment},
    )
    _notify_requester(
        conn,
        case_id,
        f"**Progress Update:** Pull Request `{pr_id}` was **{new_pr_status}** by **{req.actor_name}** ({req.actor_role.value}). Case status is now `{new_case_status}`.",
    )
    conn.commit()
    return get_case_detail(case_id, conn)


@app.post("/api/cases/{case_id}/prds/{prd_id}/decide")
def decide_prd(
    case_id: str, prd_id: str, req: ApprovalDecisionRequest, conn=Depends(db_dep)
) -> dict[str, Any]:
    try:
        require_authorized(req.actor_role, "approval:prd_signoff")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    prd = conn.execute(
        "SELECT * FROM prd_versions WHERE id = ? AND case_id = ?", (prd_id, case_id)
    ).fetchone()
    if not prd:
        raise HTTPException(status_code=404, detail="PRD version not found")
    if prd["status"] == "conflict_hold":
        raise HTTPException(
            status_code=409,
            detail="Cannot approve PRD while unresolved stakeholder conflicts exist.",
        )

    now = utc_now_iso()
    new_prd_status = "approved" if req.decision == "approved" else "draft"
    new_case_status = CaseStatus.IN_DELIVERY.value if req.decision == "approved" else CaseStatus.GATHERING_CONTEXT.value
    conn.execute(
        "UPDATE prd_versions SET status = ?, approved_by = ? WHERE id = ?",
        (new_prd_status, req.actor_name if req.decision == "approved" else None, prd_id),
    )
    conn.execute(
        "UPDATE cases SET status = ?, updated_at = ? WHERE id = ?",
        (new_case_status, now, case_id),
    )
    if req.decision == "approved":
        conn.execute(
            "UPDATE tickets SET status = 'in_progress', blockers_json = '[]', dependencies_json = '[]', updated_at = ? WHERE case_id = ?",
            (now, case_id),
        )
    conn.execute(
        "UPDATE follow_ups SET status = 'resolved', updated_at = ? WHERE case_id = ? AND reason = ?",
        (now, case_id, f"prd_signoff:{prd_id}"),
    )
    record_audit_event(
        conn,
        case_id,
        req.actor_name,
        req.actor_role.value,
        f"prd_{req.decision}",
        {"prd_id": prd_id, "comment": req.comment},
    )
    _notify_requester(
        conn,
        case_id,
        f"**Progress Update:** PRD v{prd['version']} (`{prd_id}`) was **{new_prd_status}** by **{req.actor_name}**. Case status is now `{new_case_status}`.",
    )
    conn.commit()
    return get_case_detail(case_id, conn)


@app.post("/api/cases/{case_id}/conflicts/{conflict_id}/resolve")
def resolve_conflict(
    case_id: str, conflict_id: str, req: ConflictResolutionRequest, conn=Depends(db_dep)
) -> dict[str, Any]:
    try:
        require_authorized(req.actor_role, "approval:conflict_resolve")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    conf = conn.execute(
        "SELECT * FROM conflicts WHERE id = ? AND case_id = ?", (conflict_id, case_id)
    ).fetchone()
    if not conf:
        raise HTTPException(status_code=404, detail="Conflict not found")

    if req.chosen_option == "A":
        resolution_text = f"Adopted {conf['stakeholder_a']}: {conf['statement_a']}"
    elif req.chosen_option == "B":
        resolution_text = f"Adopted {conf['stakeholder_b']}: {conf['statement_b']}"
    else:
        resolution_text = req.merged_decision or req.rationale or "Merged stakeholder compromise"

    now = utc_now_iso()
    conn.execute(
        """
        UPDATE conflicts
        SET status = 'resolved', resolution = ?, resolved_by = ?, resolved_at = ?
        WHERE id = ?
        """,
        (resolution_text, req.actor_name, now, conflict_id),
    )
    conn.execute(
        "UPDATE follow_ups SET status = 'resolved', updated_at = ? WHERE case_id = ? AND reason = ?",
        (now, case_id, f"conflict:{conflict_id}"),
    )

    # Evolve PRD to a new version preserving all prior agreed decisions + adding conflict resolution
    latest = conn.execute(
        "SELECT * FROM prd_versions WHERE case_id = ? ORDER BY version DESC LIMIT 1",
        (case_id,),
    ).fetchone()
    if latest:
        agreed = json.loads(latest["agreed_decisions_json"] or "[]")
        agreed.append(f"Conflict resolved ({conf['topic']}): {resolution_text}")
        new_prd_id = new_id("prd")
        conn.execute(
            """
            INSERT INTO prd_versions (
                id, case_id, version, status, content_md, agreed_decisions_json,
                acceptance_criteria_json, success_metrics_json, created_at
            ) VALUES (?, ?, ?, 'pending_approval', ?, ?, ?, ?, ?)
            """,
            (
                new_prd_id,
                case_id,
                int(latest["version"]) + 1,
                latest["content_md"] + f"\n\n## Conflict Resolution ({conf['topic']})\n- {resolution_text}\n",
                json.dumps(agreed),
                latest["acceptance_criteria_json"],
                latest["success_metrics_json"],
                now,
            ),
        )
    conn.execute(
        "UPDATE cases SET status = ?, updated_at = ? WHERE id = ?",
        (CaseStatus.AWAITING_APPROVAL.value, now, case_id),
    )
    record_audit_event(
        conn,
        case_id,
        req.actor_name,
        req.actor_role.value,
        "conflict_resolved",
        {"conflict_id": conflict_id, "resolution": resolution_text},
    )
    _notify_requester(
        conn,
        case_id,
        f"**Progress Update:** Conflict `{conflict_id}` (*{conf['topic']}*) resolved by **{req.actor_name}**: {resolution_text}",
    )
    conn.commit()
    return get_case_detail(case_id, conn)


@app.post("/api/cases/{case_id}/tickets/{ticket_id}/status")
def update_ticket_status_endpoint(
    case_id: str, ticket_id: str, req: TicketStatusUpdateRequest, conn=Depends(db_dep)
) -> dict[str, Any]:
    tkt = conn.execute(
        "SELECT * FROM tickets WHERE id = ? AND case_id = ?", (ticket_id, case_id)
    ).fetchone()
    if not tkt:
        raise HTTPException(status_code=404, detail="Ticket not found")
    now = utc_now_iso()
    blockers = json.loads(tkt["blockers_json"] or "[]")
    if req.blocker.strip() and req.blocker.strip() not in blockers:
        blockers.append(req.blocker.strip())
    if req.status in ("in_progress", "delivered"):
        blockers = []
    conn.execute(
        "UPDATE tickets SET status = ?, blockers_json = ?, updated_at = ? WHERE id = ?",
        (req.status, json.dumps(blockers), now, ticket_id),
    )
    if req.status == "delivered":
        conn.execute(
            "UPDATE cases SET status = ?, updated_at = ? WHERE id = ?",
            (CaseStatus.VALIDATING.value, now, case_id),
        )
    record_audit_event(
        conn,
        case_id,
        req.actor_name,
        req.actor_role.value,
        "ticket_status_updated",
        {"ticket_id": ticket_id, "status": req.status, "blocker": req.blocker},
    )
    _notify_requester(
        conn,
        case_id,
        f"**Progress Update:** Ticket `{ticket_id}` moved to **`{req.status}`** by **{req.actor_name}**"
        + (f" (Blocker: {req.blocker})" if req.blocker.strip() else "."),
    )
    conn.commit()
    return get_case_detail(case_id, conn)


@app.post("/api/cases/{case_id}/followups/{follow_up_id}/resolve")
def update_follow_up_endpoint(
    case_id: str, follow_up_id: str, req: FollowUpUpdateRequest, conn=Depends(db_dep)
) -> dict[str, Any]:
    fup = conn.execute(
        "SELECT * FROM follow_ups WHERE id = ? AND case_id = ?", (follow_up_id, case_id)
    ).fetchone()
    if not fup:
        raise HTTPException(status_code=404, detail="Follow-up not found")
    now = utc_now_iso()
    conn.execute(
        "UPDATE follow_ups SET status = ?, updated_at = ? WHERE id = ?",
        (req.status, now, follow_up_id),
    )
    record_audit_event(
        conn,
        case_id,
        req.actor_name,
        req.actor_role.value,
        "follow_up_updated",
        {"follow_up_id": follow_up_id, "status": req.status, "note": req.note},
    )
    conn.commit()
    return get_case_detail(case_id, conn)


@app.post("/api/cases/{case_id}/validate")
def validate_closure(
    case_id: str, req: ValidationOutcomeRequest, conn=Depends(db_dep)
) -> dict[str, Any]:
    try:
        require_authorized(req.actor_role, "case:validate_closure")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    result = record_validation_outcome(
        conn,
        case_id=case_id,
        actor_name=req.actor_name,
        actor_role=req.actor_role,
        resolved_successfully=req.resolved_successfully,
        notes=req.notes,
    )
    _notify_requester(
        conn,
        case_id,
        f"**Validation Outcome:** Case marked **`{result['status']}`** by **{req.actor_name}**"
        + (f" — {req.notes}" if req.notes else "."),
    )
    conn.commit()
    return {"validation": result, "case": get_case_detail(case_id, conn)}


@app.post("/api/cases/{case_id}/feedback")
def submit_feedback(case_id: str, req: FeedbackRequest, conn=Depends(db_dep)) -> dict[str, Any]:
    kid = add_knowledge_item(
        conn,
        title=f"Human Feedback on {case_id} ({req.actor_role.value})",
        kind="feedback",
        content=req.correction,
        tags=[case_id, req.actor_role.value, req.applies_to_category.value if req.applies_to_category else "general"],
        status="active",
    )
    record_audit_event(
        conn,
        case_id,
        req.actor_name,
        req.actor_role.value,
        "human_feedback_recorded",
        {"knowledge_id": kid, "correction": req.correction},
    )
    conn.commit()
    return {"knowledge_id": kid, "status": "learned"}


@app.get("/api/knowledge")
def list_or_search_knowledge(q: str = "", conn=Depends(db_dep)) -> list[dict[str, Any]]:
    if q.strip():
        return search_knowledge(conn, q.strip(), limit=15)
    rows = conn.execute("SELECT * FROM knowledge_items ORDER BY created_at DESC").fetchall()
    return [
        {
            "id": r["id"],
            "title": r["title"],
            "kind": r["kind"],
            "status": r["status"],
            "content": r["content"],
            "tags": json.loads(r["tags_json"]),
        }
        for r in rows
    ]


@app.post("/api/knowledge")
def ingest_knowledge(req: KnowledgeIngestRequest, conn=Depends(db_dep)) -> dict[str, Any]:
    try:
        require_authorized(req.actor_role, "knowledge:ingest")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    kid = add_knowledge_item(
        conn, title=req.title, kind=req.kind, content=req.content, tags=req.tags, status=req.status
    )
    conn.commit()
    return {"id": kid, "status": "ingested"}


@app.get("/api/telemetry/summary")
def telemetry_summary(conn=Depends(db_dep)) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT model,
               COUNT(*) AS calls,
               COALESCE(SUM(input_tokens), 0) AS input_tokens,
               COALESCE(SUM(output_tokens), 0) AS output_tokens,
               ROUND(COALESCE(SUM(cost_usd), 0), 6) AS total_cost_usd,
               ROUND(COALESCE(AVG(latency_ms), 0), 2) AS avg_latency_ms
        FROM llm_telemetry
        GROUP BY model
        """
    ).fetchall()
    return {"by_model": [dict(r) for r in rows]}


@app.get("/api/evals/latest")
def get_latest_evals() -> dict[str, Any]:
    results_path = ROOT_DIR / "evals" / "results" / "latest.json"
    if not results_path.exists():
        return {"status": "not_run", "summary": None, "cases": []}
    return json.loads(results_path.read_text(encoding="utf-8"))


@app.post("/api/evals/run")
def run_evals_endpoint() -> dict[str, Any]:
    from evals.run_evals import run_evaluation_suite

    return run_evaluation_suite()
