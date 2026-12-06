"""Central configuration for PromptOpt.

Settings come from environment variables (optionally a ``.env`` file) and can be
overridden at runtime from the Streamlit Settings page. Secrets are never logged;
use :meth:`Settings.redacted` whenever a settings snapshot must be shown or stored.
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, Optional

try:  # python-dotenv is optional at import time
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - dotenv missing is not fatal
    pass

PROJECT_ROOT = Path(__file__).resolve().parent
SECRET_FIELDS = ("db_password", "llm_api_key")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(f"PROMPTOPT_{name}", default)


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


def _env_opt_float(name: str, default: Optional[float]) -> Optional[float]:
    raw = os.environ.get(f"PROMPTOPT_{name}")
    if raw is None:
        return default
    raw = raw.strip()
    if raw == "":
        return None
    try:
        return float(raw)
    except ValueError:
        return default


@dataclass
class AdaptiveConfig:
    """Rule configuration for the adaptive strategy selector.

    ``complexity_strategy`` maps the first-round strategy per complexity level.
    Set a rule flag to ``False`` to disable it, which allows ablation studies.
    """

    complexity_strategy: Dict[str, str] = field(
        default_factory=lambda: {
            "SIMPLE": "zero_shot",
            "MODERATE": "few_shot",
            "COMPLEX": "few_shot_constraint",
        }
    )
    correlated_to_constraint: bool = True
    window_to_constraint: bool = True
    use_execution_feedback: bool = True
    use_self_refinement: bool = True
    # Stop refining when the latest verified candidate improves on the best by less than this (%).
    min_useful_improvement_pct: float = 5.0


@dataclass
class Settings:
    """All runtime settings. Defaults come from the environment."""

    # PostgreSQL
    db_host: str = field(default_factory=lambda: _env("DB_HOST", "localhost"))
    db_port: int = field(default_factory=lambda: _env_int("DB_PORT", 5432))
    db_name: str = field(default_factory=lambda: _env("DB_NAME", "promptopt_sample"))
    db_user: str = field(default_factory=lambda: _env("DB_USER", "promptopt_ro"))
    db_password: str = field(default_factory=lambda: _env("DB_PASSWORD", "promptopt_ro"))

    # LLM
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "openai"))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "gpt-4o-mini"))
    llm_api_key: str = field(default_factory=lambda: _env("LLM_API_KEY", os.environ.get("OPENAI_API_KEY", "")))
    llm_base_url: str = field(default_factory=lambda: _env("LLM_BASE_URL", ""))
    llm_temperature: Optional[float] = field(default_factory=lambda: _env_opt_float("LLM_TEMPERATURE", 0.0))
    llm_timeout_s: float = field(default_factory=lambda: _env_float("LLM_TIMEOUT_S", 60.0))
    llm_max_retries: int = field(default_factory=lambda: _env_int("LLM_MAX_RETRIES", 3))
    llm_json_mode: bool = True

    # Optimisation and benchmarking
    max_refinement_iterations: int = field(default_factory=lambda: _env_int("MAX_ITERATIONS", 3))
    statement_timeout_ms: int = field(default_factory=lambda: _env_int("STATEMENT_TIMEOUT_MS", 30000))
    benchmark_runs: int = field(default_factory=lambda: _env_int("BENCHMARK_REPETITIONS", 5))
    semantic_max_rows: int = field(default_factory=lambda: _env_int("RESULT_ROW_LIMIT", 10000))
    success_threshold_pct: float = field(default_factory=lambda: _env_float("SUCCESS_THRESHOLD_PCT", 5.0))
    llm_max_tokens: int = field(default_factory=lambda: _env_int("LLM_MAX_TOKENS", 2048))

    # Storage and logging
    experiment_db: str = field(default_factory=lambda: _env("EXPERIMENT_DB", "experiments/promptopt_experiments.db"))
    log_level: str = field(default_factory=lambda: _env("LOG_LEVEL", "INFO"))
    log_file: str = field(default_factory=lambda: _env("LOG_FILE", "experiments/promptopt.log"))

    adaptive: AdaptiveConfig = field(default_factory=AdaptiveConfig)

    # ------------------------------------------------------------------
    @property
    def experiment_db_path(self) -> Path:
        p = Path(self.experiment_db)
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def log_file_path(self) -> Optional[Path]:
        if not self.log_file:
            return None
        p = Path(self.log_file)
        return p if p.is_absolute() else PROJECT_ROOT / p

    def secrets(self) -> list[str]:
        """Return non-empty secret values (used by the log redaction filter)."""
        return [getattr(self, f) for f in SECRET_FIELDS if getattr(self, f)]

    def redacted(self) -> Dict[str, Any]:
        """Settings as a dict with secrets replaced by a marker. Safe to store/display."""
        data = asdict(self)
        for name in SECRET_FIELDS:
            data[name] = "***set***" if data.get(name) else ""
        return data

    def llm_configured(self) -> bool:
        """True when an API key is present (or a keyless local endpoint is configured)."""
        return bool(self.llm_api_key) or bool(self.llm_base_url and "localhost" in self.llm_base_url)

    def copy(self, **overrides: Any) -> "Settings":
        data = {f.name: getattr(self, f.name) for f in fields(self)}
        data.update(overrides)
        return Settings(**data)
