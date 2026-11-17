"""T50a: deterministic SQL for a chart the user builds by hand (no LLM)."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from viqa.kinds import column_kind

CHART_SAMPLE_ROWS = 5000
CHART_GROUP_LIMIT = 5000
MAX_FIELDS = 4
MAX_TABLES = 4
COUNT_ALL = "*"
COUNT_ALL_ALIAS = "so_dong"
TIME_UNITS = ("none", "day", "month", "quarter", "year")
AGGREGATES = ("none", "sum", "mean", "count", "min", "max")
_FUNCTION = {"sum": "SUM", "mean": "AVG", "count": "COUNT", "min": "MIN", "max": "MAX"}
_PREFIX = {"sum": "tong_", "mean": "tb_", "count": "dem_", "min": "nho_nhat_", "max": "lon_nhat_"}


def quote(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _check_field(name: str, aggregate: str, unit: str, types: Mapping[str, str], where: str) -> None:
    """Validate one field against the column types of its table; `where` is " '<table>'" or empty."""
    if aggregate not in AGGREGATES:
        raise ValueError(f"Phép gộp '{aggregate}' không hợp lệ")
    if name == COUNT_ALL:
        if aggregate != "count":
            raise ValueError("Trường '*' (số dòng) chỉ đi với phép đếm")
        return
    if name not in types:
        raise ValueError(f"Cột '{name}' không có trong bảng{where}")
    if aggregate in ("sum", "mean") and column_kind(types[name]) != "num":
        raise ValueError(f"Chỉ tính tổng hoặc trung bình được với cột số, không phải cột '{name}'")
    if unit != "none" and column_kind(types[name]) != "time":
        raise ValueError(f"Chỉ chia theo ngày, tháng, quý, năm được với cột thời gian, không phải cột '{name}'")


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
        _check_field(name, aggregate, unit, types, "")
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


# T51a: fields from several tables, joined along the workspace relations ---------------------------
class UnknownTable(LookupError):
    """A table that is not in the workspace; the API answers 404."""


@dataclass(frozen=True)
class ChartQuery:
    sql: str
    sampled: bool
    aliases: list[str]
    fields: list[dict[str, str | None]]  # {table, name, aggregate, time_unit, alias} in output column order
    fanout: bool
    tables: list[str]  # every table the fields use, root first


@dataclass(frozen=True)
class _Step:
    parent: str
    child: str
    relation: Mapping[str, Any]
    forward: bool  # the parent holds the foreign key (many -> one)

    @property
    def fans_out(self) -> bool:
        """The step lands on the "many" side: one parent row can match several child rows."""
        cardinality = str(self.relation.get("cardinality", ""))
        return not (cardinality.endswith("one") if self.forward else cardinality.startswith("one"))

    @property
    def columns(self) -> tuple[str, str]:
        """(column on the parent, column on the child)."""
        rel = self.relation
        return (rel["column"], rel["ref_column"]) if self.forward else (rel["ref_column"], rel["column"])


def join_steps(root: str, targets: Sequence[str], relations: Sequence[Mapping[str, Any]]) -> list[_Step]:
    """Steps (parent first, each child once) of the shortest relation paths from `root` to every target.

    Ties go to the path with fewer "one -> many" (reverse) steps, then to the earlier table names.
    """
    graph: dict[str, list[_Step]] = {}
    for rel in relations:
        if rel.get("columns") or rel["table"] == rel["ref_table"]:
            continue  # multi-column relations are not joined; a table is never joined to itself
        graph.setdefault(rel["table"], []).append(_Step(rel["table"], rel["ref_table"], rel, True))
        graph.setdefault(rel["ref_table"], []).append(_Step(rel["ref_table"], rel["table"], rel, False))
    # table -> (tie-break key, steps from the root)
    best: dict[str, tuple[tuple[Any, ...], list[_Step]]] = {root: ((0, (root,), ()), [])}
    frontier = [root]
    while frontier:
        found: dict[str, tuple[tuple[Any, ...], list[_Step]]] = {}
        for node in frontier:
            (reverse, names, _), path = best[node]
            for step in graph.get(node, []):
                if step.child in best:
                    continue
                key = (reverse + (0 if step.forward else 1), (*names, step.child), step.columns)
                if step.child not in found or key < found[step.child][0]:
                    found[step.child] = (key, [*path, step])
        best.update(found)
        frontier = sorted(found)
    steps: list[_Step] = []
    joined = {root}
    for target in targets:
        if target not in best:
            raise ValueError(
                f"Bảng '{target}' không có quan hệ tới bảng '{root}'. Hãy tạo quan hệ ở màn Mô hình.")
        for step in best[target][1]:
            if step.child not in joined:
                joined.add(step.child)
                steps.append(step)
    return steps


def build_chart(
    request_table: str | None,
    fields: Sequence[Mapping[str, Any]],
    tables: Mapping[str, tuple[Sequence[tuple[str, str]], int]],
    relations: Callable[[], Sequence[Mapping[str, Any]]],
    sample_rows: int = CHART_SAMPLE_ROWS,
    group_limit: int = CHART_GROUP_LIMIT,
) -> ChartQuery:
    """A chart over one or several tables. `tables` maps name -> (columns, row count); `relations` is only
    called when more than one table is used. Raises UnknownTable and ValueError (Vietnamese)."""
    if request_table is not None and request_table not in tables:
        raise UnknownTable(request_table)
    chosen: list[tuple[str | None, str, str, str]] = []
    for field in fields:
        name = str(field.get("name", ""))
        aggregate = str(field.get("aggregate", "none"))
        unit = str(field.get("time_unit", "none"))
        if unit not in TIME_UNITS:
            raise ValueError(f"Đơn vị thời gian '{unit}' không hợp lệ")
        if aggregate != "none":
            unit = "none"
        table = None if name == COUNT_ALL else (field.get("table") or request_table)
        if name != COUNT_ALL and table is None:
            raise ValueError(f"Trường '{name}' chưa chỉ rõ bảng")
        if table is not None and table not in tables:
            raise UnknownTable(table)
        item = (table, name, aggregate, unit)
        if item not in chosen:
            chosen.append(item)
    if not 1 <= len(chosen) <= MAX_FIELDS:
        raise ValueError(f"Biểu đồ cần từ 1 đến {MAX_FIELDS} trường")
    root = (next((t for t, n, a, _ in chosen if a != "none" and n != COUNT_ALL), None) or request_table
            or next((t for t, _, _, _ in chosen if t is not None), None))
    if root is None:
        raise ValueError("Hãy chọn bảng cho biểu đồ")
    used = [root]
    for table, *_ in chosen:
        if table is not None and table not in used:
            used.append(table)
    if len(used) > MAX_TABLES:
        raise ValueError(f"Biểu đồ chỉ dùng tối đa {MAX_TABLES} bảng khác nhau")
    ordered = [item for item in chosen if item[2] == "none"] + [item for item in chosen if item[2] != "none"]
    columns, root_rows = tables[root]
    if len(used) == 1:
        sql, sampled, aliases = build_chart_sql(
            root, columns, [{"name": n, "aggregate": a, "time_unit": u} for _, n, a, u in chosen],
            sample_rows, root_rows, group_limit)
        return ChartQuery(sql, sampled, aliases, _described(root, ordered, aliases), False, used)
    for table, name, aggregate, unit in chosen:
        types = dict(tables[table][0]) if table is not None else {}
        _check_field(name, aggregate, unit, types, f" '{table}'")
    steps = join_steps(root, used[1:], relations())
    alias_of = {root: "t0"} | {step.child: f"t{index}" for index, step in enumerate(steps, 1)}
    raw = all(aggregate == "none" for _, _, aggregate, _ in chosen)
    sampled = raw and root_rows > sample_rows
    source = (f"(SELECT * FROM {quote(root)} USING SAMPLE reservoir({sample_rows} ROWS) REPEATABLE (42)) AS t0"
              if sampled else f"{quote(root)} AS t0")
    for step in steps:
        parent_column, child_column = step.columns
        source += (f" LEFT JOIN {quote(step.child)} AS {alias_of[step.child]} ON "
                   f"{alias_of[step.parent]}.{quote(parent_column)} = {alias_of[step.child]}.{quote(child_column)}")
    aliases: list[str] = []
    parts: list[str] = []
    keys: list[str] = []
    for table, name, aggregate, unit in ordered:
        if aggregate == "none":
            assert table is not None
            column = f"{alias_of[table]}.{quote(name)}"
            expression = column if unit == "none" else f"CAST(date_trunc('{unit}', {column}) AS DATE)"
            alias = name if name not in aliases else f"{table}_{name}"
            while alias in aliases:
                alias += "_"
            parts.append(expression if alias == name and unit == "none" else f"{expression} AS {quote(alias)}")
            keys.append(expression)
        else:
            alias = COUNT_ALL_ALIAS if name == COUNT_ALL else _PREFIX[aggregate] + name
            while alias in aliases:
                alias += "_"
            argument = "*" if table is None else f"{alias_of[table]}.{quote(name)}"
            parts.append(f"{_FUNCTION[aggregate]}({argument}) AS {quote(alias)}")
        aliases.append(alias)
    sql = f"SELECT {', '.join(parts)} FROM {source}"
    if raw:
        if not sampled:
            sql += f" LIMIT {sample_rows}"
    elif keys:
        sql += f" GROUP BY {', '.join(keys)} ORDER BY {', '.join(keys)} LIMIT {group_limit + 1}"
    fanout = any(step.fans_out for step in steps)
    return ChartQuery(sql, sampled, aliases, _described(root, ordered, aliases), fanout, used)


def _described(
    root: str, ordered: Sequence[tuple[str | None, str, str, str]], aliases: Sequence[str]
) -> list[dict[str, str | None]]:
    return [{"table": table or root, "name": name, "aggregate": aggregate, "time_unit": unit, "alias": alias}
            for (table, name, aggregate, unit), alias in zip(ordered, aliases, strict=True)]
