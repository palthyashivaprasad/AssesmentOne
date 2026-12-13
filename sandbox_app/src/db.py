"""Operational SQLite database seeding and access for PulseCollect."""

from pathlib import Path
import sqlite3

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "pulsecollect.db"


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def init_and_seed_db(db_path: Path | str | None = None) -> Path:
    path = Path(db_path) if db_path else DEFAULT_DB_PATH
    conn = get_connection(path)
    try:
        cur = conn.cursor()
        cur.executescript(
            """
            DROP TABLE IF EXISTS payments;
            DROP TABLE IF EXISTS loan_ledger;
            DROP TABLE IF EXISTS call_attempts;
            DROP TABLE IF EXISTS whatsapp_events;
            DROP TABLE IF EXISTS dialer_config;

            CREATE TABLE payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                payment_ref TEXT UNIQUE NOT NULL,
                customer_id TEXT NOT NULL,
                loan_id TEXT NOT NULL,
                amount REAL NOT NULL,
                status TEXT NOT NULL, -- SETTLED, REVERSED, PENDING, FAILED
                payment_date TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                region TEXT NOT NULL
            );

            CREATE TABLE loan_ledger (
                loan_id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL,
                expected_due REAL NOT NULL,
                net_collected REAL NOT NULL,
                last_reconciled_date TEXT NOT NULL
            );

            CREATE TABLE call_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                customer_id TEXT NOT NULL,
                customer_timezone TEXT NOT NULL,
                attempted_at_utc TEXT NOT NULL,
                local_hour INTEGER NOT NULL,
                status TEXT NOT NULL,
                block_reason TEXT
            );

            CREATE TABLE whatsapp_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id TEXT NOT NULL,
                template_name TEXT NOT NULL,
                status TEXT NOT NULL,
                error_code TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE dialer_config (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_by TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )

        payments_rows = [
            ("PAY-1001", "CUST-01", "LN-501", 125000.0, "SETTLED", "2026-12-12", "AGT-11", "WEST"),
            ("PAY-1002", "CUST-02", "LN-502", 95000.0, "SETTLED", "2026-12-12", "AGT-12", "WEST"),
            ("PAY-1003", "CUST-03", "LN-503", 112000.0, "SETTLED", "2026-12-12", "AGT-14", "SOUTH"),
            ("PAY-1004", "CUST-04", "LN-504", 80000.0, "SETTLED", "2026-12-12", "AGT-15", "NORTH"),
            ("PAY-1005", "CUST-05", "LN-505", 45000.0, "REVERSED", "2026-12-12", "AGT-11", "WEST"),
            ("PAY-1006", "CUST-06", "LN-506", 28000.0, "REVERSED", "2026-12-12", "AGT-12", "SOUTH"),
            ("PAY-1007", "CUST-07", "LN-507", 15000.0, "PENDING", "2026-12-12", "AGT-14", "NORTH"),
            ("PAY-1008", "CUST-08", "LN-508", 22000.0, "FAILED", "2026-12-12", "AGT-15", "WEST"),
        ]
        cur.executemany(
            """
            INSERT INTO payments (
                payment_ref, customer_id, loan_id, amount, status, payment_date, agent_id, region
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            payments_rows,
        )

        ledger_rows = [
            ("LN-501", "CUST-01", 125000.0, 125000.0, "2026-12-12"),
            ("LN-502", "CUST-02", 95000.0, 95000.0, "2026-12-12"),
            ("LN-503", "CUST-03", 112000.0, 112000.0, "2026-12-12"),
            ("LN-504", "CUST-04", 80000.0, 80000.0, "2026-12-12"),
            ("LN-505", "CUST-05", 45000.0, 0.0, "2026-12-12"),
            ("LN-506", "CUST-06", 28000.0, 0.0, "2026-12-12"),
            ("LN-507", "CUST-07", 15000.0, 0.0, "2026-12-12"),
            ("LN-508", "CUST-08", 22000.0, 0.0, "2026-12-12"),
        ]
        cur.executemany(
            """
            INSERT INTO loan_ledger (
                loan_id, customer_id, expected_due, net_collected, last_reconciled_date
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ledger_rows,
        )

        call_rows = [
            ("AGT-11", "CUST-01", "Asia/Kolkata", "2026-12-12T10:15:00Z", 15, "CONNECTED", None),
            ("AGT-12", "CUST-02", "Asia/Kolkata", "2026-12-12T13:45:00Z", 19, "BLOCKED_COMPLIANCE", "AFTER_HOURS_19_00_RBI_TRAI"),
            ("AGT-14", "CUST-03", "Asia/Kolkata", "2026-12-12T14:20:00Z", 19, "BLOCKED_COMPLIANCE", "AFTER_HOURS_19_00_RBI_TRAI"),
        ]
        cur.executemany(
            """
            INSERT INTO call_attempts (
                agent_id, customer_id, customer_timezone, attempted_at_utc, local_hour, status, block_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            call_rows,
        )

        wa_rows = [
            ("CUST-01", "payment_reminder_v1", "DELIVERED", None, "2026-12-12T09:00:00Z"),
            ("CUST-05", "payment_reminder_v2", "FAILED_TEMPLATE_UNAPPROVED", "WA_132001", "2026-12-12T11:30:00Z"),
            ("CUST-06", "payment_reminder_v2", "FAILED_TEMPLATE_UNAPPROVED", "WA_132001", "2026-12-12T11:32:00Z"),
        ]
        cur.executemany(
            """
            INSERT INTO whatsapp_events (
                customer_id, template_name, status, error_code, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            wa_rows,
        )

        config_rows = [
            ("calling_window_start_hour", "8", "compliance-bot", "2026-11-01T00:00:00Z"),
            ("calling_window_end_hour", "19", "compliance-bot", "2026-11-01T00:00:00Z"),
            ("compliance_policy_id", "RBI-TRAI-2024-07", "compliance-bot", "2026-11-01T00:00:00Z"),
            ("allow_after_hours_override", "false", "compliance-bot", "2026-11-01T00:00:00Z"),
            ("active_whatsapp_template", "payment_reminder_v2", "ops-deploy", "2026-12-12T08:00:00Z"),
        ]
        cur.executemany(
            """
            INSERT INTO dialer_config (key, value, updated_by, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            config_rows,
        )

        conn.commit()
    finally:
        conn.close()
    return path


if __name__ == "__main__":
    init_and_seed_db()
