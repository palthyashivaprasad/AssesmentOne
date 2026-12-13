"""Tests for PulseCollect collections dashboard reconciliation."""

from pathlib import Path
import tempfile

from sandbox_app.src.collections_service import get_daily_collection_summary
from sandbox_app.src.db import get_connection, init_and_seed_db


def test_daily_summary_matches_ledger() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = init_and_seed_db(Path(tmp) / "test.db")
        conn = get_connection(db_path)
        try:
            summary = get_daily_collection_summary(conn, "2026-12-12")
            assert summary.settled_count == 4
            assert summary.total_amount == 412000.0
            assert summary.ledger_total == 412000.0
            assert summary.discrepancy == 0.0
        finally:
            conn.close()
