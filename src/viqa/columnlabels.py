"""T67: the Vietnamese display name and the money unit of each result column (pure; no database, no LLM)."""

from __future__ import annotations

import unicodedata

from viqa.contracts import AnalysisPlan
from viqa.insight import _MONEY, _PERCENT_NAME, _RATE_STRONG, clean_metric_name


def _fold(text: str) -> str:
    """Lower case, without accents, `_` as a blank, single blanks."""
    decomposed = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    plain = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(plain.lower().replace("_", " ").split())


def _plan_names(plan: AnalysisPlan | None) -> list[str]:
    if plan is None:
        return []
    names = [clean_metric_name(item) for item in [*plan.metrics, *plan.dimensions]]
    return [name for name in names if name]


def _label(column: str, names: list[str]) -> str:
    folded = _fold(column)
    for name in names:
        if _fold(name) == folded:
            return name[:1].upper() + name[1:]
    return ""


def _is_money(column: str, label: str) -> bool:
    shown = (label or column.replace("_", " ")).lower()
    if _RATE_STRONG.search(shown) or _PERCENT_NAME.search(shown) or _RATE_STRONG.search(column):
        return False
    return _MONEY.search(shown) is not None


def column_labels(columns: list[str], column_kinds: list[str], plan: AnalysisPlan | None,
                  currency: str) -> list[dict[str, str]]:
    """One `{"label_vi", "unit"}` per column. `label_vi` is the planner's display name of the metric or dimension
    that the column name spells ("" when none); `unit` is `currency` for a numeric money column, else ""."""
    names = _plan_names(plan)
    result: list[dict[str, str]] = []
    for column, kind in zip(columns, column_kinds, strict=True):
        label = _label(column, names)
        unit = currency if currency and kind == "num" and _is_money(column, label) else ""
        result.append({"label_vi": label, "unit": unit})
    return result
