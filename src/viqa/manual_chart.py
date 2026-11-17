"""T50a: deterministic SQL for a chart the user builds by hand (no LLM)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from viqa.kinds import column_kind

CHART_SAMPLE_ROWS = 5000
CHART_GROUP_LIMIT = 5000
MAX_FIELDS = 4
COUNT_ALL = "*"
COUNT_ALL_ALIAS = "so_dong"
TIME_UNITS = ("none", "day", "month", "quarter", "year")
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
    chosen: list[tuple[str, str, str]] = []
    for field in fields:
        name = str(field.get("name", ""))
        aggregate = str(field.get("aggregate", "none"))
        unit = str(field.get("time_unit", "none"))
        if unit not in TIME_UNITS:
            raise ValueError(f"Đơn vị thời gian '{unit}' không hợp lệ")
        if aggregate != "none":
            unit = "none"  # a time unit only applies to dimension fields
        triple = (name, aggregate, unit)
        if triple not in chosen:
            chosen.append(triple)
    if not 1 <= len(chosen) <= MAX_FIELDS:
        raise ValueError(f"Biểu đồ cần từ 1 đến {MAX_FIELDS} trường")
    for name, aggregate, unit in chosen:
        if aggregate not in AGGREGATES:
            raise ValueError(f"Phép gộp '{aggregate}' không hợp lệ")
        if name == COUNT_ALL:
            if aggregate != "count":
                raise ValueError("Trường '*' (số dòng) chỉ đi với phép đếm")
            continue
        if name not in types:
            raise ValueError(f"Cột '{name}' không có trong bảng")
        if aggregate in ("sum", "mean") and column_kind(types[name]) != "num":
            raise ValueError(f"Chỉ tính tổng hoặc trung bình được với cột số, không phải cột '{name}'")
        if unit != "none" and column_kind(types[name]) != "time":
            raise ValueError(f"Chỉ chia theo ngày, tháng, quý, năm được với cột thời gian, không phải cột '{name}'")
    source = quote(table)

    def dimension(name: str, unit: str) -> str:
        if unit == "none":
            return quote(name)
        return f"CAST(date_trunc('{unit}', {quote(name)}) AS DATE)"

    if all(aggregate == "none" for _, aggregate, _ in chosen):
        names = [name for name, _, _ in chosen]
        select = ", ".join(
            dimension(name, unit) + (f" AS {quote(name)}" if unit != "none" else "") for name, _, unit in chosen)
        sql = f"SELECT {select} FROM {source}"
        if row_count > sample_rows:
            return f"{sql} USING SAMPLE reservoir({sample_rows} ROWS) REPEATABLE (42)", True, names
        return f"{sql} LIMIT {sample_rows}", False, names
    dimensions = [(name, unit) for name, aggregate, unit in chosen if aggregate == "none"]
    parts = [dimension(name, unit) + (f" AS {quote(name)}" if unit != "none" else "") for name, unit in dimensions]
    aliases = [name for name, _ in dimensions]
    for name, aggregate, _ in chosen:
        if aggregate == "none":
            continue
        alias = COUNT_ALL_ALIAS if name == COUNT_ALL else _PREFIX[aggregate] + name
        while alias in aliases:
            alias += "_"
        aliases.append(alias)
        argument = "*" if name == COUNT_ALL else quote(name)
        parts.append(f"{_FUNCTION[aggregate]}({argument}) AS {quote(alias)}")
    sql = f"SELECT {', '.join(parts)} FROM {source}"
    if dimensions:
        keys = ", ".join(dimension(name, unit) for name, unit in dimensions)
        sql += f" GROUP BY {keys} ORDER BY {keys} LIMIT {group_limit + 1}"
    return sql, False, aliases
