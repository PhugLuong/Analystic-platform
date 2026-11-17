"""T45a: table relations as the Model View shows them (cardinality, detect, validation).

A relation is a manifest foreign key plus a computed cardinality. `cardinality` is never stored; it is
recomputed from the data on every read. `origin` is `auto` (inferred) or `user` (typed in the Model View).
"""

from __future__ import annotations

from typing import Any

import duckdb

from viqa.workspaces.importer import _column_types, _quote, _type_family, infer_foreign_keys

MAX_RELATIONS = 200
CARDINALITIES = ("one_to_one", "many_to_one", "one_to_many", "many_to_many")


class RelationError(ValueError):
    """A relation list that cannot be saved; the message is Vietnamese and safe to show."""


def _pairs(rel: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Column lists of both sides; a single-column relation has one entry each."""
    return list(rel.get("columns") or [rel["column"]]), list(rel.get("ref_columns") or [rel["ref_column"]])


def normalize(fk: dict[str, Any]) -> dict[str, Any]:
    """A manifest foreign key as a relation without cardinality; a missing origin means `auto`."""
    value: dict[str, Any] = {
        "table": fk["table"], "column": fk["column"], "ref_table": fk["ref_table"], "ref_column": fk["ref_column"],
        "origin": fk.get("origin") or "auto",
    }
    if fk.get("columns"):
        value["columns"] = list(fk["columns"])
        value["ref_columns"] = list(fk["ref_columns"])
    return value


def _is_unique(con: duckdb.DuckDBPyConnection, table: str, columns: list[str]) -> bool:
    """True when the non-NULL rows of `columns` hold no repeated value (a key on this side)."""
    if len(columns) == 1:
        column = _quote(columns[0])
        total, distinct_count = con.execute(
            f"SELECT COUNT({column}), COUNT(DISTINCT {column}) FROM {_quote(table)}"
        ).fetchone()
    else:
        tuple_sql = "(" + ", ".join(_quote(name) for name in columns) + ")"
        present = " AND ".join(f"{_quote(name)} IS NOT NULL" for name in columns)
        total, distinct_count = con.execute(
            f"SELECT COUNT(*) FILTER (WHERE {present}), COUNT(DISTINCT {tuple_sql}) FILTER (WHERE {present}) "
            f"FROM {_quote(table)}"
        ).fetchone()
    return int(total) == int(distinct_count)


def cardinality(con: duckdb.DuckDBPyConnection, rel: dict[str, Any]) -> str:
    """`from` side is "one" when its non-NULL values are all distinct; same for the `to` side."""
    own, other = _pairs(rel)
    from_one = _is_unique(con, rel["table"], own)
    to_one = _is_unique(con, rel["ref_table"], other)
    if from_one:
        return "one_to_one" if to_one else "one_to_many"
    return "many_to_one" if to_one else "many_to_many"


def with_cardinality(con: duckdb.DuckDBPyConnection, rels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**rel, "cardinality": cardinality(con, rel)} for rel in rels]


def list_relations(con: duckdb.DuckDBPyConnection, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    return with_cardinality(con, [normalize(fk) for fk in manifest.get("foreign_keys", [])])


def detect(con: duckdb.DuckDBPyConnection, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Relations inferred from the current data that the manifest does not hold yet. Writes nothing."""
    known = {_identity(rel) for rel in map(normalize, manifest.get("foreign_keys", []))}
    found = [normalize({**fk, "origin": "auto"}) for fk in infer_foreign_keys(con, manifest["tables"])]
    return with_cardinality(con, [rel for rel in found if _identity(rel) not in known])


def _identity(rel: dict[str, Any]) -> tuple[Any, ...]:
    own, other = _pairs(rel)
    return rel["table"], tuple(own), rel["ref_table"], tuple(other)


def validate(
    con: duckdb.DuckDBPyConnection, manifest: dict[str, Any], relations: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Check a replacement list and return the manifest foreign keys; raises RelationError (Vietnamese)."""
    if len(relations) > MAX_RELATIONS:
        raise RelationError(f"Tối đa {MAX_RELATIONS} quan hệ")
    tables = manifest["tables"]
    types: dict[str, dict[str, str]] = {}
    seen: set[tuple[Any, ...]] = set()
    result: list[dict[str, Any]] = []
    for index, rel in enumerate(relations, 1):
        label = f"Quan hệ {index}"
        for key in ("table", "column", "ref_table", "ref_column"):
            if not isinstance(rel.get(key), str) or not rel[key]:
                raise RelationError(f"{label}: thiếu {key}")
        origin = rel.get("origin") or "auto"
        if origin not in ("auto", "user"):
            raise RelationError(f"{label}: origin phải là auto hoặc user")
        own, other = _pairs(rel)
        if len(own) != len(other):
            raise RelationError(f"{label}: số cột hai phía không khớp")
        for table, columns in ((rel["table"], own), (rel["ref_table"], other)):
            if table not in tables:
                raise RelationError(f"{label}: bảng {table} không tồn tại")
            for column in columns:
                if column not in tables[table]["columns"]:
                    raise RelationError(f"{label}: cột {table}.{column} không tồn tại")
        if rel["table"] == rel["ref_table"] and own == other:
            raise RelationError(f"{label}: không thể nối một cột với chính nó ({rel['table']}.{own[0]})")
        identity = _identity(rel)
        if identity in seen:
            raise RelationError(f"{label}: trùng với một quan hệ khác ({rel['table']} -> {rel['ref_table']})")
        seen.add(identity)
        for table in (rel["table"], rel["ref_table"]):
            if table not in types:
                types[table] = _column_types(con, table)
        for left, right in zip(own, other, strict=True):
            if _type_family(types[rel["table"]][left]) != _type_family(types[rel["ref_table"]][right]):
                raise RelationError(
                    f"{label}: {rel['table']}.{left} và {rel['ref_table']}.{right} khác kiểu dữ liệu"
                )
        fk: dict[str, Any] = {
            "table": rel["table"], "column": own[0], "ref_table": rel["ref_table"], "ref_column": other[0],
            "origin": origin,
        }
        if len(own) > 1:
            fk["columns"], fk["ref_columns"] = own, other
        result.append(fk)
    return result
