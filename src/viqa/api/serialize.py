from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError


def jsonable(value: object) -> object:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Decimal):
        converted = float(value)
        return converted if math.isfinite(converted) else None
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, bytes):
        return value.hex()
    return str(value)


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


def computed_columns(sql: str, n: int) -> list[bool]:
    fallback = [False] * n
    try:
        tree = parse_one(sql, read="duckdb")
    except (SqlglotError, ValueError):
        return fallback
    while isinstance(tree, exp.SetOperation):
        tree = tree.this
    if not isinstance(tree, exp.Select) or len(tree.expressions) != n:
        return fallback
    values: list[bool] = []
    for expression in tree.expressions:
        unaliased = expression.this if isinstance(expression, exp.Alias) else expression
        if isinstance(unaliased, exp.Star) or (isinstance(unaliased, exp.Column) and unaliased.is_star):
            return fallback
        values.append(not isinstance(unaliased, exp.Column))
    return values
