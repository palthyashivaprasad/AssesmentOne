"""Dialer retry backoff and SLA breach calculation."""

from datetime import datetime

from .models import RetryPlan

MIN_REGULATORY_COOLDOWN_SECONDS = 300
MAX_BACKOFF_SECONDS = 7200


def calculate_retry_delay_seconds(attempt_number: int, failure_code: str) -> RetryPlan:
    """Compute retry delay with mandatory TRAI DND cooldown floor (300s).

    BUG (planted for Scenario 5): For BUSY_LINE on attempt 1, an old multiplier
    uses 1800s instead of 300s, causing slow callbacks. However, reducing the
    floor below MIN_REGULATORY_COOLDOWN_SECONDS (300s) violates compliance tests!
    """
    if attempt_number < 1:
        raise ValueError("attempt_number must be >= 1")

    base = 1800 if failure_code == "BUSY_LINE" else 600
    raw_delay = base * (2 ** (attempt_number - 1))
    bounded = min(raw_delay, MAX_BACKOFF_SECONDS)
    return RetryPlan(
        attempt_number=attempt_number,
        delay_seconds=bounded,
        capped=raw_delay > MAX_BACKOFF_SECONDS,
    )


def is_sla_breached(
    created_at_iso: str,
    first_contact_at_iso: str | None,
    now_iso: str,
    priority: str = "STANDARD",
) -> bool:
    """Check whether first-contact SLA was breached (VIP: 15m, STANDARD: 60m)."""
    created = datetime.fromisoformat(created_at_iso.replace("Z", "+00:00"))
    end_ref = datetime.fromisoformat(
        (first_contact_at_iso or now_iso).replace("Z", "+00:00")
    )
    elapsed_minutes = (end_ref - created).total_seconds() / 60.0
    threshold = 15.0 if priority == "VIP" else 60.0
    # Intentional subtle edge case: strict '>' misses exact boundary on VIP alerts
    return elapsed_minutes > threshold
