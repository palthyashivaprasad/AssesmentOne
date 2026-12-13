# Known Limitations & Unresolved Problems

1. **Deterministic Fallback Scope vs. Live Gemini Mode**:
   - When `GEMINI_API_KEY` is unset, `fallback_planner.py` still invokes real tools (logs, DB, code, isolated pytest) for grounding, but its language understanding for completely novel domains falls back to structured clarifying questions and preliminary classification. Full open-ended synthesis requires a valid `GEMINI_API_KEY`.
2. **Subprocess Isolation Security Boundary**:
   - `stage_patch_and_run_tests` isolates filesystem mutations to a temporary directory and scopes `PYTHONPATH`, which prevents repo corruption and rolls back failing patches cleanly, but does not provide OS-level syscall/network sandboxing (cgroups/seccomp) against malicious code patches. Production deployment should execute untrusted tests inside ephemeral containers.
3. **Single-Snippet Patching**:
   - Currently `stage_patch_and_run_tests` applies a targeted single-file `target_snippet -> replacement_snippet` replacement. Multi-file coordinated refactors across several modules would require extending the tool to accept a list of file hunks or unified patches.
4. **Polling / Request-Driven Ownership Sweep**:
   - `run_ownership_sweep` executes at the end of case turns and status transitions rather than running as a persistent background cron daemon pushing Slack/email webhooks. Adding an external scheduler/webhook adapter is left for production integration.
5. **Authentication & Identity Provider**:
   - The UI exposes a persona/RBAC role switcher (`operations`, `product_manager`, `engineer`, `admin`) to let evaluators test RBAC boundaries immediately without external SSO setup. Production deployments must replace the request-supplied `actor_role` with verified JWT/OIDC claims.
6. **Vector Index Scaling**:
   - Cosine similarity over JSON-stored embeddings in SQLite scales cleanly to thousands of knowledge records but would need an ANN index (`pgvector`, `sqlite-vec`, or Qdrant) beyond ~50k documents.
