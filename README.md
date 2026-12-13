# PulseAgent — Autonomous AI Product & Engineering Agent

An AI-native platform that takes natural-language operational, product, and bug reports from intake through investigation, sandboxed code resolution, versioned PRD authoring, conflict arbitration, and post-delivery ownership.

## Architecture & Documentation
- [Architecture Overview](docs/ARCHITECTURE.md)
- [Decision Log (Trade-offs & Alternatives)](docs/DECISION_LOG.md)
- [Known Limitations](docs/LIMITATIONS.md)

## Quick Start (Local Development)

### 1. Backend & Sandbox Setup (Python 3.11–3.13)
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r backend/requirements.txt
cp .env.example .env
# Optional: set GEMINI_API_KEY in .env (leave empty for deterministic grounded fallback)

# Seed PulseCollect sandbox DB
python -m sandbox_app.src.db

# Start FastAPI backend on port 8000
uvicorn backend.app.main:app --reload --port 8000
```

### 2. Frontend Setup (Node 20+)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

## Running Tests & AI Evaluations

```bash
# 1. Target Sandbox tests (baseline shows the planted Scenario 1 bug until fixed in isolated sandbox)
pytest sandbox_app/tests -v

# 2. Platform Backend Integration Tests
pytest backend/tests -v

# 3. Run Automated AI Evaluation Suite (all 5 mandatory scenarios + RBAC/reopen)
python -m evals.run_evals
```

## Docker Deployment
```bash
docker compose up --build
```
- Frontend UI: `http://localhost:5173`
- Backend API & OpenAPI Docs: `http://localhost:8000/docs`

## Mandatory Demonstration Scenarios Covered
1. **Ambiguous Bug**: `"The collection dashboard is showing incorrect numbers."` -> Reproduces ₹500,000 vs ₹412,000 discrepancy, patches `collections_service.py` in isolated sandbox, runs pytest, opens PR for Eng review.
2. **Ambiguous Requirement**: `"We need AI to improve agent productivity."` -> Challenges solution-first framing, asks non-redundant PM questions, produces versioned PRD with acceptance criteria & success metrics.
3. **Incorrect Initial Classification**: `"The system is not allowing agents to call customers after 7 PM. Please fix this."` -> Investigates `dialer_policy.py` & `app.log`, revises classification `bug -> config_or_ops` (`RBI-TRAI-2024-07`), does not disable compliance guardrail.
4. **Conflicting Information**: Contradictory stakeholder inputs across separate threads -> Flags first-class `Conflict`, holds PRD without silently overwriting prior agreed decisions, supports PM arbitration.
5. **Failed Autonomous Resolution**: Request to lower `BUSY_LINE` retry to `60s` -> Stages sandbox patch, fails `test_trai_regulatory_cooldown_floor` (300s TRAI floor), rolls back patch, marks hypothesis `refuted`, escalates with diff & test trace.
