from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import sqlglot
import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from viqa.bench.difficulty import classify_difficulty

Group = Literal["single_table", "multi_table", "aggregate_rank", "time_window", "out_of_scope"]
Split = Literal["dev", "test"]


class BenchCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    question: str
    group: Group
    split: Split
    ordered: bool = False
    gold_sql: str | None = None
    source: str = ""
    notes: str = ""

    @field_validator("id")
    @classmethod
    def valid_id(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z0-9_]+", value):
            raise ValueError("id chỉ gồm [a-z0-9_]+")
        return value

    @field_validator("question")
    @classmethod
    def nonempty_question(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("question không được rỗng")
        return value

    @property
    def difficulty(self) -> str:
        return classify_difficulty(self.gold_sql)


def _outer_order_by(sql: str) -> bool:
    try:
        return sqlglot.parse_one(sql, read="duckdb").args.get("order") is not None
    except sqlglot.errors.SqlglotError:
        return False


def load_cases(path: str | Path) -> list[BenchCase]:
    try:
        document = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as err:
        raise ValueError(f"Không đọc được file câu hỏi: {err}") from err
    errors: list[str] = []
    if not isinstance(document, dict) or document.get("version") != 1:
        errors.append("version: phải bằng 1")
    raw_cases = document.get("cases", []) if isinstance(document, dict) else []
    if not isinstance(raw_cases, list):
        raise ValueError("cases: phải là danh sách")
    cases: list[BenchCase] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_cases, 1):
        label = raw.get("id", f"vị trí {index}") if isinstance(raw, dict) else f"vị trí {index}"
        raw_id = raw.get("id") if isinstance(raw, dict) else None
        if isinstance(raw_id, str):
            if raw_id in seen:
                errors.append(f"{raw_id}: id trùng")
            seen.add(raw_id)
        if isinstance(raw, dict) and raw.get("ordered") is True and isinstance(raw.get("gold_sql"), str):
            if not _outer_order_by(raw["gold_sql"]):
                errors.append(f"{label}: ordered=true yêu cầu ORDER BY ở câu ngoài cùng")
        try:
            item = BenchCase.model_validate(raw)
        except ValidationError as err:
            for detail in err.errors(include_url=False):
                location = ".".join(str(part) for part in detail["loc"])
                errors.append(f"{label}: {location}: {detail['msg']}")
            continue
        is_oos = item.group == "out_of_scope"
        if is_oos != (not item.gold_sql or not item.gold_sql.strip()):
            errors.append(f"{item.id}: out_of_scope phải và chỉ phải không có gold_sql")
        cases.append(item)
    if errors:
        raise ValueError("File câu hỏi không hợp lệ:\n- " + "\n- ".join(errors))
    return cases
