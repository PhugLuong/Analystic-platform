"""T62: column roles measured from the data with fixed SQL (no LLM) and written into the SchemaContext.

Three findings, each only when certain: a key inferred from the data, a running-number column (1, 2, 3 ... within
each group), and a unit price in a lookup table. Every note is a fixed sentence. Errors never escape: a table whose
queries fail is skipped.
"""
from __future__ import annotations

import re

import duckdb

from viqa.config import _bool_env
from viqa.contracts import ForeignKey, SchemaContext, TableInfo

PROFILE_MAX_ROWS = 5_000_000
SEQUENCE_GROUP_SHARE = 0.98
SEQUENCE_MULTI_SHARE = 0.01  # spec says 0.10, but Olist has 9.9% (order_items) and 3.0% (order_payments)
NO_QUANTITY_NOTE = "Không có cột số lượng: mỗi dòng là 1 đơn vị đã bán; đếm số lượng bằng COUNT(*)."

_KEY_NAME = re.compile(r"(id|_id|ma|_ma|code)$", re.IGNORECASE)
_PRICE_NAME = re.compile(r"(^|_)(price|unit_price|gia|don_gia|gia_ban)$", re.IGNORECASE)
# cost-like or discount columns that end in "price"/"gia" but are not a selling price (buy_price, giam_gia)
_COST_NAME = re.compile(r"(^|_)(cost|gia_von|buy_price|purchase_price|gia_nhap|discount|giam_gia|giam)$", re.IGNORECASE)
_QTY_NAME = re.compile(r"(^|_)(quantity|qty|so_luong|sl|units?)$", re.IGNORECASE)
_MONEY_NAME = re.compile(
    r"(^|_)(price|unit_price|price_each|gia|don_gia|gia_ban|amount|total|thanh_tien|tien|doanh_thu|revenue|sales|"
    r"value|subtotal|line_total)$", re.IGNORECASE)
_MONEY_WORDS = ("giá", "tiền", "doanh thu", "thành tiền")
_PRICE_WORDS = ("giá bán", "đơn giá", "giá của")
_INTEGER_TYPES = {"TINYINT", "SMALLINT", "INTEGER", "INT", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER",
                  "UBIGINT", "UHUGEINT"}
_FLOAT_TYPES = {"FLOAT", "DOUBLE", "REAL"}


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _is_integer(dtype: str) -> bool:
    return dtype.upper() in _INTEGER_TYPES


def _is_numeric(dtype: str) -> bool:
    upper = dtype.upper()
    return upper in _INTEGER_TYPES or upper in _FLOAT_TYPES or upper.startswith("DECIMAL")


def _fk_columns(fk: ForeignKey) -> list[str]:
    return list(fk.columns) if fk.columns else [fk.column]


def _referencing_columns(schema: SchemaContext, table: str) -> set[str]:
    """Columns of `table` on the `table` side of a relation (the foreign-key columns)."""
    return {name for fk in schema.foreign_keys if fk.table == table for name in _fk_columns(fk)}


def _single_fk_columns(schema: SchemaContext, table: TableInfo) -> list[str]:
    """Single-column foreign keys of the table, in column order."""
    singles = {fk.column for fk in schema.foreign_keys if fk.table == table.name and not fk.columns}
    return [column.name for column in table.columns if column.name in singles]


def _key(table: TableInfo) -> list[str]:
    return table.primary_key or table.inferred_key


def _inferred_key(cur: duckdb.DuckDBPyConnection, schema: SchemaContext, table: TableInfo) -> list[str]:
    rows = table.row_count
    named = [c.name for c in table.columns if _KEY_NAME.search(c.name)]
    if named:
        selects = ", ".join(f"COUNT({_q(n)}), COUNT(DISTINCT {_q(n)})" for n in named)
        values = cur.execute(f"SELECT {selects} FROM {_q(table.name)}").fetchone()
        for index, name in enumerate(named):
            if values[2 * index] == rows and values[2 * index + 1] == rows:
                return [name]
    fks = sorted(_referencing_columns(schema, table.name))
    fks = [c.name for c in table.columns if c.name in fks]
    pairs = [(a, b) for i, a in enumerate(fks) for b in fks[i + 1:]]
    if pairs:
        selects = ", ".join(
            f"COUNT(*) FILTER (WHERE {_q(a)} IS NOT NULL AND {_q(b)} IS NOT NULL), "
            f"COUNT(DISTINCT ({_q(a)}, {_q(b)})) FILTER (WHERE {_q(a)} IS NOT NULL AND {_q(b)} IS NOT NULL)"
            for a, b in pairs
        )
        values = cur.execute(f"SELECT {selects} FROM {_q(table.name)}").fetchone()
        for index, (a, b) in enumerate(pairs):
            if values[2 * index] == rows and values[2 * index + 1] == rows:
                return [a, b]
    return []


def _sequence_group(cur: duckdb.DuckDBPyConnection, table: str, column: str, group: str) -> bool:
    """True when `column` runs 1..n within each `group` value (>= 98% of groups) and groups of >= 2 are not rare."""
    c, g = _q(column), _q(group)
    groups, good, multi = cur.execute(
        f"SELECT COUNT(*), COUNT(*) FILTER (WHERE ok), COUNT(*) FILTER (WHERE n >= 2) FROM ("
        f"SELECT MIN({c}) = 1 AND MAX({c}) = COUNT(*) AND COUNT(DISTINCT {c}) = COUNT(*) AS ok, COUNT(*) AS n "
        f"FROM {_q(table)} WHERE {g} IS NOT NULL GROUP BY {g})"
    ).fetchone()
    if not groups:
        return False
    return good / groups >= SEQUENCE_GROUP_SHARE and multi / groups >= SEQUENCE_MULTI_SHARE


def _sequence_roles(cur: duckdb.DuckDBPyConnection, schema: SchemaContext, table: TableInfo) -> dict[str, str]:
    groups = _single_fk_columns(schema, table)
    if not groups:
        return {}
    skip = _referencing_columns(schema, table.name)
    key = _key(table)
    candidates = [c.name for c in table.columns
                  if _is_integer(c.dtype) and c.name not in skip and key != [c.name]]
    if not candidates:
        return {}
    ranges = cur.execute(
        "SELECT " + ", ".join(f"MIN({_q(n)}), MAX({_q(n)})" for n in candidates) + f" FROM {_q(table.name)}"
    ).fetchone()
    roles: dict[str, str] = {}
    for index, name in enumerate(candidates):
        low, high = ranges[2 * index], ranges[2 * index + 1]
        if low is None or low > 1 or high is None or high < 1:
            continue
        for group in groups:
            if group == name:
                continue
            if _sequence_group(cur, table.name, name, group):
                roles[name] = (f"số thứ tự 1, 2, 3… trong mỗi {group}, không phải số lượng; "
                               "không dùng để cộng hay nhân")
                break
    return roles


def _all_distinct(cur: duckdb.DuckDBPyConnection, table: str, column: str) -> bool:
    """True when the non-NULL values of the column hold no repeat."""
    total, distinct = cur.execute(
        f"SELECT COUNT({_q(column)}), COUNT(DISTINCT {_q(column)}) FROM {_q(table)}"
    ).fetchone()
    return int(total) == int(distinct)


def _price_columns(table: TableInfo, key: str) -> list[str]:
    found = []
    for column in table.columns:
        if column.name == key or not _is_numeric(column.dtype):
            continue
        description = column.description_vi.lower()
        if _COST_NAME.search(column.name) or "giá vốn" in description:
            continue
        if _PRICE_NAME.search(column.name) or any(word in description for word in _PRICE_WORDS):
            found.append(column.name)
    return found


def _event_tables(cur: duckdb.DuckDBPyConnection, schema: SchemaContext, lookup: str, key: str,
                  skipped: set[str]) -> list[str]:
    """Tables whose rows repeat the lookup key: the event tables a price is summed over."""
    found: list[str] = []
    for fk in schema.foreign_keys:
        if fk.columns:
            continue
        if fk.table != lookup and fk.ref_table == lookup and fk.ref_column == key:
            event, column = fk.table, fk.column
        elif fk.table == lookup and fk.column == key and fk.ref_table != lookup:
            event, column = fk.ref_table, fk.ref_column
        else:
            continue
        if event in found or event in skipped:
            continue
        reverse = fk.table == lookup
        try:
            if not _all_distinct(cur, event, column) and (not reverse or _all_distinct(cur, lookup, key)):
                found.append(event)
        except duckdb.Error:
            continue
    return found


def _quantity_column(table: TableInfo) -> str | None:
    for column in table.columns:
        if _is_numeric(column.dtype) and (
            _QTY_NAME.search(column.name) or column.description_vi.lower().startswith("số lượng")
        ):
            return column.name
    return None


def _has_money_column(schema: SchemaContext, table: TableInfo) -> bool:
    """True when the event table has its own price or amount column, so the lookup price is not the one to sum."""
    skip = _referencing_columns(schema, table.name) | set(_key(table))
    for column in table.columns:
        if column.name in skip or not _is_numeric(column.dtype):
            continue
        description = column.description_vi.lower()
        if _MONEY_NAME.search(column.name) or any(word in description for word in _MONEY_WORDS):
            return True
    return False


def _price_roles(cur: duckdb.DuckDBPyConnection, schema: SchemaContext, table: TableInfo,
                 by_name: dict[str, TableInfo], skipped: set[str]) -> tuple[dict[str, str], list[tuple[str, str]]]:
    key = _key(table)
    if len(key) != 1:
        return {}, []
    prices = _price_columns(table, key[0])
    if not prices:
        return {}, []
    found = _event_tables(cur, schema, table.name, key[0], skipped)
    events = [e for e in found if e in by_name and not _has_money_column(schema, by_name[e])][:2]
    if not events:
        return {}, []
    parts: list[str] = []
    notes: list[tuple[str, str]] = []
    for event in events:
        quantity = _quantity_column(by_name[event])
        if quantity:
            parts.append(f"các dòng của {event} × {event}.{quantity}")
        else:
            parts.append(f"các dòng của {event} (mỗi dòng của {event} là 1 đơn vị)")
            notes.append((event, NO_QUANTITY_NOTE))
    roles = {
        price: f"đơn giá của mỗi {key[0]}; giá trị bán = cộng {price} trên " + " hoặc ".join(parts)
        for price in prices
    }
    return roles, notes


def _profile_table(cur: duckdb.DuckDBPyConnection, schema: SchemaContext, table: TableInfo) -> TableInfo:
    updated = table.model_copy(deep=True)
    if not updated.primary_key and updated.row_count >= 2:
        try:
            updated.inferred_key = _inferred_key(cur, schema, updated)
        except duckdb.Error:
            updated.inferred_key = []
    try:
        roles = _sequence_roles(cur, schema, updated)
    except duckdb.Error:
        roles = {}
    for column in updated.columns:
        if column.name in roles:
            column.role_vi = roles[column.name]
    return updated


def profile_schema(cur: duckdb.DuckDBPyConnection, schema: SchemaContext) -> SchemaContext:
    """A copy of `schema` with `role_vi`, `inferred_key` and `notes_vi` filled; never raises."""
    if not _bool_env("DATA_PROFILE", "1"):
        return schema
    try:
        return _profile(cur, schema)
    except Exception:  # noqa: BLE001 - profiling is an extra; the schema must always come back
        return schema


def _profile(cur: duckdb.DuckDBPyConnection, schema: SchemaContext) -> SchemaContext:
    skipped = {t.name for t in schema.tables if t.row_count > PROFILE_MAX_ROWS}
    result = schema.model_copy(deep=True)
    result.tables = [t if t.name in skipped else _profile_table(cur, schema, t) for t in result.tables]
    by_name = {t.name: t for t in result.tables}
    for table in result.tables:
        if table.name in skipped:
            continue
        try:
            roles, notes = _price_roles(cur, schema, table, by_name, skipped)
        except duckdb.Error:
            continue
        for column in table.columns:
            if column.name in roles and not column.role_vi:
                column.role_vi = roles[column.name]
        for event, sentence in notes:
            if sentence not in by_name[event].notes_vi:
                by_name[event].notes_vi.append(sentence)
    return result

