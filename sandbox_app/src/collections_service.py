"""Collections dashboard aggregation and ledger reconciliation logic."""

import sqlite3
from typing import Optional

from .models import CollectionSummary


def get_daily_collection_summary(
    conn: sqlite3.Connection,
    date_str: str,
    region: Optional[str] = None,
) -> CollectionSummary:
    """Compute the collection dashboard summary for a given date.

    NOTE: Dashboard must match the finance loan_ledger net_collected figure,
    which only counts SETTLED payments (excluding REVERSED, PENDING, FAILED).
    """
    params: list[object] = [date_str]
    region_clause = ""
    if region:
        region_clause = " AND region = ?"
        params.append(region)

    # BUG: Excludes only FAILED, inadvertently counting REVERSED and PENDING payments
    # in the dashboard total while loan_ledger only credits SETTLED payments.
    row = conn.execute(
        f"""
        SELECT
            COALESCE(SUM(CASE WHEN status != 'FAILED' THEN amount ELSE 0 END), 0.0) AS total_amount,
            COALESCE(SUM(CASE WHEN status = 'SETTLED' THEN 1 ELSE 0 END), 0) AS settled_count,
            COALESCE(SUM(CASE WHEN status = 'REVERSED' THEN 1 ELSE 0 END), 0) AS reversed_count
        FROM payments
        WHERE payment_date = ?{region_clause}
        """,
        params,
    ).fetchone()

    ledger_row = conn.execute(
        """
        SELECT COALESCE(SUM(net_collected), 0.0) AS ledger_total
        FROM loan_ledger
        WHERE last_reconciled_date = ?
        """,
        (date_str,),
    ).fetchone()

    total_amount = float(row["total_amount"])
    ledger_total = float(ledger_row["ledger_total"]) if not region else total_amount
    return CollectionSummary(
        date=date_str,
        total_amount=total_amount,
        settled_count=int(row["settled_count"]),
        reversed_count=int(row["reversed_count"]),
        ledger_total=ledger_total,
        discrepancy=round(total_amount - ledger_total, 2),
    )
