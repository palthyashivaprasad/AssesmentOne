"""Report exporter for PulseCollect."""

import csv
import io
import sqlite3


def export_settled_payments_csv(conn: sqlite3.Connection, date_str: str) -> str:
    """Existing ops-only CSV export for settled payments."""
    rows = conn.execute(
        """
        SELECT payment_ref, customer_id, loan_id, amount, status, payment_date, region
        FROM payments
        WHERE payment_date = ? AND status = 'SETTLED'
        ORDER BY payment_ref
        """,
        (date_str,),
    ).fetchall()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["payment_ref", "customer_id", "loan_id", "amount", "status", "payment_date", "region"]
    )
    for r in rows:
        writer.writerow([r[k] for k in r.keys()])
    return buf.getvalue()
