from __future__ import annotations

from typing import Literal

from sqlglot import exp, parse_one

Difficulty = Literal["easy", "medium", "hard", "none"]


def classify_difficulty(gold_sql: str | None) -> Difficulty:
    if gold_sql is None:
        return "none"
    tree = parse_one(gold_sql, read="duckdb")
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    tables = [table for table in tree.find_all(exp.Table) if table.name.lower() not in cte_names]
    hard_types = (exp.CTE, exp.Subquery, exp.Window, exp.Union, exp.Except, exp.Intersect)
    if any(tree.find(kind) is not None for kind in hard_types) or len(tables) >= 3:
        return "hard"
    if len(tables) == 2 or tree.args.get("group") is not None or tree.args.get("having") is not None:
        return "medium"
    return "easy"
