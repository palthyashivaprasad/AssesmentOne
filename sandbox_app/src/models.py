"""Domain models for the PulseCollect target sandbox application."""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class CollectionSummary:
    date: str
    total_amount: float
    settled_count: int
    reversed_count: int
    ledger_total: float
    discrepancy: float


@dataclass(frozen=True)
class DialerDecision:
    allowed: bool
    reason_code: str
    message: str
    local_hour: int
    policy_id: str


@dataclass(frozen=True)
class RetryPlan:
    attempt_number: int
    delay_seconds: int
    capped: bool
