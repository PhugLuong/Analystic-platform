"""Load and validate Vietnamese dataset manifests against DuckDB schemas."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import duckdb
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_serializer, model_validator


class ManifestError(ValueError):
    """Raised when a manifest does not satisfy the supported contract."""


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Dataset(_StrictModel):
    name: str
    source: str
    license: str
    period_vi: str
    description_vi: str = Field(min_length=1)


class _Table(_StrictModel):
    description_vi: str = Field(min_length=1)
    primary_key: list[str]
    columns: dict[str, str]

    @model_validator(mode="after")
    def validate_content(self) -> _Table:
        if not self.description_vi.strip():
            raise ValueError("description_vi không được rỗng")
        empty_columns = [name for name, description in self.columns.items() if not description.strip()]
        if empty_columns:
            raise ValueError(f"Mô tả cột không được rỗng: {', '.join(empty_columns)}")
        missing = [column for column in self.primary_key if column not in self.columns]
        if missing:
            raise ValueError(f"Khóa chính nhắc cột chưa khai báo: {', '.join(missing)}")
        return self


class _ForeignKey(_StrictModel):
    table: str
    column: str
    ref_table: str
    ref_column: str
    columns: list[str] = Field(default_factory=list)
    ref_columns: list[str] = Field(default_factory=list)
    origin: str | None = None  # T45a: "auto" (inferred) or "user"; absent in older manifests

    @model_serializer(mode="wrap")
    def _drop_empty_composite(self, handler: Any) -> dict[str, Any]:
        data = handler(self)
        if data.get("origin") is None:
            data.pop("origin", None)
        for key in ("columns", "ref_columns"):
            if not data.get(key):
                data.pop(key, None)
        return data


class _Manifest(_StrictModel):
    dataset: _Dataset
    conventions_vi: list[str]
    currency: str | None = None  # T67: optional money unit of the dataset, e.g. "BRL"
    tables: dict[str, _Table]
    foreign_keys: list[_ForeignKey]

    @model_serializer(mode="wrap")
    def _drop_absent_currency(self, handler: Any) -> dict[str, Any]:
        data = handler(self)
        if data.get("currency") is None:
            data.pop("currency", None)
        return data

    @model_validator(mode="after")
    def validate_references(self) -> _Manifest:
        for foreign_key in self.foreign_keys:
            if foreign_key.table not in self.tables:
                raise ValueError(f"Khóa ngoại nhắc bảng chưa khai báo: {foreign_key.table}")
            if foreign_key.ref_table not in self.tables:
                raise ValueError(f"Khóa ngoại nhắc bảng chưa khai báo: {foreign_key.ref_table}")
            if foreign_key.column not in self.tables[foreign_key.table].columns:
                raise ValueError(f"Khóa ngoại nhắc cột chưa khai báo: {foreign_key.table}.{foreign_key.column}")
            if foreign_key.ref_column not in self.tables[foreign_key.ref_table].columns:
                raise ValueError(f"Khóa ngoại nhắc cột chưa khai báo: {foreign_key.ref_table}.{foreign_key.ref_column}")
            if len(foreign_key.columns) != len(foreign_key.ref_columns):
                raise ValueError(f"Khóa ngoại ghép lệch số cột: {foreign_key.table} -> {foreign_key.ref_table}")
            for column in foreign_key.columns:
                if column not in self.tables[foreign_key.table].columns:
                    raise ValueError(f"Khóa ngoại nhắc cột chưa khai báo: {foreign_key.table}.{column}")
            for column in foreign_key.ref_columns:
                if column not in self.tables[foreign_key.ref_table].columns:
                    raise ValueError(f"Khóa ngoại nhắc cột chưa khai báo: {foreign_key.ref_table}.{column}")
        return self


_CONVENTION_CURRENCY = re.compile(r"(?:tiền tệ|đơn vị tiền)[^()\n]{0,60}\(([A-Z]{3})\)", re.IGNORECASE)
MAX_CURRENCY_CHARS = 10


def manifest_currency(manifest: dict[str, Any]) -> str:
    """T67: the money unit: the optional root key `currency`, else the 3-letter code in a convention
    ("Tiền tệ là real Brazil (BRL)"), else ''."""
    declared = manifest.get("currency")
    if isinstance(declared, str) and declared.strip():
        return declared.strip()[:MAX_CURRENCY_CHARS]
    for sentence in manifest.get("conventions_vi", []):
        match = _CONVENTION_CURRENCY.search(str(sentence))
        if match:
            return match.group(1)
    return ""


def load_manifest(path: str | Path) -> dict[str, Any]:
    """Read a UTF-8 YAML manifest, validate it, and return a Catalog-compatible dict."""
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return _Manifest.model_validate(raw).model_dump()
    except (OSError, yaml.YAMLError, ValidationError, TypeError) as exc:
        raise ManifestError(f"Manifest không hợp lệ: {exc}") from exc


def _quote(identifier: str) -> str:
    return f'"{identifier.replace(chr(34), chr(34) * 2)}"'


def check_manifest(manifest: dict[str, Any], con: duckdb.DuckDBPyConnection) -> list[str]:
    """Return Vietnamese descriptions of schema and integrity mismatches."""
    problems: list[str] = []
    database_columns: dict[str, set[str]] = {}
    for table, column in con.execute(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = 'main' ORDER BY table_name, ordinal_position"
    ).fetchall():
        database_columns.setdefault(table, set()).add(column)

    manifest_tables = manifest.get("tables", {})
    database_tables = set(database_columns)
    declared_tables = set(manifest_tables)
    for table in sorted(database_tables - declared_tables):
        problems.append(f"Bảng {table} có trong CSDL nhưng thiếu trong manifest.")
    for table in sorted(declared_tables - database_tables):
        problems.append(f"Bảng {table} có trong manifest nhưng không có trong CSDL.")

    for table in sorted(database_tables & declared_tables):
        declared_columns = set(manifest_tables[table].get("columns", {}))
        for column in sorted(database_columns[table] - declared_columns):
            problems.append(f"Cột {table}.{column} trong CSDL thiếu mô tả trong manifest.")
        for column in sorted(declared_columns - database_columns[table]):
            problems.append(f"Cột {table}.{column} trong manifest không có trong CSDL.")

        primary_key = manifest_tables[table].get("primary_key", [])
        if primary_key and set(primary_key) <= database_columns[table]:
            quoted_table = _quote(table)
            quoted_columns = [_quote(column) for column in primary_key]
            null_condition = " OR ".join(f"{column} IS NULL" for column in quoted_columns)
            null_count = con.execute(f"SELECT COUNT(*) FROM {quoted_table} WHERE {null_condition}").fetchone()[0]
            if null_count:
                problems.append(f"Khóa chính {table}({', '.join(primary_key)}) có {null_count} dòng chứa NULL.")
            column_list = ", ".join(quoted_columns)
            non_null_condition = " AND ".join(f"{column} IS NOT NULL" for column in quoted_columns)
            duplicate_groups = con.execute(
                f"SELECT COUNT(*) FROM (SELECT {column_list} FROM {quoted_table} "
                f"WHERE {non_null_condition} GROUP BY {column_list} HAVING COUNT(*) > 1) AS duplicates"
            ).fetchone()[0]
            if duplicate_groups:
                problems.append(f"Khóa chính {table}({', '.join(primary_key)}) có {duplicate_groups} giá trị trùng.")

    for foreign_key in manifest.get("foreign_keys", []):
        table = foreign_key["table"]
        column = foreign_key["column"]
        ref_table = foreign_key["ref_table"]
        ref_column = foreign_key["ref_column"]
        if (
            table not in database_columns
            or ref_table not in database_columns
            or column not in database_columns[table]
            or ref_column not in database_columns[ref_table]
        ):
            continue
        orphan_count = con.execute(
            f"SELECT COUNT(*) FROM {_quote(table)} AS child "
            f"WHERE child.{_quote(column)} IS NOT NULL AND NOT EXISTS ("
            f"SELECT 1 FROM {_quote(ref_table)} AS parent "
            f"WHERE parent.{_quote(ref_column)} = child.{_quote(column)})"
        ).fetchone()[0]
        if orphan_count:
            problems.append(f"Khóa ngoại {table}.{column} -> {ref_table}.{ref_column} có {orphan_count} dòng mồ côi.")
    return problems
