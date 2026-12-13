"""SQLite persistence layer with WAL mode and FTS5 knowledge indexing."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import uuid

from .config import settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def get_db(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or settings.database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db(db_path: str | Path | None = None) -> None:
    conn = get_db(db_path)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS cases (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                status TEXT NOT NULL,
                reporter_name TEXT NOT NULL,
                reporter_role TEXT NOT NULL,
                belief_state_json TEXT NOT NULL,
                total_tokens INTEGER NOT NULL DEFAULT 0,
                total_cost_usd REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS threads (
                id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                stakeholder_name TEXT NOT NULL,
                stakeholder_role TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
                thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
                sender_type TEXT NOT NULL, -- user | agent | system
                sender_name TEXT NOT NULL,
                sender_role TEXT NOT NULL,
                content TEXT NOT NULL,
                tool_trace_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS prd_versions (
                id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
                version INTEGER NOT NULL,
                status TEXT NOT NULL, -- draft | pending_approval | approved | conflict_hold
                content_md TEXT NOT NULL,
                agreed_decisions_json TEXT NOT NULL DEFAULT '[]',
                acceptance_criteria_json TEXT NOT NULL DEFAULT '[]',
                success_metrics_json TEXT NOT NULL DEFAULT '[]',
                approved_by TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS conflicts (
                id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
                topic TEXT NOT NULL,
                stakeholder_a TEXT NOT NULL,
                statement_a TEXT NOT NULL,
                stakeholder_b TEXT NOT NULL,
                statement_b TEXT NOT NULL,
                status TEXT NOT NULL, -- open | resolved
                resolution TEXT,
                resolved_by TEXT,
                created_at TEXT NOT NULL,
                resolved_at TEXT
            );

            CREATE TABLE IF NOT EXISTS pull_requests (
                id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                branch_name TEXT NOT NULL,
                target_file TEXT NOT NULL,
                diff_text TEXT NOT NULL,
                test_summary TEXT NOT NULL,
                status TEXT NOT NULL, -- open_pending_review | approved_merged | rejected
                reviewed_by TEXT,
                review_comment TEXT,
                created_at TEXT NOT NULL,
                reviewed_at TEXT
            );

            CREATE TABLE IF NOT EXISTS tickets (
                id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
                ticket_type TEXT NOT NULL, -- engineering_feature | escalation | ops_config
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                assignee_team TEXT NOT NULL,
                priority TEXT NOT NULL,
                status TEXT NOT NULL, -- open | blocked | in_progress | delivered | reopened | closed
                blockers_json TEXT NOT NULL DEFAULT '[]',
                dependencies_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS follow_ups (
                id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
                target_stakeholder TEXT NOT NULL,
                target_role TEXT NOT NULL,
                reason TEXT NOT NULL,
                message TEXT NOT NULL,
                status TEXT NOT NULL, -- pending | sent | responded | resolved
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id TEXT NOT NULL,
                actor_name TEXT NOT NULL,
                actor_role TEXT NOT NULL,
                event_type TEXT NOT NULL,
                detail_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS llm_telemetry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id TEXT NOT NULL,
                model TEXT NOT NULL,
                purpose TEXT NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                cost_usd REAL NOT NULL,
                latency_ms REAL NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS knowledge_items (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                kind TEXT NOT NULL,
                content TEXT NOT NULL,
                tags_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'active', -- active | outdated | superseded
                embedding_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
                item_id UNINDEXED,
                title,
                content,
                tags
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def record_audit_event(
    conn: sqlite3.Connection,
    case_id: str,
    actor_name: str,
    actor_role: str,
    event_type: str,
    detail: dict,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_events (case_id, actor_name, actor_role, event_type, detail_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (case_id, actor_name, actor_role, event_type, json.dumps(detail), utc_now_iso()),
    )


def record_telemetry(
    conn: sqlite3.Connection,
    case_id: str,
    model: str,
    purpose: str,
    input_tokens: int,
    output_tokens: int,
    cost_usd: float,
    latency_ms: float,
) -> None:
    conn.execute(
        """
        INSERT INTO llm_telemetry (
            case_id, model, purpose, input_tokens, output_tokens, cost_usd, latency_ms, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (case_id, model, purpose, input_tokens, output_tokens, cost_usd, latency_ms, utc_now_iso()),
    )
    conn.execute(
        """
        UPDATE cases
        SET total_tokens = total_tokens + ?,
            total_cost_usd = ROUND(total_cost_usd + ?, 6),
            updated_at = ?
        WHERE id = ?
        """,
        (input_tokens + output_tokens, cost_usd, utc_now_iso(), case_id),
    )
