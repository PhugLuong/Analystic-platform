"""Runtime settings, read from VIQA_* environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


def _env(name: str, default: str) -> str:
    return os.environ.get(f"VIQA_{name}", default)


def _bool_env(name: str, default: str) -> bool:
    value = _env(name, default)
    if value not in {"0", "1"}:
        raise ValueError(f"VIQA_{name} phải là 1 hoặc 0")
    return value == "1"


def _style_env(name: str, default: str) -> int:
    value = _env(name, default)
    if value not in {"0", "1", "2", "3"}:
        raise ValueError(f"VIQA_{name} phải là 0, 2 hoặc 3")
    return int(value)


def _origins() -> tuple[str, ...]:
    return tuple(value.strip() for value in _env("CORS_ORIGINS", "http://localhost:5173").split(",") if value.strip())


@dataclass(frozen=True)
class Settings:
    model: str = field(default_factory=lambda: _env("MODEL", "gemini/gemini-3.5-flash-lite"))
    api_base: str = field(default_factory=lambda: _env("API_BASE", ""))
    api_key_env: str = field(default_factory=lambda: _env("API_KEY_ENV", ""))
    json_mode: Literal["json_schema", "json_object", "prompt"] = field(
        default_factory=lambda: _env("JSON_MODE", "json_schema")  # type: ignore[arg-type]
    )
    temperature: float = field(default_factory=lambda: float(_env("TEMPERATURE", "0")))
    max_output_tokens: int = field(default_factory=lambda: int(_env("MAX_OUTPUT_TOKENS", "1200")))
    llm_timeout_s: float = field(default_factory=lambda: float(_env("LLM_TIMEOUT_S", "120")))
    max_repairs: int = field(default_factory=lambda: int(_env("MAX_REPAIRS", "2")))
    row_limit: int = field(default_factory=lambda: int(_env("ROW_LIMIT", "1000")))
    query_timeout_s: float = field(default_factory=lambda: float(_env("QUERY_TIMEOUT_S", "20")))
    prompt_conventions: bool = field(default_factory=lambda: _bool_env("PROMPT_CONVENTIONS", "1"))
    planner: bool = field(default_factory=lambda: _bool_env("PLANNER", "1"))
    shape_check: bool = field(default_factory=lambda: _bool_env("SHAPE_CHECK", "1"))
    sql_lint: bool = field(default_factory=lambda: _bool_env("SQL_LINT", "1"))  # T29b
    sql_value_check: bool = field(default_factory=lambda: _bool_env("SQL_VALUE_CHECK", "1"))  # T38b
    sql_fanout_check: bool = field(default_factory=lambda: _bool_env("SQL_FANOUT_CHECK", "1"))  # T59b
    knowledge: bool = field(default_factory=lambda: _bool_env("KNOWLEDGE", "1"))
    # T62: column roles measured from the data go into the schema text; 0 gives the schema as before.
    data_profile: bool = field(default_factory=lambda: _bool_env("DATA_PROFILE", "1"))
    # T17b: one extra LLM call per answer for the insight; the benchmark always turns it off.
    insight: bool = field(default_factory=lambda: _bool_env("INSIGHT", "1"))
    # T53b: the analyst-style insight (parts, hypothesis label, per-sentence number check) and its style cards.
    # VIQA_INSIGHT_STYLE=0 keeps the old prompt (V0), 2 is V2 (1 reads as 2), 3 is V3 (T56b, the default): the note
    # follows the chart that is drawn. VIQA_INSIGHT_CARDS=0 leaves the cards out of the new prompts.
    insight_style: int = field(default_factory=lambda: _style_env("INSIGHT_STYLE", "3"))
    insight_cards: bool = field(default_factory=lambda: _bool_env("INSIGHT_CARDS", "1"))
    knowledge_root: str = field(default_factory=lambda: _env("KNOWLEDGE_ROOT", "knowledge"))
    knowledge_top_k: int = field(default_factory=lambda: int(_env("KNOWLEDGE_TOP_K", "4")))
    # T26d (D18): general knowledge retrieval. bm25 | vector | hybrid | all (every item, T26e baseline)
    # | auto (T26f: all while the store fits KNOWLEDGE_BUDGET characters, else hybrid);
    # vector modes need a local embedding model.
    retrieval: str = field(default_factory=lambda: _env("RETRIEVAL", "auto"))
    knowledge_budget: int = field(default_factory=lambda: int(_env("KNOWLEDGE_BUDGET", "12000")))
    # T23b: few-shot examples from the exemplar bank (another public dataset) in the SQL and insight prompts.
    # Off until the EA ablation says it helps; needs the knowledge switch on.
    exemplars: bool = field(default_factory=lambda: _bool_env("EXEMPLARS", "0"))
    exemplars_k: int = field(default_factory=lambda: int(_env("EXEMPLARS_K", "3")))
    # T14a: login with two roles; on by default since T14b (VIQA_AUTH=0 turns it off for local runs).
    auth: bool = field(default_factory=lambda: _bool_env("AUTH", "1"))
    auth_ttl_h: float = field(default_factory=lambda: float(_env("AUTH_TTL_H", "12")))
    auth_secure: bool = field(default_factory=lambda: _bool_env("AUTH_SECURE", "0"))
    # T18c: the planner may ask back with choices when a question has several readings; the benchmark turns it off.
    clarify: bool = field(default_factory=lambda: _bool_env("CLARIFY", "1"))
    # T18a: at most this many analyses the report agent runs for one storytelling report.
    report_steps: int = field(default_factory=lambda: int(_env("REPORT_STEPS", "5")))
    embed_model: str = field(default_factory=lambda: _env("EMBED_MODEL", "bge-m3"))
    embed_dir: str = field(default_factory=lambda: _env("EMBED_DIR", "models"))
    embed_min_sim: str = field(default_factory=lambda: _env("EMBED_MIN_SIM", ""))  # empty: the model's calibrated value
    vectors_path: str = field(default_factory=lambda: _env("VECTORS_PATH", ""))
    llm_min_interval_s: float = field(default_factory=lambda: float(_env("LLM_MIN_INTERVAL_S", "0")))
    db_path: str = field(default_factory=lambda: _env("DB_PATH", ""))
    manifest_path: str = field(default_factory=lambda: _env("MANIFEST_PATH", "bench/retail/manifest.yaml"))
    models_path: str = field(default_factory=lambda: _env("MODELS_PATH", "config/models.yaml"))
    workspace_root: str = field(default_factory=lambda: _env("WORKSPACE_ROOT", "workspaces"))
    sessions_db: str = field(default_factory=lambda: _env("SESSIONS_DB", ""))
    samples_path: str = field(default_factory=lambda: _env("SAMPLES_PATH", "config/samples.yaml"))
    upload_max_mb: int = field(default_factory=lambda: int(_env("UPLOAD_MAX_MB", "50")))
    upload_max_files: int = field(default_factory=lambda: int(_env("UPLOAD_MAX_FILES", "10")))
    max_workspaces: int = field(default_factory=lambda: int(_env("MAX_WORKSPACES", "20")))
    cors_origins: tuple[str, ...] = field(default_factory=_origins)

    def __post_init__(self) -> None:
        if self.retrieval not in {"bm25", "vector", "hybrid", "all", "auto"}:
            raise ValueError(f"VIQA_RETRIEVAL không hợp lệ: {self.retrieval}")
        if not self.vectors_path:
            object.__setattr__(self, "vectors_path", str(Path(self.knowledge_root) / "vectors.duckdb"))
        if not self.sessions_db:
            object.__setattr__(self, "sessions_db", str(Path(self.workspace_root) / "sessions.sqlite"))
        if self.json_mode not in {"json_schema", "json_object", "prompt"}:
            raise ValueError(f"VIQA_JSON_MODE không hợp lệ: {self.json_mode}")
