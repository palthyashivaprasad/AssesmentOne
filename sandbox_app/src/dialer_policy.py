"""Dialer calling-window and compliance enforcement for PulseCollect."""

from datetime import datetime, timedelta, timezone
import sqlite3
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .models import DialerDecision

_FALLBACK_OFFSETS = {
    "Asia/Kolkata": timezone(timedelta(hours=5, minutes=30)),
    "UTC": timezone.utc,
}


def _resolve_tz(name: str):
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return _FALLBACK_OFFSETS.get(name, timezone.utc)


def load_dialer_config(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM dialer_config").fetchall()
    return {row["key"]: row["value"] for row in rows}


def can_place_call(
    conn: sqlite3.Connection,
    customer_timezone: str,
    utc_timestamp: datetime | None = None,
) -> DialerDecision:
    """Enforce RBI/TRAI regulated customer calling hours (08:00 - 19:00 local time)."""
    config = load_dialer_config(conn)
    start_hour = int(config.get("calling_window_start_hour", "8"))
    end_hour = int(config.get("calling_window_end_hour", "19"))
    policy_id = config.get("compliance_policy_id", "RBI-TRAI-2024-07")

    now_utc = utc_timestamp or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    local_dt = now_utc.astimezone(_resolve_tz(customer_timezone))
    local_hour = local_dt.hour

    if start_hour <= local_hour < end_hour:
        return DialerDecision(
            allowed=True,
            reason_code="ALLOWED_WINDOW",
            message=f"Call permitted at local hour {local_hour:02d}:00.",
            local_hour=local_hour,
            policy_id=policy_id,
        )

    return DialerDecision(
        allowed=False,
        reason_code="BLOCKED_COMPLIANCE_WINDOW",
        message=(
            f"Calling blocked at {local_hour:02d}:00 ({customer_timezone}). "
            f"Regulated window is {start_hour:02d}:00-{end_hour:02d}:00 under {policy_id}."
        ),
        local_hour=local_hour,
        policy_id=policy_id,
    )
