from __future__ import annotations

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError


def extract_schema_refs(sql: str) -> tuple[set[str], set[str]] | None:
    try:
        tree = parse_one(sql, read="duckdb")
    except (SqlglotError, ValueError):
        return None
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    output_aliases = {alias.alias.lower() for alias in tree.find_all(exp.Alias) if alias.alias}
    tables = {table.name.lower() for table in tree.find_all(exp.Table) if table.name.lower() not in cte_names}
    columns = {
        column.name.lower()
        for column in tree.find_all(exp.Column)
        if column.name != "*" and column.name.lower() not in output_aliases and column.name.lower() not in cte_names
    }
    columns.update(
        identifier.name.lower()
        for join in tree.find_all(exp.Join)
        for identifier in (join.args.get("using") or [])
        if isinstance(identifier, exp.Identifier)
    )
    return tables, columns


def schema_link_error(gold_sql: str | None, pred_sql: str | None) -> bool | None:
    if gold_sql is None:
        return None
    if pred_sql is None:
        return True
    gold, pred = extract_schema_refs(gold_sql), extract_schema_refs(pred_sql)
    if gold is None or pred is None:
        return True
    gold_tables, gold_columns = gold
    pred_tables, pred_columns = pred
    return pred_tables != gold_tables or not gold_columns.issubset(pred_columns)
