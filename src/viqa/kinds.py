"""Coarse column kinds shared by the API and the core stages (moved from api/serialize in T21a)."""
from __future__ import annotations

from typing import Literal


def column_kind(duckdb_type: str) -> Literal["num", "str", "time", "bool"]:
    normalized = duckdb_type.upper()
    numeric = (
        "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER",
        "UBIGINT", "FLOAT", "DOUBLE", "DECIMAL", "REAL",
    )
    if normalized.startswith(numeric):
        return "num"
    if normalized.startswith(("DATE", "TIME", "TIMESTAMP", "INTERVAL")):
        return "time"
    if normalized.startswith("BOOLEAN"):
        return "bool"
    return "str"
