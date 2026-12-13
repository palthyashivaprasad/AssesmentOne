"""Dynamic ReAct Agent Runtime orchestrating Belief State, tools, LLM/fallback, and ownership."""

import json
import sqlite3
import time
from typing import Any

from ..config import settings
from ..db import new_id, record_audit_event, record_telemetry, utc_now_iso
from ..ownership.tracker import run_ownership_sweep
from ..schemas import BeliefState, CaseStatus, Role
from .fallback_planner import run_deterministic_turn
from .llm import call_gemini_step, select_model_tier
from .tools import ToolContext


def _load_case_context(
    conn: sqlite3.Connection,
    case_id: str,
    belief: BeliefState,
    step_observations: list[dict[str, Any]],
) -> dict[str, Any]:
    case_row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    msgs = conn.execute(
        """
        SELECT m.sender_type, m.sender_name, m.sender_role, m.content, t.title AS thread_title
        FROM messages m
        JOIN threads t ON t.id = m.thread_id
        WHERE m.case_id = ?
        ORDER BY m.created_at ASC
        """,
        (case_id,),
    ).fetchall()
    prds = conn.execute(
        "SELECT id, version, status, agreed_decisions_json FROM prd_versions WHERE case_id = ? ORDER BY version DESC LIMIT 1",
        (case_id,),
    ).fetchone()
    conflicts = conn.execute(
        "SELECT id, topic, status, stakeholder_a, stakeholder_b FROM conflicts WHERE case_id = ?",
        (case_id,),
    ).fetchall()
    prs = conn.execute(
        "SELECT id, title, status, branch_name FROM pull_requests WHERE case_id = ?",
        (case_id,),
    ).fetchall()

    return {
        "case": {
            "id": case_id,
            "title": case_row["title"],
            "status": case_row["status"],
            "total_cost_usd": case_row["total_cost_usd"],
        },
        "belief_state": belief.model_dump(),
        "conversation_history_all_threads": [dict(m) for m in msgs[-20:]],
        "latest_prd": dict(prds) if prds else None,
        "conflicts": [dict(c) for c in conflicts],
        "pull_requests": [dict(p) for p in prs],
        "tool_observations_this_turn": step_observations,
    }


def process_user_turn(
    conn: sqlite3.Connection,
    case_id: str,
    thread_id: str,
    content: str,
    sender_name: str,
    sender_role: Role,
) -> dict[str, Any]:
    """Handle an incoming user message, execute dynamic agent loop, and persist state."""
    case_row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    if not case_row:
        raise ValueError(f"Case {case_id} not found")

    now = utc_now_iso()
    user_msg_id = new_id("msg")
    conn.execute(
        """
        INSERT INTO messages (
            id, case_id, thread_id, sender_type, sender_name, sender_role, content, tool_trace_json, created_at
        ) VALUES (?, ?, ?, 'user', ?, ?, ?, '[]', ?)
        """,
        (user_msg_id, case_id, thread_id, sender_name, sender_role.value, content, now),
    )
    record_audit_event(
        conn,
        case_id,
        sender_name,
        sender_role.value,
        "user_message",
        {"thread_id": thread_id, "length": len(content)},
    )
    # Release write lock before making external LLM API calls
    conn.commit()

    belief = BeliefState.model_validate_json(case_row["belief_state_json"])
    ctx = ToolContext(conn, case_id, sender_name, sender_role, belief)

    final_reply = ""
    next_status = CaseStatus(case_row["status"])
    step_observations: list[dict[str, Any]] = []

    use_gemini = bool(settings.gemini_api_key)
    if use_gemini and float(case_row["total_cost_usd"]) >= settings.max_case_budget_usd:
        record_audit_event(
            conn,
            case_id,
            "AI Agent",
            "system",
            "budget_guard_triggered",
            {"total_cost_usd": case_row["total_cost_usd"], "budget": settings.max_case_budget_usd},
        )
        use_gemini = False

    if use_gemini:
        try:
            for step_idx in range(settings.max_agent_steps):
                model_name = select_model_tier(ctx.belief, step_idx, content)
                payload = _load_case_context(conn, case_id, ctx.belief, step_observations)
                decision, telemetry = call_gemini_step(payload, model_name)
                record_telemetry(
                    conn,
                    case_id,
                    telemetry["model"],
                    f"react_step_{step_idx}",
                    telemetry["input_tokens"],
                    telemetry["output_tokens"],
                    telemetry["cost_usd"],
                    telemetry["latency_ms"],
                )
                conn.commit()
                action = decision.get("action")
                if action == "call_tool":
                    tool_name = str(decision.get("tool_name", ""))
                    tool_args = dict(decision.get("tool_args") or {})
                    res = ctx.run_tool(tool_name, tool_args)
                    conn.commit()
                    step_observations.append({"tool": tool_name, "result": res})
                    continue

                if action == "respond_to_user":
                    final_reply = str(decision.get("final_response") or "").strip()
                    raw_status = decision.get("next_status")
                    if raw_status and raw_status in {s.value for s in CaseStatus}:
                        next_status = CaseStatus(raw_status)
                    break
        except Exception as exc:
            record_audit_event(
                conn,
                case_id,
                "AI Agent",
                "system",
                "llm_fallback_recovery",
                {"error": str(exc)},
            )
            final_reply = ""

    if not final_reply:
        started = time.perf_counter()
        final_reply, next_status = run_deterministic_turn(ctx, content, sender_name)
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        record_telemetry(
            conn,
            case_id,
            "deterministic-fallback",
            "grounded_reasoning_turn",
            max(1, len(content) // 4),
            max(1, len(final_reply) // 4),
            0.0,
            latency_ms,
        )

    if ctx.proposed_case_status is not None:
        next_status = ctx.proposed_case_status

    agent_msg_id = new_id("msg")
    conn.execute(
        """
        INSERT INTO messages (
            id, case_id, thread_id, sender_type, sender_name, sender_role, content, tool_trace_json, created_at
        ) VALUES (?, ?, ?, 'agent', 'Autonomous Agent', 'system', ?, ?, ?)
        """,
        (
            agent_msg_id,
            case_id,
            thread_id,
            final_reply,
            json.dumps(ctx.trace),
            utc_now_iso(),
        ),
    )

    conn.execute(
        """
        UPDATE cases
        SET status = ?, belief_state_json = ?, updated_at = ?
        WHERE id = ?
        """,
        (next_status.value, ctx.belief.model_dump_json(), utc_now_iso(), case_id),
    )

    follow_ups = run_ownership_sweep(conn, case_id)
    conn.commit()

    return {
        "case_id": case_id,
        "thread_id": thread_id,
        "user_message_id": user_msg_id,
        "agent_message_id": agent_msg_id,
        "status": next_status.value,
        "belief_state": ctx.belief.model_dump(),
        "reply": final_reply,
        "tool_trace": ctx.trace,
        "new_follow_ups": follow_ups,
    }
