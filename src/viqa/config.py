"""Runtime settings, read from VIQA_* environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.environ.get(f"VIQA_{name}", default)


@dataclass(frozen=True)
class Settings:
    model: str = field(default_factory=lambda: _env("MODEL", "gemini/gemini-3.5-flash-lite"))
    temperature: float = field(default_factory=lambda: float(_env("TEMPERATURE", "0")))
    max_output_tokens: int = field(default_factory=lambda: int(_env("MAX_OUTPUT_TOKENS", "1200")))
    llm_timeout_s: float = field(default_factory=lambda: float(_env("LLM_TIMEOUT_S", "60")))
    max_repairs: int = field(default_factory=lambda: int(_env("MAX_REPAIRS", "2")))
    row_limit: int = field(default_factory=lambda: int(_env("ROW_LIMIT", "1000")))
    query_timeout_s: float = field(default_factory=lambda: float(_env("QUERY_TIMEOUT_S", "20")))
    db_path: str = field(default_factory=lambda: _env("DB_PATH", ""))
