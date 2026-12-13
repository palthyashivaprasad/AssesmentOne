"""Tests for RBI/TRAI dialer calling window enforcement."""

from datetime import datetime, timezone
from pathlib import Path
import tempfile

from sandbox_app.src.db import get_connection, init_and_seed_db
from sandbox_app.src.dialer_policy import can_place_call


def test_call_allowed_during_daytime_ist() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = init_and_seed_db(Path(tmp) / "test.db")
        conn = get_connection(db_path)
        try:
            # 10:00 UTC = 15:30 IST (allowed)
            decision = can_place_call(
                conn, "Asia/Kolkata", datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
            )
            assert decision.allowed is True
            assert decision.reason_code == "ALLOWED_WINDOW"
        finally:
            conn.close()


def test_call_blocked_after_7pm_ist() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = init_and_seed_db(Path(tmp) / "test.db")
        conn = get_connection(db_path)
        try:
            # 13:45 UTC = 19:15 IST (blocked)
            decision = can_place_call(
                conn, "Asia/Kolkata", datetime(2026, 12, 12, 13, 45, tzinfo=timezone.utc)
            )
            assert decision.allowed is False
            assert decision.reason_code == "BLOCKED_COMPLIANCE_WINDOW"
            assert decision.policy_id == "RBI-TRAI-2024-07"
        finally:
            conn.close()
