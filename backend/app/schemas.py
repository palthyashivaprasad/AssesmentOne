"""Pydantic schemas for the Autonomous AI Product & Engineering Agent."""

from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, Field


class Role(str, Enum):
    OPERATIONS = "operations"
    PRODUCT_MANAGER = "product_manager"
    ENGINEER = "engineer"
    ADMIN = "admin"


class RequestCategory(str, Enum):
    UNKNOWN = "unknown"
    BUG = "bug"
    NEW_FEATURE = "new_feature"
    ENHANCEMENT = "enhancement"
    CONFIG_OR_OPS = "config_or_ops"
    DUPLICATE = "duplicate"


class CaseStatus(str, Enum):
    GATHERING_CONTEXT = "gathering_context"
    INVESTIGATING = "investigating"
    AWAITING_USER = "awaiting_user"
    AWAITING_APPROVAL = "awaiting_approval"
    CONFLICT_PENDING = "conflict_pending"
    PR_OPEN = "pr_open"
    ESCALATED = "escalated"
    IN_DELIVERY = "in_delivery"
    VALIDATING = "validating"
    CLOSED = "closed"
    REOPENED = "reopened"


class ClassificationRevision(BaseModel):
    category: RequestCategory
    confidence: float
    rationale: str
    evidence: list[str] = Field(default_factory=list)
    revised_at: str


class KnownFact(BaseModel):
    key: str
    value: str
    source: str
    stakeholder: Optional[str] = None
    recorded_at: str


class Hypothesis(BaseModel):
    id: str
    description: str
    status: str = "untested"  # untested | confirmed | refuted
    evidence: str = ""


class BeliefState(BaseModel):
    classification: RequestCategory = RequestCategory.UNKNOWN
    classification_confidence: float = 0.0
    classification_rationale: str = "Insufficient evidence collected yet."
    classification_history: list[ClassificationRevision] = Field(default_factory=list)
    user_intent: str = ""
    expected_behavior: str = ""
    actual_behavior: str = ""
    known_facts: list[KnownFact] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    asked_questions: list[str] = Field(default_factory=list)
    challenged_assumptions: list[str] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    ready_for_resolution: bool = False


class CreateCaseRequest(BaseModel):
    title: str
    initial_message: str
    reporter_name: str = "Ops Lead"
    reporter_role: Role = Role.OPERATIONS
    thread_title: str = "Primary Intake Thread"


class PostMessageRequest(BaseModel):
    content: str
    sender_name: str = "Ops Lead"
    sender_role: Role = Role.OPERATIONS
    thread_id: Optional[str] = None


class CreateThreadRequest(BaseModel):
    title: str
    stakeholder_name: str
    stakeholder_role: Role


class ApprovalDecisionRequest(BaseModel):
    actor_name: str
    actor_role: Role
    decision: str  # approved | rejected
    comment: str = ""


class ConflictResolutionRequest(BaseModel):
    actor_name: str
    actor_role: Role
    chosen_option: str  # A | B | merged
    merged_decision: str = ""
    rationale: str = ""


class ValidationOutcomeRequest(BaseModel):
    actor_name: str
    actor_role: Role
    resolved_successfully: bool
    notes: str = ""


class FeedbackRequest(BaseModel):
    actor_name: str
    actor_role: Role
    correction: str
    applies_to_category: Optional[RequestCategory] = None


class KnowledgeIngestRequest(BaseModel):
    title: str
    kind: str  # resolved_bug | product_doc | historical_prd | business_rule | feedback
    content: str
    tags: list[str] = Field(default_factory=list)
    status: str = "active"  # active | outdated | superseded
    actor_role: Role = Role.ADMIN


class TicketStatusUpdateRequest(BaseModel):
    actor_name: str
    actor_role: Role
    status: str  # open | in_progress | blocked | delivered
    blocker: str = ""


class FollowUpUpdateRequest(BaseModel):
    actor_name: str
    actor_role: Role
    status: str = "responded"  # sent | responded | resolved
    note: str = ""


class ToolTraceItem(BaseModel):
    tool_name: str
    args: dict[str, Any]
    allowed: bool
    summary: str
    duration_ms: float
