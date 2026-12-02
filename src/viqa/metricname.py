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

from viqa.knowledge.fields import GENERAL_MARK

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


_CLAUSE_BREAK = re.compile(r"[,;:(]|\.(?=\s|$)|\s[–—-]\s")
_CONNECTORS = {"gồm", "là", "có", "từ", "theo", "bằng", "khoảng"}
_NAME_CHARS = 50


def display_name(description: str) -> str:
    """T70: the short name part of a catalog description, for use as a display name: without the "(tri thức chung)"
    mark, cut at the first clause break (`,` `;` `:` `(` a closing full stop, ` - `), and before the first number (with
    the linking word in front of it: "gồm 2 chữ cái", "từ 1 đến 5"). "" when nothing of a name is left."""
    text = description.strip()
    if text.endswith(GENERAL_MARK):
        text = text[: -len(GENERAL_MARK)].strip()
    if match := _CLAUSE_BREAK.search(text):
        text = text[: match.start()]
    words = text.split()
    for index, word in enumerate(words):
        if any(char.isdigit() for char in word):  # a number (or a word with one): the name ends before it
            words = words[:index]
            while words and words[-1].lower() in _CONNECTORS:
                words.pop()
            break
    text = " ".join(words).rstrip(" ,;:-–—(./…")
    if len(text) > _NAME_CHARS:
        text = text[:_NAME_CHARS].rsplit(" ", 1)[0].rstrip(" ,;:-–—(./…")
    return text if sum(char.isalpha() for char in text) >= 2 else ""


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text[1:2].islower() else text


def _meaning_of(column: str, meanings: dict[str, str]) -> str:
    """The display name of a column: the short name part of its catalog meaning (T70)."""
    if column in meanings:
        return display_name(meanings[column])
    folded = {name.lower(): value for name, value in meanings.items()}
    return display_name(folded.get(column.lower(), ""))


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
