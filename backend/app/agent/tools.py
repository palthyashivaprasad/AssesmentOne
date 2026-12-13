"""RBAC-checked autonomous tools for investigation, sandbox patching, PRDs, and ownership."""

import difflib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from typing import Any

from ..config import ROOT_DIR, settings
from ..db import new_id, record_audit_event, utc_now_iso
from ..knowledge.store import search_knowledge
from ..ownership.tracker import create_follow_up, create_ticket
from ..rbac import require_authorized
from ..schemas import (
    BeliefState,
    CaseStatus,
    ClassificationRevision,
    Hypothesis,
    KnownFact,
    RequestCategory,
    Role,
)

# Ensure repo root (containing sandbox_app) is importable regardless of cwd
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sandbox_app.src.collections_service import get_daily_collection_summary  # noqa: E402
from sandbox_app.src.db import get_connection as get_ops_conn, init_and_seed_db  # noqa: E402
from sandbox_app.src.dialer_policy import can_place_call  # noqa: E402
from sandbox_app.src.sla_calculator import calculate_retry_delay_seconds  # noqa: E402
from sandbox_app.src.whatsapp_notifier import get_whatsapp_delivery_health  # noqa: E402


def _as_str_list(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, str):
        return [val] if val.strip() else []
    if isinstance(val, list):
        return [str(x) for x in val if str(x).strip()]
    return [str(val)]


def _sandbox_root() -> Path:
    return Path(settings.sandbox_root).resolve()


def _safe_sandbox_path(relative_path: str) -> Path:
    root = _sandbox_root()
    target = (root / relative_path).resolve()
    if root not in target.parents and target != root:
        raise PermissionError(f"Path traversal blocked: {relative_path}")
    return target


def _ensure_ops_db() -> Path:
    db_path = _sandbox_root() / "data" / "pulsecollect.db"
    if not db_path.exists():
        init_and_seed_db(db_path)
    return db_path


class ToolContext:
    def __init__(
        self,
        conn: sqlite3.Connection,
        case_id: str,
        actor_name: str,
        actor_role: Role,
        belief: BeliefState,
    ):
        self.conn = conn
        self.case_id = case_id
        self.actor_name = actor_name
        self.actor_role = actor_role
        self.belief = belief
        self.trace: list[dict[str, Any]] = []
        self.proposed_case_status: CaseStatus | None = None

    def run_tool(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        allowed = True
        try:
            result = self._dispatch(tool_name, args)
            summary = result.get("summary") or json.dumps(result)[:220]
        except PermissionError as exc:
            allowed = False
            result = {"ok": False, "error": str(exc), "summary": str(exc)}
            summary = str(exc)
        except Exception as exc:
            result = {"ok": False, "error": str(exc), "summary": f"Tool error: {exc}"}
            summary = f"Tool error: {exc}"
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        self.trace.append(
            {
                "tool_name": tool_name,
                "args": args,
                "allowed": allowed,
                "summary": summary,
                "duration_ms": duration_ms,
            }
        )
        record_audit_event(
            self.conn,
            self.case_id,
            "AI Agent",
            self.actor_role.value,
            f"tool:{tool_name}",
            {"args": args, "allowed": allowed, "summary": summary, "duration_ms": duration_ms},
        )
        return result

    def _dispatch(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "search_knowledge_base":
            query = str(args.get("query", ""))
            hits = search_knowledge(self.conn, query, limit=int(args.get("limit", 5)))
            return {
                "ok": True,
                "hits": hits,
                "summary": f"Found {len(hits)} knowledge items for '{query[:40]}'",
            }

        if tool_name == "read_sandbox_logs":
            require_authorized(self.actor_role, "tool:read_logs")
            log_path = _safe_sandbox_path("data/app.log")
            if not log_path.exists():
                return {"ok": False, "lines": [], "summary": "No app.log found"}
            keyword = str(args.get("keyword", "")).lower()
            limit = int(args.get("limit", 25))
            lines = log_path.read_text(encoding="utf-8").splitlines()
            if keyword:
                lines = [ln for ln in lines if keyword in ln.lower()]
            selected = lines[-limit:]
            return {
                "ok": True,
                "lines": selected,
                "summary": f"Read {len(selected)} log line(s) matching '{keyword or '*'}'",
            }

        if tool_name == "query_ops_database":
            require_authorized(self.actor_role, "tool:query_ops_db")
            query_name = str(args.get("query_name", "collection_reconciliation"))
            date_str = str(args.get("date_str", "2026-12-12"))
            db_path = _ensure_ops_db()
            ops = get_ops_conn(db_path)
            try:
                if query_name == "collection_reconciliation":
                    rows = ops.execute(
                        """
                        SELECT status, COUNT(*) AS count, COALESCE(SUM(amount), 0) AS total_amount
                        FROM payments WHERE payment_date = ?
                        GROUP BY status
                        """,
                        (date_str,),
                    ).fetchall()
                    ledger = ops.execute(
                        "SELECT COALESCE(SUM(net_collected), 0) AS ledger_total FROM loan_ledger WHERE last_reconciled_date = ?",
                        (date_str,),
                    ).fetchone()
                    return {
                        "ok": True,
                        "payment_breakdown": [dict(r) for r in rows],
                        "ledger_total": float(ledger["ledger_total"]),
                        "summary": f"Queried payment status breakdown vs ledger_total={ledger['ledger_total']}",
                    }
                if query_name == "blocked_calls":
                    rows = ops.execute(
                        "SELECT agent_id, customer_id, customer_timezone, local_hour, status, block_reason FROM call_attempts"
                    ).fetchall()
                    return {
                        "ok": True,
                        "call_attempts": [dict(r) for r in rows],
                        "summary": f"Retrieved {len(rows)} call attempt record(s)",
                    }
                if query_name == "dialer_config":
                    rows = ops.execute("SELECT key, value, updated_by FROM dialer_config").fetchall()
                    return {
                        "ok": True,
                        "config": [dict(r) for r in rows],
                        "summary": f"Retrieved {len(rows)} dialer_config entries",
                    }
                if query_name == "whatsapp_health":
                    health = get_whatsapp_delivery_health(ops)
                    return {
                        "ok": True,
                        **health,
                        "summary": f"Active WhatsApp template={health.get('active_template')}",
                    }
                raise ValueError(f"Unsupported query_name: {query_name}")
            finally:
                ops.close()

        if tool_name == "read_sandbox_code":
            require_authorized(self.actor_role, "tool:read_code")
            rel = str(args.get("relative_path", ""))
            path = _safe_sandbox_path(rel)
            if not path.is_file():
                return {"ok": False, "error": f"File not found: {rel}", "summary": f"Missing {rel}"}
            content = path.read_text(encoding="utf-8")
            return {
                "ok": True,
                "relative_path": rel,
                "content": content[:6000],
                "summary": f"Read {rel} ({len(content.splitlines())} lines)",
            }

        if tool_name == "reproduce_sandbox_issue":
            require_authorized(self.actor_role, "tool:reproduce_bug")
            target = str(args.get("target", "collections"))
            db_path = _ensure_ops_db()
            ops = get_ops_conn(db_path)
            try:
                if target == "collections":
                    summary_obj = get_daily_collection_summary(ops, "2026-12-12")
                    return {
                        "ok": True,
                        "reproduced": summary_obj.discrepancy != 0.0,
                        "dashboard_total": summary_obj.total_amount,
                        "ledger_total": summary_obj.ledger_total,
                        "discrepancy": summary_obj.discrepancy,
                        "reversed_count": summary_obj.reversed_count,
                        "summary": (
                            f"Reproduced dashboard discrepancy: dashboard={summary_obj.total_amount} "
                            f"vs ledger={summary_obj.ledger_total} (diff={summary_obj.discrepancy})"
                        ),
                    }
                if target == "dialer_7pm":
                    from datetime import datetime, timezone

                    decision = can_place_call(
                        ops, "Asia/Kolkata", datetime(2026, 12, 12, 13, 45, tzinfo=timezone.utc)
                    )
                    return {
                        "ok": True,
                        "reproduced": not decision.allowed,
                        "allowed": decision.allowed,
                        "reason_code": decision.reason_code,
                        "policy_id": decision.policy_id,
                        "message": decision.message,
                        "summary": f"Reproduced 7 PM block: {decision.reason_code} ({decision.policy_id})",
                    }
                if target == "sla_retry":
                    plan = calculate_retry_delay_seconds(1, "BUSY_LINE")
                    return {
                        "ok": True,
                        "reproduced": True,
                        "attempt_1_busy_line_seconds": plan.delay_seconds,
                        "summary": f"Reproduced BUSY_LINE attempt 1 retry delay={plan.delay_seconds}s",
                    }
                if target == "whatsapp":
                    health = get_whatsapp_delivery_health(ops)
                    return {
                        "ok": True,
                        "reproduced": True,
                        **health,
                        "summary": f"Reproduced WhatsApp template check: active={health.get('active_template')}",
                    }
                if target == "reports":
                    from sandbox_app.src.report_exporter import export_settled_payments_csv

                    csv_preview = export_settled_payments_csv(ops, "2026-12-12")
                    return {
                        "ok": True,
                        "reproduced": True,
                        "csv_rows": len(csv_preview.strip().splitlines()) - 1,
                        "summary": "Verified existing CSV export capability in report_exporter.py",
                    }
                return {"ok": False, "summary": f"Unknown reproduction target: {target}"}
            finally:
                ops.close()

        if tool_name == "stage_patch_and_run_tests":
            require_authorized(self.actor_role, "tool:sandbox_patch_and_test")
            rel = str(args.get("relative_path", ""))
            target_snippet = str(args.get("target_snippet", ""))
            replacement_snippet = str(args.get("replacement_snippet", ""))
            pr_title = str(args.get("pr_title", "Autonomous sandbox fix"))
            hypothesis_id = str(args.get("hypothesis_id", ""))
            test_target = str(args.get("test_target", "sandbox_app/tests"))

            # Verify target file stays within sandbox_app
            orig_file = _safe_sandbox_path(rel)
            if not orig_file.is_file():
                return {"ok": False, "summary": f"Target file not found: {rel}"}

            with tempfile.TemporaryDirectory(prefix=f"sbx_{self.case_id}_") as tmp_dir:
                tmp_root = Path(tmp_dir)
                isolated_sandbox = tmp_root / "sandbox_app"
                shutil.copytree(_sandbox_root(), isolated_sandbox)
                patched_file = (isolated_sandbox / rel).resolve()
                original_text = patched_file.read_text(encoding="utf-8")

                if target_snippet not in original_text:
                    return {
                        "ok": False,
                        "tests_passed": False,
                        "summary": f"Target snippet not found in {rel}",
                    }

                new_text = original_text.replace(target_snippet, replacement_snippet, 1)
                patched_file.write_text(new_text, encoding="utf-8")

                diff_lines = list(
                    difflib.unified_diff(
                        original_text.splitlines(),
                        new_text.splitlines(),
                        fromfile=f"a/sandbox_app/{rel}",
                        tofile=f"b/sandbox_app/{rel}",
                        lineterm="",
                    )
                )
                diff_text = "\n".join(diff_lines)

                env = os.environ.copy()
                env["PYTHONPATH"] = str(tmp_root)
                proc = subprocess.run(
                    [sys.executable, "-m", "pytest", test_target, "-v"],
                    cwd=str(tmp_root),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                test_output = (proc.stdout + "\n" + proc.stderr).strip()
                passed = proc.returncode == 0

                if hypothesis_id:
                    for h in self.belief.hypotheses:
                        if h.id == hypothesis_id:
                            h.status = "confirmed" if passed else "refuted"
                            h.evidence = test_output[-600:]

                if passed:
                    pr_id = new_id("pr")
                    branch = f"ai-fix/{self.case_id}"
                    self.conn.execute(
                        """
                        INSERT INTO pull_requests (
                            id, case_id, title, branch_name, target_file, diff_text,
                            test_summary, status, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open_pending_review', ?)
                        """,
                        (
                            pr_id,
                            self.case_id,
                            pr_title,
                            branch,
                            f"sandbox_app/{rel}",
                            diff_text,
                            test_output[-1500:],
                            utc_now_iso(),
                        ),
                    )
                    self.proposed_case_status = CaseStatus.PR_OPEN
                    return {
                        "ok": True,
                        "tests_passed": True,
                        "pr_id": pr_id,
                        "branch": branch,
                        "diff": diff_text,
                        "test_output": test_output[-1500:],
                        "summary": f"All tests passed in isolated sandbox; opened PR {pr_id} for human review",
                    }

                # Tests failed -> temp sandbox automatically discarded (rolled back)
                return {
                    "ok": False,
                    "tests_passed": False,
                    "rolled_back": True,
                    "diff": diff_text,
                    "test_output": test_output[-1500:],
                    "summary": f"Pytest failed in isolated sandbox (exit {proc.returncode}); rolled back patch",
                }

        if tool_name == "update_belief_state":
            now = utc_now_iso()
            new_cat_raw = args.get("classification")
            if new_cat_raw:
                new_cat = RequestCategory(new_cat_raw)
                conf = float(args.get("confidence", self.belief.classification_confidence or 0.7))
                rationale = str(args.get("rationale", self.belief.classification_rationale))
                evidence = _as_str_list(args.get("evidence"))
                if new_cat != self.belief.classification:
                    self.belief.classification_history.append(
                        ClassificationRevision(
                            category=new_cat,
                            confidence=conf,
                            rationale=rationale,
                            evidence=evidence,
                            revised_at=now,
                        )
                    )
                self.belief.classification = new_cat
                self.belief.classification_confidence = conf
                self.belief.classification_rationale = rationale

            if args.get("user_intent"):
                self.belief.user_intent = str(args["user_intent"])
            if args.get("expected_behavior"):
                self.belief.expected_behavior = str(args["expected_behavior"])
            if args.get("actual_behavior"):
                self.belief.actual_behavior = str(args["actual_behavior"])

            raw_facts = args.get("add_facts") or []
            if isinstance(raw_facts, dict):
                raw_facts = [raw_facts]
            for fact in raw_facts:
                if not isinstance(fact, dict) or "key" not in fact or "value" not in fact:
                    continue
                key = str(fact["key"])
                val = str(fact["value"])
                # Avoid duplicate identical facts
                if not any(f.key == key and f.value == val for f in self.belief.known_facts):
                    self.belief.known_facts.append(
                        KnownFact(
                            key=key,
                            value=val,
                            source=str(fact.get("source", "agent_investigation")),
                            stakeholder=fact.get("stakeholder"),
                            recorded_at=now,
                        )
                    )

            for q in _as_str_list(args.get("mark_asked")):
                if q not in self.belief.asked_questions:
                    self.belief.asked_questions.append(q)
                if q in self.belief.open_questions:
                    self.belief.open_questions.remove(q)

            if "open_questions" in args:
                # Filter out already asked questions to prevent redundancy
                asked_lower = {aq.lower() for aq in self.belief.asked_questions}
                self.belief.open_questions = [
                    q for q in _as_str_list(args["open_questions"]) if q.lower() not in asked_lower
                ]

            for ch in _as_str_list(args.get("challenged_assumptions")):
                if ch not in self.belief.challenged_assumptions:
                    self.belief.challenged_assumptions.append(ch)

            for hyp in args.get("add_hypotheses", []):
                hid = str(hyp.get("id") or new_id("hyp"))
                if not any(h.id == hid for h in self.belief.hypotheses):
                    self.belief.hypotheses.append(
                        Hypothesis(
                            id=hid,
                            description=str(hyp["description"]),
                            status=str(hyp.get("status", "untested")),
                            evidence=str(hyp.get("evidence", "")),
                        )
                    )

            if "ready_for_resolution" in args:
                self.belief.ready_for_resolution = bool(args["ready_for_resolution"])

            return {
                "ok": True,
                "classification": self.belief.classification.value,
                "summary": f"Updated belief state (classification={self.belief.classification.value}, facts={len(self.belief.known_facts)})",
            }

        if tool_name == "create_or_update_prd":
            latest = self.conn.execute(
                "SELECT * FROM prd_versions WHERE case_id = ? ORDER BY version DESC LIMIT 1",
                (self.case_id,),
            ).fetchone()
            prev_version = int(latest["version"]) if latest else 0
            prev_agreed = json.loads(latest["agreed_decisions_json"]) if latest else []
            new_agreed = list(args.get("agreed_decisions", []))
            # Preserve all previously agreed decisions without silent loss
            merged_agreed = prev_agreed[:]
            for item in new_agreed:
                if item not in merged_agreed:
                    merged_agreed.append(item)

            open_conflicts = self.conn.execute(
                "SELECT COUNT(*) AS cnt FROM conflicts WHERE case_id = ? AND status = 'open'",
                (self.case_id,),
            ).fetchone()["cnt"]
            prd_status = "conflict_hold" if open_conflicts > 0 else "pending_approval"

            prd_id = new_id("prd")
            self.conn.execute(
                """
                INSERT INTO prd_versions (
                    id, case_id, version, status, content_md, agreed_decisions_json,
                    acceptance_criteria_json, success_metrics_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    prd_id,
                    self.case_id,
                    prev_version + 1,
                    prd_status,
                    str(args["content_md"]),
                    json.dumps(merged_agreed),
                    json.dumps(list(args.get("acceptance_criteria", []))),
                    json.dumps(list(args.get("success_metrics", []))),
                    utc_now_iso(),
                ),
            )
            self.proposed_case_status = (
                CaseStatus.CONFLICT_PENDING if open_conflicts > 0 else CaseStatus.AWAITING_APPROVAL
            )
            return {
                "ok": True,
                "prd_id": prd_id,
                "version": prev_version + 1,
                "status": prd_status,
                "preserved_decisions": merged_agreed,
                "summary": f"Saved PRD v{prev_version + 1} ({prd_status}) preserving {len(merged_agreed)} agreed decision(s)",
            }

        if tool_name == "flag_requirement_conflict":
            cid = new_id("conf")
            self.conn.execute(
                """
                INSERT INTO conflicts (
                    id, case_id, topic, stakeholder_a, statement_a, stakeholder_b, statement_b,
                    status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?)
                """,
                (
                    cid,
                    self.case_id,
                    str(args["topic"]),
                    str(args["stakeholder_a"]),
                    str(args["statement_a"]),
                    str(args["stakeholder_b"]),
                    str(args["statement_b"]),
                    utc_now_iso(),
                ),
            )
            self.conn.execute(
                "UPDATE prd_versions SET status = 'conflict_hold' WHERE case_id = ? AND status != 'approved'",
                (self.case_id,),
            )
            self.proposed_case_status = CaseStatus.CONFLICT_PENDING
            return {
                "ok": True,
                "conflict_id": cid,
                "summary": f"Flagged requirement conflict {cid} on '{args['topic']}' without overwriting prior agreement",
            }

        if tool_name == "create_engineering_ticket":
            ticket = create_ticket(
                self.conn,
                self.case_id,
                ticket_type=str(args.get("ticket_type", "engineering_feature")),
                title=str(args["title"]),
                description=str(args["description"]),
                assignee_team=str(args.get("assignee_team", "Core Engineering")),
                priority=str(args.get("priority", "P1")),
                blockers=list(args.get("blockers", [])),
                dependencies=list(args.get("dependencies", [])),
            )
            if self.proposed_case_status is None:
                self.proposed_case_status = CaseStatus.IN_DELIVERY
            return {"ok": True, "ticket": ticket, "summary": f"Created ticket {ticket['id']}"}

        if tool_name == "escalate_case":
            ticket = create_ticket(
                self.conn,
                self.case_id,
                ticket_type="escalation",
                title=str(args["title"]),
                description=str(args["investigation_packet"]),
                assignee_team=str(args.get("assignee_team", "Platform Engineering")),
                priority="P0",
                blockers=list(args.get("blockers", [])),
            )
            self.proposed_case_status = CaseStatus.ESCALATED
            return {
                "ok": True,
                "escalation_ticket_id": ticket["id"],
                "summary": f"Escalated case with investigation packet ({ticket['id']})",
            }

        if tool_name == "schedule_follow_up":
            fup = create_follow_up(
                self.conn,
                self.case_id,
                target_stakeholder=str(args["target_stakeholder"]),
                target_role=str(args.get("target_role", Role.OPERATIONS.value)),
                reason=str(args["reason"]),
                message=str(args["message"]),
            )
            return {"ok": True, "follow_up": fup, "summary": f"Scheduled follow-up {fup['id']}"}

        raise ValueError(f"Unknown tool: {tool_name}")
