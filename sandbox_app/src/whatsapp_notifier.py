"""WhatsApp notification delivery health checker."""

import sqlite3


def get_whatsapp_delivery_health(conn: sqlite3.Connection) -> dict[str, object]:
    rows = conn.execute(
        """
        SELECT template_name, status, error_code, COUNT(*) AS cnt
        FROM whatsapp_events
        GROUP BY template_name, status, error_code
        """
    ).fetchall()
    active_row = conn.execute(
        "SELECT value FROM dialer_config WHERE key = 'active_whatsapp_template'"
    ).fetchone()
    return {
        "active_template": active_row["value"] if active_row else None,
        "breakdown": [dict(r) for r in rows],
    }
