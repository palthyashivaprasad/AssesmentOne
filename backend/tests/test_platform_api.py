"""Integration tests for FastAPI control plane, knowledge learning, RBAC, and scenarios."""

from pathlib import Path
import tempfile

from fastapi.testclient import TestClient

from backend.app.config import settings
from backend.app.db import init_db
from backend.app.main import app


def test_end_to_end_whatsapp_and_feedback_learning() -> None:
    orig_db = settings.database_path
    with tempfile.TemporaryDirectory() as tmp:
        settings.database_path = str(Path(tmp) / "test_api.db")
        init_db(settings.database_path)
        try:
            with TestClient(app) as client:
                health = client.get("/api/health").json()
                assert health["status"] == "ok"
                assert health["knowledge_items"] >= 6

                res = client.post(
                    "/api/cases",
                    json={
                        "title": "WhatsApp Failure",
                        "initial_message": "Customers are not receiving WhatsApp messages.",
                        "reporter_name": "Priya",
                        "reporter_role": "operations",
                    },
                )
                assert res.status_code == 200
                body = res.json()
                assert body["case"]["belief_state"]["classification"] == "duplicate"
                assert "WA_132001" in body["turn"]["reply"]

                fb = client.post(
                    f"/api/cases/{body['case']['id']}/feedback",
                    json={
                        "actor_name": "Rohan",
                        "actor_role": "engineer",
                        "correction": "Always verify Meta template approval status before deploying config.",
                    },
                )
                assert fb.status_code == 200
                hits = client.get("/api/knowledge?q=Meta+template+approval").json()
                assert any("Meta template approval" in h["content"] for h in hits)
        finally:
            settings.database_path = orig_db


def test_prd_preserves_agreed_decisions_after_conflict_resolution() -> None:
    orig_db = settings.database_path
    with tempfile.TemporaryDirectory() as tmp:
        settings.database_path = str(Path(tmp) / "test_prd.db")
        init_db(settings.database_path)
        try:
            with TestClient(app) as client:
                r1 = client.post(
                    "/api/cases",
                    json={
                        "title": "Report Downloads",
                        "initial_message": "We need an option to download reports.",
                        "reporter_name": "Priya",
                        "reporter_role": "operations",
                    },
                ).json()
                cid = r1["case"]["id"]

                # Clarify enough to generate PRD v1
                r2 = client.post(
                    f"/api/cases/{cid}/messages",
                    json={
                        "content": "Ops managers need a daily CSV reconciliation download with p95 under 4 seconds.",
                        "sender_name": "Priya",
                        "sender_role": "operations",
                    },
                ).json()
                assert len(r2["case"]["prd_versions"]) == 1
                v1_agreed = r2["case"]["prd_versions"][0]["agreed_decisions"]
                assert len(v1_agreed) >= 1

                # Second stakeholder introduces conflict
                r3 = client.post(
                    f"/api/cases/{cid}/messages",
                    json={
                        "content": "All agents must get PDF and Excel export too.",
                        "sender_name": "Vikram",
                        "sender_role": "product_manager",
                    },
                ).json()
                assert r3["case"]["status"] == "conflict_pending"
                conf_id = r3["case"]["conflicts"][0]["id"]

                # Resolve conflict -> PRD v2 preserves v1_agreed + adds resolution
                r4 = client.post(
                    f"/api/cases/{cid}/conflicts/{conf_id}/resolve",
                    json={
                        "actor_name": "Aarav",
                        "actor_role": "product_manager",
                        "chosen_option": "merged",
                        "merged_decision": "CSV & PDF for Ops/Finance only; agents get read-only summary view.",
                    },
                ).json()
                assert r4["prd_versions"][0]["version"] == 2
                v2_agreed = r4["prd_versions"][0]["agreed_decisions"]
                for item in v1_agreed:
                    assert item in v2_agreed
        finally:
            settings.database_path = orig_db
