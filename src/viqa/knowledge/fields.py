"""General field dictionary (D17): meanings of common retail columns, used only where the workspace has none.

The workspace catalog (written or uploaded by the user, or accepted AI proposals) always wins. A column
without a meaning gets the dictionary meaning when its whole name matches one of the entry's names after
folding (lowercase, no diacritics, separators as `_`). Partial matches are never used: a wrong meaning is
worse than none.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from viqa.contracts import SchemaContext
from viqa.knowledge.search import fold

FIELDS_FILE = Path(__file__).with_name("builtin_fields.yaml")
GENERAL_MARK = "(tri thức chung)"
# What the importer writes before anyone describes a field: a placeholder, not a meaning.
_PLACEHOLDER = re.compile(r'^(Cột ".*"|Dữ liệu tải lên từ file ".*")$')


def has_meaning(description: str) -> bool:
    """False for empty text and for the importer's placeholders (`Cột "x"`, `Dữ liệu tải lên từ file "x"`)."""
    text = description.strip()
    return bool(text) and not _PLACEHOLDER.match(text)


class FieldSource(BaseModel):
    title: str
    url: str = ""
    accessed: str = ""


class FieldEntry(BaseModel):
    names: list[str] = Field(min_length=1)
    description_vi: str = Field(min_length=1, max_length=200)
    concept: str = ""
    sources: list[FieldSource] = Field(default_factory=list)


def fold_name(name: str) -> str:
    """`Mã_Đơn` -> `ma_don`; `Order ID` -> `order_id`."""
    return re.sub(r"[^a-z0-9]+", "_", fold(name)).strip("_")


class FieldDictionary:
    def __init__(self, entries: list[FieldEntry]):
        self._by_name: dict[str, FieldEntry] = {}
        for entry in entries:
            for name in entry.names:
                key = fold_name(name)
                if key in self._by_name:
                    raise ValueError(f"tên trường bị trùng trong từ điển: {key}")
                self._by_name[key] = entry

    def names(self) -> list[str]:
        return list(self._by_name)

    def match(self, column: str) -> FieldEntry | None:
        return self._by_name.get(fold_name(column))

    @staticmethod
    @lru_cache(maxsize=1)
    def builtin() -> FieldDictionary:
        return FieldDictionary(load_fields())


def load_fields(path: Path = FIELDS_FILE) -> list[FieldEntry]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [FieldEntry.model_validate(item) for item in data.get("fields", [])]


def fill_general(schema: SchemaContext, fields: FieldDictionary) -> tuple[SchemaContext, dict[str, str]]:
    """Copy of `schema` where columns without a meaning get the dictionary one, marked as general.

    Returns the filled schema and `{"table.column": meaning}` for the columns that were filled.
    """
    filled: dict[str, str] = {}
    tables = []
    for table in schema.tables:
        columns = []
        for column in table.columns:
            entry = None if has_meaning(column.description_vi) else fields.match(column.name)
            if entry is None:
                columns.append(column)
                continue
            filled[f"{table.name}.{column.name}"] = entry.description_vi
            columns.append(column.model_copy(update={"description_vi": f"{entry.description_vi} {GENERAL_MARK}"}))
        tables.append(table.model_copy(update={"columns": columns}))
    return schema.model_copy(update={"tables": tables}), filled
