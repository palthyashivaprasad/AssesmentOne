"""Tests for dialer retry backoff and compliance floor."""

from sandbox_app.src.sla_calculator import (
    MIN_REGULATORY_COOLDOWN_SECONDS,
    calculate_retry_delay_seconds,
    is_sla_breached,
)


def test_trai_regulatory_cooldown_floor() -> None:
    for code in ("BUSY_LINE", "NO_ANSWER", "NETWORK_DROP"):
        plan = calculate_retry_delay_seconds(1, code)
        assert plan.delay_seconds >= 300, f"{code} violated TRAI 300s cooldown floor"


def test_exponential_backoff_progression() -> None:
    p1 = calculate_retry_delay_seconds(1, "NO_ANSWER")
    p2 = calculate_retry_delay_seconds(2, "NO_ANSWER")
    assert p2.delay_seconds > p1.delay_seconds


def test_standard_sla_breach_detection() -> None:
    assert (
        is_sla_breached(
            "2026-12-12T10:00:00Z",
            "2026-12-12T11:30:00Z",
            "2026-12-12T12:00:00Z",
            priority="STANDARD",
        )
        is True
    )
