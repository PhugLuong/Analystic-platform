"""T38b: check string literals in equality / IN filters against the data. A value that is absent from its column
(a guessed spelling, wrong case or accents, a value that lives in another column) silently yields an empty result,
so the finding carries hints for the repair loop. `check_values` never raises."""
from __future__ import annotations

import time

import sqlglot
from sqlglot import expressions as exp

from viqa.contracts import SchemaContext
from viqa.sqllint import LintFinding, _resolve, _selects

_USER_MESSAGE = "Đã sửa điều kiện lọc theo giá trị có trong dữ liệu."
_BUDGET_S = 2.0
_MAX_DISTINCT = 2000
_NEAR_THRESHOLD = 0.7
_NEAR_LIMIT = 5
_CASE_LIMIT = 3
_MAX_OTHER_COLUMNS = 60
_MAX_OTHER_FOUND = 2


class _OutOfTime(Exception):
    pass


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _fold(expr: str) -> str:
    """Case- and accent-insensitive form; strip_accents leaves the Vietnamese 'đ' alone, so fold it by hand."""
    return f"strip_accents(replace(lower({expr}), 'đ', 'd'))"


def _is_str(node: exp.Expression) -> bool:
    return isinstance(node, exp.Literal) and node.is_string


def _candidates(tree: exp.Expression, schema: SchemaContext) -> list[tuple[str, str, str]]:
    """(table, column, value) for each checkable string comparison, in query order, without duplicates."""
    known = {table.name.lower() for table in schema.tables}
    schema_cols = {table.name.lower(): {c.name.lower() for c in table.columns} for table in schema.tables}
    varchar = {
        (table.name.lower(), c.name.lower()) for table in schema.tables for c in table.columns
        if c.dtype.upper().startswith("VARCHAR")
    }
    found: list[tuple[str, str, str]] = []

    def add(column: exp.Expression, value: exp.Expression, select: exp.Select) -> None:
        if not isinstance(column, exp.Column) or not _is_str(value):
            return
        ref = _resolve(column, select, schema_cols, known)
        if ref is None or ref not in varchar:
            return
        item = (ref[0], ref[1], value.name)
        if item not in found:
            found.append(item)

    for select in _selects(tree):
        for node in select.find_all(exp.EQ, exp.In):
            if node.find_ancestor(exp.Select) is not select:
                continue
            if isinstance(node, exp.EQ):
                add(node.left, node.right, select)
                add(node.right, node.left, select)
            elif not node.args.get("query"):
                for value in node.expressions:
                    add(node.this, value, select)
    return found


def check_values(sql: str, schema: SchemaContext, con) -> LintFinding | None:
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except Exception:  # noqa: BLE001 - unparseable SQL is the safety check's business
        return None
    if tree is None:
        return None
    deadline = time.monotonic() + _BUDGET_S

    def run(query: str, params: list) -> list[tuple]:
        if time.monotonic() > deadline:
            raise _OutOfTime
        return con.execute(query, params).fetchall()

    try:
        names = {table.name.lower(): table.name for table in schema.tables}
        cols = {(table.name.lower(), c.name.lower()): c.name for table in schema.tables for c in table.columns}
        for table_l, column_l, value in _candidates(tree, schema):
            table, column = names[table_l], cols[(table_l, column_l)]
            if run(f"SELECT 1 FROM {_q(table)} WHERE {_q(column)} = ? LIMIT 1", [value]):
                continue
            message = _message(run, schema, table, column, value)
            return LintFinding(message, _USER_MESSAGE)
    except Exception:  # noqa: BLE001 - a value-check bug or DuckDB error must never block an answer
        return None
    return None


def _message(run, schema: SchemaContext, table: str, column: str, value: str) -> str:
    qt, qc = _q(table), _q(column)
    parts = [f"Giá trị '{value}' không có trong cột {table}.{column}."]
    same = [row[0] for row in run(
        f"SELECT DISTINCT {qc} FROM {qt} WHERE {_fold(qc)} = {_fold('?')} LIMIT {_CASE_LIMIT}", [value])]
    if same:
        parts.append("Giá trị cùng cột khác hoa thường hoặc dấu: " + ", ".join(f"'{v}'" for v in same) + ".")
    distinct = run(f"SELECT COUNT(DISTINCT {qc}) FROM {qt}", [])[0][0]
    if distinct <= _MAX_DISTINCT:
        near = [row[0] for row in run(
            f"SELECT v FROM (SELECT DISTINCT {qc} AS v FROM {qt} WHERE {qc} IS NOT NULL) "
            f"WHERE jaro_winkler_similarity(lower(v), lower(?)) >= {_NEAR_THRESHOLD} "
            f"ORDER BY jaro_winkler_similarity(lower(v), lower(?)) DESC, v LIMIT {_NEAR_LIMIT}", [value, value])]
        near = [v for v in near if v not in same]
        if near:
            parts.append("Giá trị gần nhất trong cột: " + ", ".join(f"'{v}'" for v in near) + ".")
    others: list[str] = []
    scanned = 0
    for other in schema.tables:
        for col in other.columns:
            if not col.dtype.upper().startswith("VARCHAR") or (other.name == table and col.name == column):
                continue
            if scanned >= _MAX_OTHER_COLUMNS or len(others) >= _MAX_OTHER_FOUND:
                break
            scanned += 1
            if run(f"SELECT 1 FROM {_q(other.name)} WHERE lower({_q(col.name)}) = lower(?) LIMIT 1", [value]):
                others.append(f"{other.name}.{col.name}")
    if others:
        parts.append(f"Giá trị '{value}' (không phân biệt hoa thường) có trong cột: {', '.join(others)}.")
    parts.append("Hãy dùng đúng giá trị có trong dữ liệu.")
    return " ".join(parts)
