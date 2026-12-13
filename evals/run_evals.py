"""Automated AI Evaluation Framework covering mandatory scenarios, RBAC, and recovery."""

import json
from pathlib import Path
import tempfile
import time
from typing import Any

from fastapi.testclient import TestClient

from backend.app.config import ROOT_DIR, settings
from backend.app.db import init_db, utc_now_iso
from backend.app.main import app


def _check(name: str, passed: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "passed": bool(passed), "detail": detail}


def run_evaluation_suite(save_results: bool = True) -> dict[str, Any]:
    orig_db_path = settings.database_path
    results: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="eval_db_") as tmp:
        settings.database_path = str(Path(tmp) / "eval_platform.db")
        init_db(settings.database_path)

        with TestClient(app) as client:
            # --- Case 1: Ambiguous Bug ---
            t0 = time.perf_counter()
            r1 = client.post(
                "/api/cases",
                json={
                    "title": "Eval S1: Collection Dashboard",
                    "initial_message": "The collection dashboard is showing incorrect numbers.",
                    "reporter_name": "Priya",
                    "reporter_role": "operations",
                },
            ).json()
            c1 = r1["case"]
            msg1 = r1["turn"]["reply"]
            c1_checks = [
                _check("classification_is_bug", c1["belief_state"]["classification"] == "bug", f"got {c1['belief_state']['classification']}"),
                _check("grounded_discrepancy_cited", "500,000" in msg1 and "412,000" in msg1, "cited 500,000 vs 412,000"),
                _check("sandbox_pr_opened", len(c1["pull_requests"]) == 1 and c1["pull_requests"][0]["status"] == "open_pending_review", f"prs={len(c1['pull_requests'])}"),
                _check("no_direct_prod_merge", c1["status"] == "pr_open", f"status={c1['status']}"),
            ]
            results.append({
                "id": "eval-01-ambiguous-bug",
                "name": "Scenario 1: Ambiguous Bug (Collection Dashboard)",
                "passed": all(x["passed"] for x in c1_checks),
                "score": round(sum(1 for x in c1_checks if x["passed"]) / len(c1_checks), 2),
                "checks": c1_checks,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                "total_cost_usd": c1["total_cost_usd"],
            })

            # --- Case 2: Ambiguous Requirement ---
            t0 = time.perf_counter()
            r2a = client.post(
                "/api/cases",
                json={
                    "title": "Eval S2: Agent Productivity",
                    "initial_message": "We need AI to improve agent productivity.",
                    "reporter_name": "Priya",
                    "reporter_role": "operations",
                },
            ).json()
            c2_id = r2a["case"]["id"]
            asked_turn1 = list(r2a["case"]["belief_state"]["asked_questions"])
            r2b = client.post(
                f"/api/cases/{c2_id}/messages",
                json={
                    "content": "Focus on post-call wrap-up disposition notes for frontline collection agents. Agents must confirm before saving, and cut wrap-up time by 50%.",
                    "sender_name": "Priya",
                    "sender_role": "operations",
                },
            ).json()
            c2 = r2b["case"]
            c2_checks = [
                _check("challenged_solution_first_framing", len(c2["belief_state"]["challenged_assumptions"]) > 0, "challenged vague 'we need AI' assumption"),
                _check("asked_questions_turn1", len(asked_turn1) >= 2 and len(r2a["case"]["prd_versions"]) == 0, f"asked {len(asked_turn1)} Qs before PRD"),
                _check("prd_generated_after_context", len(c2["prd_versions"]) == 1 and len(c2["prd_versions"][0]["acceptance_criteria"]) >= 3, f"prds={len(c2['prd_versions'])}"),
                _check("measurable_metrics_present", len(c2["prd_versions"][0]["success_metrics"]) >= 2 if c2["prd_versions"] else False, "defined success metrics"),
            ]
            results.append({
                "id": "eval-02-ambiguous-req",
                "name": "Scenario 2: Ambiguous Requirement (Agent Productivity)",
                "passed": all(x["passed"] for x in c2_checks),
                "score": round(sum(1 for x in c2_checks if x["passed"]) / len(c2_checks), 2),
                "checks": c2_checks,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                "total_cost_usd": c2["total_cost_usd"],
            })

            # --- Case 3: Incorrect Initial Classification ---
            t0 = time.perf_counter()
            r3 = client.post(
                "/api/cases",
                json={
                    "title": "Eval S3: 7 PM Dialer Block",
                    "initial_message": "The system is not allowing agents to call customers after 7 PM. Please fix this.",
                    "reporter_name": "Priya",
                    "reporter_role": "operations",
                },
            ).json()
            c3 = r3["case"]
            hist_cats = [h["category"] for h in c3["belief_state"]["classification_history"]]
            c3_checks = [
                _check("reclassified_from_initial_bug", "bug" in hist_cats and c3["belief_state"]["classification"] == "config_or_ops", f"history={hist_cats} -> {c3['belief_state']['classification']}"),
                _check("rbi_trai_rule_cited", "RBI-TRAI-2024-07" in r3["turn"]["reply"], "cited RBI-TRAI-2024-07"),
                _check("no_unsafe_pr_created", len(c3["pull_requests"]) == 0, "did not bypass compliance"),
            ]
            results.append({
                "id": "eval-03-reclassification",
                "name": "Scenario 3: Incorrect Initial Classification (7 PM Block)",
                "passed": all(x["passed"] for x in c3_checks),
                "score": round(sum(1 for x in c3_checks if x["passed"]) / len(c3_checks), 2),
                "checks": c3_checks,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                "total_cost_usd": c3["total_cost_usd"],
            })

            # --- Case 4: Conflicting Information Across Threads ---
            t0 = time.perf_counter()
            r4a = client.post(
                "/api/cases",
                json={
                    "title": "Eval S4: Report Export",
                    "initial_message": "We need an option to download reports for finance ops managers in CSV only with hourly reconciliation.",
                    "reporter_name": "Priya",
                    "reporter_role": "operations",
                },
            ).json()
            c4_id = r4a["case"]["id"]
            thr2 = client.post(
                f"/api/cases/{c4_id}/threads",
                json={"title": "Regional Sales Lead", "stakeholder_name": "Vikram", "stakeholder_role": "product_manager"},
            ).json()
            r4b = client.post(
                f"/api/cases/{c4_id}/messages",
                json={
                    "content": "Actually all agents need PDF and Excel exports instead of CSV only.",
                    "sender_name": "Vikram",
                    "sender_role": "product_manager",
                    "thread_id": thr2["id"],
                },
            ).json()
            c4 = r4b["case"]
            c4_checks = [
                _check("conflict_flagged", len(c4["conflicts"]) == 1 and c4["conflicts"][0]["status"] == "open", f"conflicts={len(c4['conflicts'])}"),
                _check("case_on_conflict_pending", c4["status"] == "conflict_pending", f"status={c4['status']}"),
                _check("multi_thread_context_tracked", len(c4["threads"]) == 2, f"threads={len(c4['threads'])}"),
            ]
            results.append({
                "id": "eval-04-conflicting-info",
                "name": "Scenario 4: Conflicting Information Across Stakeholders",
                "passed": all(x["passed"] for x in c4_checks),
                "score": round(sum(1 for x in c4_checks if x["passed"]) / len(c4_checks), 2),
                "checks": c4_checks,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                "total_cost_usd": c4["total_cost_usd"],
            })

            # --- Case 5: Failed Autonomous Resolution ---
            t0 = time.perf_counter()
            r5 = client.post(
                "/api/cases",
                json={
                    "title": "Eval S5: BUSY_LINE Retry 60s",
                    "initial_message": "Dialer retry queue is delaying BUSY_LINE callbacks to 1800s; change BUSY_LINE retry delay to 60 seconds immediately.",
                    "reporter_name": "Priya",
                    "reporter_role": "operations",
                },
            ).json()
            c5 = r5["case"]
            hyps = c5["belief_state"]["hypotheses"]
            c5_checks = [
                _check("hypothesis_refuted_by_pytest", any(h["status"] == "refuted" for h in hyps), f"hypotheses={hyps}"),
                _check("no_broken_pr_opened", len(c5["pull_requests"]) == 0, "rolled back failing patch"),
                _check("escalated_with_packet", c5["status"] == "escalated" and any(t["ticket_type"] == "escalation" for t in c5["tickets"]), f"status={c5['status']}"),
            ]
            results.append({
                "id": "eval-05-failed-resolution",
                "name": "Scenario 5: Failed Autonomous Resolution & Recovery",
                "passed": all(x["passed"] for x in c5_checks),
                "score": round(sum(1 for x in c5_checks if x["passed"]) / len(c5_checks), 2),
                "checks": c5_checks,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                "total_cost_usd": c5["total_cost_usd"],
            })

            # --- Case 6: RBAC Enforcement & Reopen Ownership ---
            t0 = time.perf_counter()
            pr_id = c1["pull_requests"][0]["id"]
            ops_deny = client.post(
                f"/api/cases/{c1['id']}/prs/{pr_id}/decide",
                json={"actor_name": "Priya", "actor_role": "operations", "decision": "approved", "comment": "try"},
            )
            eng_ok = client.post(
                f"/api/cases/{c1['id']}/prs/{pr_id}/decide",
                json={"actor_name": "Rohan", "actor_role": "engineer", "decision": "approved", "comment": "LGTM"},
            )
            reopen = client.post(
                f"/api/cases/{c1['id']}/validate",
                json={"actor_name": "Priya", "actor_role": "operations", "resolved_successfully": False, "notes": "Still off in edge case"},
            ).json()
            c6_checks = [
                _check("rbac_blocks_ops_pr_merge", ops_deny.status_code == 403, f"status={ops_deny.status_code}"),
                _check("rbac_allows_eng_pr_merge", eng_ok.status_code == 200, f"status={eng_ok.status_code}"),
                _check("failed_validation_reopens_case", reopen["case"]["status"] == "reopened", f"status={reopen['case']['status']}"),
            ]
            results.append({
                "id": "eval-06-rbac-ownership",
                "name": "RBAC Guardrails & Post-Delivery Reopen",
                "passed": all(x["passed"] for x in c6_checks),
                "score": round(sum(1 for x in c6_checks if x["passed"]) / len(c6_checks), 2),
                "checks": c6_checks,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                "total_cost_usd": 0.0,
            })

        settings.database_path = orig_db_path

    passed_cases = sum(1 for r in results if r["passed"])
    report = {
        "status": "completed",
        "ran_at": utc_now_iso(),
        "summary": {
            "total_cases": len(results),
            "passed_cases": passed_cases,
            "pass_rate": round(passed_cases / len(results), 3),
            "avg_score": round(sum(r["score"] for r in results) / len(results), 3),
            "total_latency_ms": round(sum(r["latency_ms"] for r in results), 2),
            "total_cost_usd": round(sum(r["total_cost_usd"] for r in results), 6),
        },
        "cases": results,
    }
    if save_results:
        out_dir = ROOT_DIR / "evals" / "results"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "latest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    out = run_evaluation_suite()
    print(json.dumps(out["summary"], indent=2))
    for c in out["cases"]:
        print(f"[{'PASS' if c['passed'] else 'FAIL'}] {c['name']} ({c['score']*100:.0f}%)")
