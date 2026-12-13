# Decision Log

This log documents architectural approaches considered, rejected, and implemented, along with engineering trade-offs.

## DL-01: Custom Belief-State ReAct Loop vs. Workflow Graph Frameworks (LangGraph / CrewAI)
- **Considered**: LangGraph static node/edge graph or CrewAI multi-agent handoffs.
- **Rejected**: Static workflow graphs encourage hardcoded transitions (e.g., `Intake -> Classify -> BugBranch | PRDBranch`), making dynamic classification revision, mid-investigation clarification, and live workflow modification harder to reason about and explain.
- **Implemented**: A custom Belief-State + Tool-Calling ReAct loop (`backend/app/agent/runtime.py`) where the agent inspects full persistent state on every turn and dynamically picks the next tool.
- **Trade-off**: Requires explicit loop bounds (`max_agent_steps`) and budget checks (`max_case_budget_usd`), which are simpler to audit and modify in plain Python than framework abstractions.

## DL-02: SQLite + FTS5 + Lightweight Cosine Embeddings vs. ChromaDB / Postgres + pgvector
- **Considered**: ChromaDB or PostgreSQL with `pgvector` for semantic retrieval.
- **Rejected**: Native C++ dependencies in vector DBs frequently fail to build on newer Python/Windows environments (such as Python 3.13/3.14 Windows), and external DB containers add friction to local evaluation.
- **Implemented**: Single-file SQLite in WAL mode combining relational state, FTS5 (`bm25`) full-text search, and JSON-stored cosine embeddings (`backend/app/knowledge/store.py`).
- **Trade-off**: Linear scan over embedding vectors is fast up to ~10k knowledge items; migrating to `pgvector` or Qdrant is straightforward behind the `search_knowledge` interface at larger scale.

## DL-03: Isolated Temp Directory Sandbox Patching vs. Docker-in-Docker Execution
- **Considered**: Spinning up an ephemeral Docker container per bug reproduction/patch attempt.
- **Rejected**: Docker-in-Docker requires privileged daemon access and slows down evaluation loops significantly on Windows/CI runners.
- **Implemented**: `stage_patch_and_run_tests` (`backend/app/agent/tools.py`) copies `sandbox_app/` into a fresh `TemporaryDirectory`, applies the candidate patch only inside the copy, executes `pytest` with `PYTHONPATH` isolated to that directory, and discards the temp directory on failure.
- **Trade-off**: Assumes sandbox code runs cleanly inside Python subprocesses; production deployments with untrusted code should swap the subprocess runner for Firecracker/gVisor or ephemeral containers.

## DL-04: Tiered Gemini Routing + Grounded Deterministic Fallback vs. LLM-Only or Mock-Only
- **Considered**: Calling `gemini-2.5-pro` unconditionally on every turn, or mocking tool outputs offline.
- **Rejected**: Pro-only routing increases latency and cost on simple triage/lookups; mock-only responses violate grounded investigation requirements.
- **Implemented**: Tiered routing (`gemini-2.5-flash` vs `gemini-2.5-pro`) in `backend/app/agent/llm.py` paired with `fallback_planner.py`, which always executes real RBAC-checked tools against `sandbox_app` when `GEMINI_API_KEY` is absent or if the LLM API fails/hits budget limits.
- **Trade-off**: Unseen open-ended natural language in offline fallback mode relies on keyword heuristics and asks clarifying questions rather than full semantic synthesis; enabling `GEMINI_API_KEY` unlocks unrestricted LLM reasoning.

## DL-05: First-Class Conflict & Versioned PRD Model vs. Overwriting Latest State
- **Considered**: Updating a single PRD markdown document in place as stakeholders respond.
- **Rejected**: In-place edits silently erase previously agreed decisions when two stakeholders disagree.
- **Implemented**: Immutable `prd_versions` carrying forward `agreed_decisions_json` plus explicit `conflicts` rows (`open | resolved`) that place PRDs on `conflict_hold` until resolved by authorized roles (`product_manager` / `admin`).
