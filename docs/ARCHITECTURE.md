# System Architecture: PulseAgent (Autonomous AI Product & Engineering Agent)

## 1. Overview
PulseAgent is an AI-native control plane that accepts ambiguous, incomplete, or contradictory natural-language requests from business and operations teams, investigates live system evidence, classifies and revises classifications dynamically, resolves bugs in isolated sandboxes, authors versioned PRDs, and owns outcomes through post-delivery validation.

```mermaid
flowchart TD
    UI["React + TypeScript Operator UI"] --> API["FastAPI Control Plane (backend/app/main.py)"]
    API --> RT["Dynamic ReAct Runtime (backend/app/agent/runtime.py)"]
    RT --> LLM["Tiered Model Router (Gemini 2.5 Flash / Pro + Fallback)"]
    RT --> TOOLS["RBAC-Guarded Tools (backend/app/agent/tools.py)"]
    TOOLS --> KB["Hybrid Knowledge Store (SQLite FTS5 + Embeddings)"]
    TOOLS --> SBX["PulseCollect Sandbox App (sandbox_app/)"]
    SBX --> SBX_DB["Operational SQLite DB"]
    SBX --> SBX_LOG["Structured App Logs"]
    SBX --> SBX_TEST["Isolated Temp Copy + Pytest Runner"]
    RT --> OWN["Ownership & Follow-up Engine (backend/app/ownership/tracker.py)"]
    API --> DB["Platform State DB (backend/data/platform.db)"]
```

## 2. Core Components

### A. Belief-State & Dynamic ReAct Runtime (`backend/app/agent/runtime.py`)
- Each incoming request creates a **Case** with a structured `BeliefState` (`classification`, `classification_confidence`, `classification_history`, `user_intent`, `known_facts`, `asked_questions`, `open_questions`, `challenged_assumptions`, `hypotheses`).
- Rather than executing a static questionnaire or fixed workflow graph, the runtime inspects the current `BeliefState`, cross-thread conversation history, and tool observations on every step and selects the next tool or user response.
- **No Redundant Questions**: `asked_questions` is persisted on the Case; `update_belief_state` strips previously asked questions from `open_questions`.
- **Classification Revision**: Whenever new evidence contradicts an initial classification (e.g., Scenario 3: `bug` -> `config_or_ops`), a `ClassificationRevision` entry with timestamp, confidence, rationale, and evidence is appended to `classification_history`.

### B. RBAC-Guarded Tool Registry (`backend/app/agent/tools.py`, `backend/app/rbac.py`)
Every tool invocation passes through `rbac.require_authorized` and is logged to `audit_events`:
- Read & Diagnostic Tools: `search_knowledge_base`, `read_sandbox_logs`, `query_ops_database`, `read_sandbox_code`, `reproduce_sandbox_issue`.
- Isolated Remediation: `stage_patch_and_run_tests` copies `sandbox_app/` into a temporary isolated directory, applies the patch ONLY to the copy, runs `pytest` with `PYTHONPATH` scoped to the temporary copy, and either opens a `PullRequest` (`open_pending_review`) if all tests pass, or rolls back the patch and marks the hypothesis `refuted` if tests fail.
- Product Management & Conflict Handling: `create_or_update_prd` (preserves `agreed_decisions` across versions) and `flag_requirement_conflict` (blocks silent overwrites and puts PRDs on `conflict_hold`).
- Ownership & Escalation: `create_engineering_ticket`, `escalate_case`, `schedule_follow_up`.
- **Production Safety**: `prod:direct_deploy` has an empty RBAC set (`set()`); autonomous changes can never mutate live/production files directly.

### C. Multi-Conversation Context & Ownership (`backend/app/ownership/tracker.py`)
- Multiple stakeholder threads (`threads` table) map to a single `case_id`, sharing one `BeliefState`, `prd_versions`, `conflicts`, `pull_requests`, `tickets`, and `follow_ups`.
- `run_ownership_sweep` automatically generates follow-ups for open PR reviews, pending PRD approvals, and unresolved conflicts.
- `record_validation_outcome` closes verified resolutions (and feeds resolved bugs back into Knowledge) or reopens the Case and associated Tickets if post-delivery validation fails.

### D. Hybrid Knowledge & Continuous Learning (`backend/app/knowledge/store.py`)
- Combines SQLite FTS5 (`bm25`) lexical search with vector cosine similarity (`text-embedding-004` when `GEMINI_API_KEY` is configured, deterministic hash vector fallback offline).
- Weights `active` business rules and human `feedback` entries higher than `outdated` or `superseded` historical PRDs.

### E. Tiered Model Routing, Latency & Cost Telemetry (`backend/app/agent/llm.py`)
- Routes initial triage to `gemini-2.5-flash` and complex RCA / patching / PRD synthesis / conflict reasoning to `gemini-2.5-pro`.
- Enforces a per-case USD budget guard (`max_case_budget_usd`) and degrades gracefully to the grounded deterministic planner on API/quota failure.
- Records token counts, estimated USD cost, and latency per call in `llm_telemetry`.

### F. Target Sandbox Application: PulseCollect (`sandbox_app/`)
A runnable collections & dialer domain application featuring:
- `collections_service.py`: Contains a realistic reconciliation bug (`status != 'FAILED'` counts `REVERSED` and `PENDING` rows, drifting ₹88,000 from `loan_ledger`).
- `dialer_policy.py`: Enforces regulated `RBI-TRAI-2024-07` calling hours (`08:00–19:00` customer local time).
- `sla_calculator.py`: Retry backoff with mandatory TRAI DND `MIN_REGULATORY_COOLDOWN_SECONDS = 300` tested by `test_sla_calculator.py`.
- `whatsapp_notifier.py` & `report_exporter.py`: Grounded ops config & capability baselines.
