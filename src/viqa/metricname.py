"""Reader-facing names of a result column that is a computed alias (T56i).

A planner or an SQL alias often gives the metric an identifier (`total_cases`, `fp`, `arithmetic_mean`). The reader must
never see it: the alias is traced back through the SQL (`SUM(total_cases) AS total_cases`) to the source column, whose
catalog meaning is worded by the aggregate ("tổng …", "trung bình …", "số …"). Nothing here calls a model.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PREFIXED = {exp.Avg: ("trung bình", ("trung bình", "tb")), exp.Sum: ("tổng", ("tổng",)),
             exp.Count: ("số", ("số",))}


def is_identifier(text: str, known: Iterable[str] = ()) -> bool:
    """True for a name that is an identifier rather than words: it has an underscore, or it is a bare ASCII word that
    equals one of the `known` column names ("fp", "Average_sales")."""
    word = text.strip()
    if not _IDENTIFIER.match(word):
        return False
    return "_" in word or word.lower() in {name.lower() for name in known}


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text[1:2].islower() else text


def _meaning_of(column: str, meanings: dict[str, str]) -> str:
    if column in meanings:
        return meanings[column].strip()
    folded = {name.lower(): value for name, value in meanings.items()}
    return folded.get(column.lower(), "").strip()


def alias_words(sql: str, alias: str, meanings: dict[str, str]) -> str:
    """The words for the result column `alias` of `sql`, from the catalog meaning of its source column and the
    aggregate that makes it; empty when nothing maps."""
    if not sql or not alias:
        return ""
    try:
        tree = parse_one(sql, read="duckdb")
    except (SqlglotError, ValueError):
        return ""
    for select in [tree, *tree.find_all(exp.Select)]:
        for item in getattr(select, "expressions", None) or []:
            if item.alias_or_name.lower() != alias.lower():
                continue
            inner = item.this if isinstance(item, exp.Alias) else item
            columns = [column.name for column in inner.find_all(exp.Column)]
            meaning = next((found for column in columns if (found := _meaning_of(column, meanings))), "")
            aggregate = next((kind for kind in _PREFIXED if inner.find(kind)), None)
            if aggregate is None:
                return meaning
            if not meaning:
                return "số dòng" if aggregate is exp.Count and not columns else ""
            word, skip = _PREFIXED[aggregate]
            base = _lower_first(meaning)
            return base if base.startswith(skip) else f"{word} {base}"
    return ""
