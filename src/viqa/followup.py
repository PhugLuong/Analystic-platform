from __future__ import annotations

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from viqa import prompts
from viqa.contracts import FollowUp


class FollowUpCompositionError(ValueError):
    """A model-authored child query can be repaired and composed again."""


def _without_trailing_semicolon(sql: str) -> str:
    return sql.rstrip().removesuffix(";").rstrip()


def compose_followup(parent_sql: str, alias: str, child_sql: str) -> str:
    parent = _without_trailing_semicolon(parent_sql)
    child = _without_trailing_semicolon(child_sql)
    try:
        child_tree = parse_one(child, read="duckdb")
    except (SqlglotError, ValueError):
        return child
    normalized_alias = alias.casefold()

    for cte in child_tree.find_all(exp.CTE):
        if cte.alias_or_name.casefold() == normalized_alias:
            raise FollowUpCompositionError(f"Không định nghĩa lại bảng tạm {alias}")

    references_parent = any(
        table.name.casefold() == normalized_alias for table in child_tree.find_all(exp.Table)
    )
    if not references_parent:
        return child

    parent_cte = exp.CTE(
        this=parse_one(parent, read="duckdb"),
        alias=exp.TableAlias(this=exp.to_identifier(alias)),
    )
    with_clause = child_tree.args.get("with_")
    if with_clause is None:
        child_tree.set("with_", exp.With(expressions=[parent_cte]))
    else:
        with_clause.set("expressions", [parent_cte, *with_clause.expressions])
    return child_tree.sql(dialect="duckdb")


def follow_up_context(follow_up: FollowUp) -> str:
    columns = "\n".join(f"- {column.name}: {column.dtype}" for column in follow_up.columns)
    return prompts.render(
        "followup",
        result_id=follow_up.result_id,
        question=follow_up.question,
        columns=columns,
    )


def prepend_follow_up(content: str, follow_up: FollowUp | None) -> str:
    if follow_up is None:
        return content
    return f"{follow_up_context(follow_up)}\n\n{content}"
