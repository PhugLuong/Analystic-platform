from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from viqa.kinds import column_kind  # noqa: F401 - re-exported; moved for the core stages (T21a)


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
