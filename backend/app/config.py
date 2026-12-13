"""Configuration, model pricing, and RBAC settings."""

from pathlib import Path
import sys
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT_DIR / ".env"), extra="ignore")

    gemini_api_key: str = ""
    gemini_fast_model: str = "gemini-3.1-flash-lite"
    gemini_reasoning_model: str = "gemini-4-hydrogen"
    gemini_embedding_model: str = "gemini-embedding-001"

    app_env: str = "development"
    database_path: str = str(ROOT_DIR / "backend" / "data" / "platform.db")
    sandbox_root: str = str(ROOT_DIR / "sandbox_app")
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174"
    max_agent_steps: int = 8
    max_case_budget_usd: float = 0.25

    @model_validator(mode="after")
    def _resolve_repo_relative_paths(self) -> "Settings":
        db_p = Path(self.database_path)
        if not db_p.is_absolute():
            self.database_path = str((ROOT_DIR / db_p).resolve())
        sbx_p = Path(self.sandbox_root)
        if not sbx_p.is_absolute():
            self.sandbox_root = str((ROOT_DIR / sbx_p).resolve())
        return self


# Approximate USD per 1M tokens for cost observability
MODEL_PRICING_PER_1M: dict[str, dict[str, float]] = {
    "gemini-3.1-flash-lite": {"input": 0.08, "output": 0.30},
    "gemini-3.8-flash": {"input": 0.15, "output": 0.60},
    "gemini-4-hydrogen": {"input": 1.25, "output": 10.00},
    "gemini-2.5-flash": {"input": 0.15, "output": 0.60},
    "gemini-2.5-pro": {"input": 1.25, "output": 10.00},
    "deterministic-fallback": {"input": 0.0, "output": 0.0},
}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    rates = MODEL_PRICING_PER_1M.get(model, {"input": 0.50, "output": 2.00})
    return round(
        (input_tokens / 1_000_000) * rates["input"]
        + (output_tokens / 1_000_000) * rates["output"],
        6,
    )


settings = Settings()
