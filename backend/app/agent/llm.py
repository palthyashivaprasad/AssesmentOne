"""Tiered LLM client (Google Gemini API) with cost tracking and deterministic fallback."""

import json
import re
import time
from typing import Any

from ..config import estimate_cost_usd, settings
from ..schemas import BeliefState, RequestCategory
from .prompts import SYSTEM_PROMPT

try:
    from google import genai
    from google.genai import types
except Exception:  # pragma: no cover
    genai = None
    types = None


def select_model_tier(belief: BeliefState, step_index: int, latest_user_msg: str) -> str:
    """Cost- and latency-aware tiered routing between Flash and Pro."""
    if not settings.gemini_api_key or genai is None:
        return "deterministic-fallback"

    msg_lower = latest_user_msg.lower()
    complex_signals = (
        "conflict",
        "prd",
        "patch",
        "escalat",
        "contradict",
        "fail",
        "retry",
        "architecture",
    )
    if step_index >= 4 or any(tok in msg_lower for tok in complex_signals):
        return settings.gemini_reasoning_model
    return settings.gemini_fast_model


def call_gemini_step(
    context_payload: dict[str, Any],
    model_name: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Invoke Gemini with structured JSON output, returning (decision, telemetry)."""
    if not settings.gemini_api_key or genai is None or types is None:
        raise RuntimeError("Gemini API key or SDK unavailable")

    client = genai.Client(api_key=settings.gemini_api_key)
    prompt_text = (
        "Current Case Context (JSON):\n"
        + json.dumps(context_payload, indent=2)
        + "\n\nDecide the next single action in JSON."
    )

    started = time.perf_counter()
    last_err: Exception | None = None
    active_model = model_name
    for attempt in range(2):
        try:
            response = client.models.generate_content(
                model=active_model,
                contents=prompt_text,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    temperature=0.15,
                ),
            )
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            raw_text = (response.text or "").strip()
            # Strip markdown fences if model emits them despite mime_type
            raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL)
            parsed = json.loads(raw_text)

            usage = getattr(response, "usage_metadata", None)
            in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
            telemetry = {
                "model": active_model,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "cost_usd": estimate_cost_usd(active_model, in_tok, out_tok),
                "latency_ms": latency_ms,
            }
            return parsed, telemetry
        except Exception as exc:
            last_err = exc
            err_str = str(exc)
            if any(code in err_str for code in ("404", "NOT_FOUND", "503", "UNAVAILABLE", "RESOURCE_EXHAUSTED")):
                if active_model != settings.gemini_fast_model:
                    active_model = settings.gemini_fast_model
                    continue
            prompt_text += f"\n\nPrevious response failed JSON parsing/validation ({exc}). Return ONLY valid JSON."
    raise RuntimeError(f"Gemini step failed after retries: {last_err}")
