"""Hybrid SQLite FTS5 + Vector Knowledge Store with Continuous Learning."""

import hashlib
import json
import math
import re
import sqlite3
from typing import Any

from ..config import settings
from ..db import new_id, utc_now_iso

try:
    from google import genai
except Exception:  # pragma: no cover
    genai = None


def _hash_embedding(text: str, dims: int = 64) -> list[float]:
    """Deterministic lightweight vector fallback when no embedding API key is configured."""
    vec = [0.0] * dims
    tokens = re.findall(r"[a-z0-9_]+", text.lower())
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:2], "big") % dims
        sign = 1.0 if digest[2] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 5) for v in vec]


def compute_embedding(text: str) -> list[float]:
    if settings.gemini_api_key and genai is not None:
        try:
            client = genai.Client(api_key=settings.gemini_api_key)
            resp = client.models.embed_content(
                model=settings.gemini_embedding_model,
                contents=text[:4000],
            )
            if resp.embeddings and resp.embeddings[0].values:
                return list(resp.embeddings[0].values)
        except Exception:
            pass
    return _hash_embedding(text)


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def add_knowledge_item(
    conn: sqlite3.Connection,
    title: str,
    kind: str,
    content: str,
    tags: list[str] | None = None,
    status: str = "active",
    item_id: str | None = None,
) -> str:
    tags = tags or []
    kid = item_id or new_id("kn")
    embedding = compute_embedding(f"{title}\n{content}\n{' '.join(tags)}")
    conn.execute(
        """
        INSERT OR REPLACE INTO knowledge_items (
            id, title, kind, content, tags_json, status, embedding_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            kid,
            title,
            kind,
            content,
            json.dumps(tags),
            status,
            json.dumps(embedding),
            utc_now_iso(),
        ),
    )
    conn.execute("DELETE FROM knowledge_fts WHERE item_id = ?", (kid,))
    conn.execute(
        "INSERT INTO knowledge_fts (item_id, title, content, tags) VALUES (?, ?, ?, ?)",
        (kid, title, content, " ".join(tags)),
    )
    return kid


def seed_default_knowledge(conn: sqlite3.Connection) -> None:
    existing = conn.execute("SELECT COUNT(*) AS cnt FROM knowledge_items").fetchone()["cnt"]
    if existing > 0:
        return

    seeds = [
        (
            "kn-rule-rbi-7pm",
            "RBI-TRAI-2024-07 Outbound Calling Hours Compliance",
            "business_rule",
            "Outbound collection calls are legally restricted to 08:00-19:00 (7:00 PM) in the customer's local timezone. Requests to 'fix' or 'remove' 7 PM blocks must NEVER bypass compliance without Legal approval; verify whether the block is an intentional compliance restriction or a timezone misconfiguration.",
            ["dialer", "compliance", "7pm", "calling", "rbi", "trai"],
            "active",
        ),
        (
            "kn-rule-trai-retry",
            "TRAI DND Minimum Retry Cooldown (300s)",
            "business_rule",
            "Automated dialer retries to the same customer must wait at least 300 seconds (5 minutes). Patches setting retry delay below 300s fail compliance unit tests.",
            ["dialer", "retry", "cooldown", "sla", "trai"],
            "active",
        ),
        (
            "kn-bug-wa-template",
            "Postmortem BUG-2026-041: WhatsApp Delivery Failures on Unapproved Templates",
            "resolved_bug",
            "Previously resolved incident where customers stopped receiving WhatsApp reminders after deployment switched active_whatsapp_template to an unapproved Meta template (error WA_132001). Resolution: check dialer_config.active_whatsapp_template and whatsapp_events.",
            ["whatsapp", "messages", "template", "WA_132001"],
            "active",
        ),
        (
            "kn-doc-pulsecollect",
            "PulseCollect Product Capabilities & Architecture",
            "product_doc",
            "Existing capabilities: (1) Daily Collections Dashboard aggregating payments vs loan_ledger; (2) CSV settlement export for ops managers only (no PDF/scheduled exports yet); (3) Dialer & retry engine; (4) WhatsApp template worker. Agent AHT is 4.2 mins with 38% spent on manual call notes.",
            ["dashboard", "reports", "export", "productivity", "agent", "capabilities"],
            "active",
        ),
        (
            "kn-prd-hist-reports",
            "PRD-2026-014 (Superseded): Legacy Weekly Email Dump",
            "historical_prd",
            "Legacy proposal for manual FTP report drops. Superseded by self-serve RBAC report downloads; marked outdated so new PRDs do not reuse FTP patterns.",
            ["reports", "download", "ftp", "legacy"],
            "outdated",
        ),
        (
            "kn-feedback-001",
            "Human Feedback Correction: Always Reconcile Ledger Before Escalating Dashboard Drift",
            "feedback",
            "Correction from Engineering Lead: In a prior dashboard ticket, AI escalated without checking whether REVERSED or PENDING payments were included in payments vs loan_ledger. Always inspect collections_service.py, app.log, and payments/loan_ledger tables first.",
            ["dashboard", "collection", "numbers", "ledger", "reversed", "feedback"],
            "active",
        ),
    ]
    for kid, title, kind, content, tags, status in seeds:
        add_knowledge_item(conn, title=title, kind=kind, content=content, tags=tags, status=status, item_id=kid)
    conn.commit()


def search_knowledge(
    conn: sqlite3.Connection,
    query: str,
    limit: int = 5,
    include_outdated: bool = True,
) -> list[dict[str, Any]]:
    tokens = re.findall(r"[a-zA-Z0-9_]{2,}", query.lower())
    fts_scores: dict[str, float] = {}
    if tokens:
        fts_query = " OR ".join(f'"{t}"' for t in tokens[:10])
        try:
            rows = conn.execute(
                """
                SELECT item_id, bm25(knowledge_fts) AS rank
                FROM knowledge_fts
                WHERE knowledge_fts MATCH ?
                LIMIT 20
                """,
                (fts_query,),
            ).fetchall()
            for r in rows:
                # SQLite bm25() returns negative values where smaller (more negative) is better
                relevance = max(0.0, -float(r["rank"]))
                fts_scores[r["item_id"]] = relevance / (1.0 + relevance)
        except sqlite3.OperationalError:
            pass

    q_vec = compute_embedding(query)
    items = conn.execute("SELECT * FROM knowledge_items").fetchall()
    scored: list[dict[str, Any]] = []
    for row in items:
        if not include_outdated and row["status"] != "active":
            continue
        vec = json.loads(row["embedding_json"] or "[]")
        vec_sim = max(0.0, _cosine(q_vec, vec))
        fts_sim = fts_scores.get(row["id"], 0.0)
        # Weight active rules & human feedback slightly higher; penalize outdated docs
        status_mult = 1.0 if row["status"] == "active" else 0.45
        kind_bonus = 0.15 if row["kind"] in ("business_rule", "feedback") else 0.0
        score = round(((0.55 * fts_sim) + (0.45 * vec_sim) + kind_bonus) * status_mult, 4)
        scored.append(
            {
                "id": row["id"],
                "title": row["title"],
                "kind": row["kind"],
                "status": row["status"],
                "content": row["content"],
                "tags": json.loads(row["tags_json"]),
                "score": score,
            }
        )

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:limit]
