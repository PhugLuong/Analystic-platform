"""T50a: deterministic SQL for a chart the user builds by hand (no LLM)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from viqa.kinds import column_kind

CHART_SAMPLE_ROWS = 5000
CHART_GROUP_LIMIT = 5000
MAX_FIELDS = 4
AGGREGATES = ("none", "sum", "mean", "count", "min", "max")
_FUNCTION = {"sum": "SUM", "mean": "AVG", "count": "COUNT", "min": "MIN", "max": "MAX"}
_PREFIX = {"sum": "tong_", "mean": "tb_", "count": "dem_", "min": "nho_nhat_", "max": "lon_nhat_"}


def quote(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def build_chart_sql(
    table: str,
    columns: Sequence[tuple[str, str]],
    fields: Sequence[Mapping[str, str]],
    sample_rows: int = CHART_SAMPLE_ROWS,
    row_count: int = 0,
    group_limit: int = CHART_GROUP_LIMIT,
) -> tuple[str, bool, list[str]]:
    """Return `(sql, sampled, aliases)`; `aliases` are the output column names in order.

    `row_count` is the table size: a raw (no aggregate) chart over more than `sample_rows` rows is sampled.
    """
    types = dict(columns)
    chosen: list[tuple[str, str]] = []
    for field in fields:
        pair = (str(field.get("name", "")), str(field.get("aggregate", "none")))
        if pair not in chosen:
            chosen.append(pair)
    if not 1 <= len(chosen) <= MAX_FIELDS:
        raise ValueError(f"Biểu đồ cần từ 1 đến {MAX_FIELDS} trường")
    for name, aggregate in chosen:
        if name not in types:
            raise ValueError(f"Cột '{name}' không có trong bảng")
        if aggregate not in AGGREGATES:
            raise ValueError(f"Phép gộp '{aggregate}' không hợp lệ")
        if aggregate in ("sum", "mean") and column_kind(types[name]) != "num":
            raise ValueError(f"Chỉ tính tổng hoặc trung bình được với cột số, không phải cột '{name}'")
    source = quote(table)
    if all(aggregate == "none" for _, aggregate in chosen):
        names = [name for name, _ in chosen]
        sql = f"SELECT {', '.join(quote(name) for name in names)} FROM {source}"
        if row_count > sample_rows:
            return f"{sql} USING SAMPLE reservoir({sample_rows} ROWS) REPEATABLE (42)", True, names
        return f"{sql} LIMIT {sample_rows}", False, names
    dimensions = [name for name, aggregate in chosen if aggregate == "none"]
    parts = [quote(name) for name in dimensions]
    aliases = list(dimensions)
    for name, aggregate in chosen:
        if aggregate == "none":
            continue
        alias = _PREFIX[aggregate] + name
        while alias in aliases:
            alias += "_"
        aliases.append(alias)
        parts.append(f"{_FUNCTION[aggregate]}({quote(name)}) AS {quote(alias)}")
    sql = f"SELECT {', '.join(parts)} FROM {source}"
    if dimensions:
        keys = ", ".join(quote(name) for name in dimensions)
        sql += f" GROUP BY {keys} ORDER BY {keys} LIMIT {group_limit + 1}"
    return sql, False, aliases
