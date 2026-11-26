"""Recommended chart for a result (T17b): fixed rules on the plan's answer shape and the column kinds, no LLM.

Kinds and channels mirror web/src/chart/chartTypes.ts. Aggregates are "none" because the SQL already grouped.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from viqa.contracts import AnalysisPlan, ExecutionResult
from viqa.kinds import column_kind

MAX_COLORS = 8
# Mirror of CHART_TYPES in web/src/chart/chartTypes.ts (T17d); tests/test_t17d.py reads that file to keep both equal.
CHART_RULES: dict[str, tuple[dict[str, set[str]], dict[str, set[str]]]] = {
    "barV": ({"x": {"str", "time", "bool"}, "y": {"num"}}, {"color": {"str", "bool"}}),
    "barH": ({"x": {"num"}, "y": {"str", "bool"}}, {"color": {"str", "bool"}}),
    "stackedBar": ({"x": {"str", "time"}, "y": {"num"}, "color": {"str", "bool"}}, {}),
    "groupedBar": ({"x": {"str", "time"}, "y": {"num"}, "color": {"str", "bool"}}, {}),
    "line": ({"x": {"time", "num", "str"}, "y": {"num"}}, {"color": {"str", "bool"}}),
    "area": ({"x": {"time", "num"}, "y": {"num"}}, {"color": {"str", "bool"}}),
    "scatter": ({"x": {"num"}, "y": {"num"}}, {"color": {"str", "bool"}, "size": {"num"}}),
    "pie": ({"y": {"num"}, "color": {"str", "bool"}}, {}),
    "heatmap": ({"x": {"str", "time"}, "y": {"str"}, "color": {"num"}}, {}),
    "histogram": ({"x": {"num"}}, {}),
    "boxplot": ({"y": {"num"}}, {"x": {"str", "bool"}}),
    "kpi": ({"y": {"num"}}, {"x": {"str", "bool"}}),
    "table": ({}, {}),
    "lollipop": ({"x": {"str", "time", "bool"}, "y": {"num"}}, {}),
    "strip": ({"y": {"num"}}, {"x": {"str", "bool"}, "color": {"str", "bool"}}),
    "regression": ({"x": {"num"}, "y": {"num"}}, {"color": {"str", "bool"}}),
    "density": ({"x": {"num"}}, {"color": {"str", "bool"}}),
}
AGGREGATES = ("none", "sum", "mean", "count", "min", "max")
CHART_LABELS = {
    "barV": "cột đứng", "barH": "cột ngang", "stackedBar": "cột chồng", "groupedBar": "cột nhóm", "line": "đường",
    "area": "miền", "scatter": "phân tán", "pie": "tròn", "heatmap": "nhiệt", "histogram": "phân bố",
    "boxplot": "hộp", "kpi": "chỉ số", "table": "chỉ bảng",
    "lollipop": "kẹo mút", "strip": "dải điểm", "regression": "hồi quy", "density": "mật độ",
}
_DATE = re.compile(r"^\d{4}(-\d{2}){0,2}$|^\d{4}-Q[1-4]$")
_SHARE = re.compile(r"tỷ trọng|tỉ trọng|cơ cấu|phần trăm|tỷ lệ .*tổng|chiếm bao nhiêu")


def validate_encoding(kind: str, channels: dict[str, dict[str, str]], columns: dict[str, str]) -> str | None:
    """Why an encoding cannot be drawn, in Vietnamese, or None. `columns` maps a column name to its kind."""
    if kind not in CHART_RULES:
        return f"Loại biểu đồ không hợp lệ: {kind}"
    required, optional = CHART_RULES[kind]
    allowed = {**required, **optional}
    fields: list[str] = []
    for channel, value in channels.items():
        if channel not in allowed:
            return f"Biểu đồ {CHART_LABELS[kind]} không có kênh {channel}"
        field, aggregate = value.get("field", ""), value.get("aggregate", "none")
        if field not in columns:
            return f"Không có cột {field}"
        if columns[field] not in allowed[channel]:
            return f"Kênh {channel} của biểu đồ {CHART_LABELS[kind]} không nhận cột {field} ({columns[field]})"
        if aggregate not in AGGREGATES:
            return f"Phép gộp không hợp lệ: {aggregate}"
        fields.append(field)
    missing = [channel for channel in required if channel not in channels]
    if missing:
        return f"Biểu đồ {CHART_LABELS[kind]} cần kênh {', '.join(missing)}"
    if len(set(fields)) < len(fields):
        return "Mỗi cột chỉ dùng cho một kênh"
    return None


def is_ordered(sql: str) -> bool:
    """True when the top-level query has ORDER BY (moved from api/app in T17b)."""
    try:
        tree = parse_one(sql, read="duckdb")
    except (SqlglotError, ValueError):
        return False
    return isinstance(tree, (exp.Select, exp.SetOperation)) and tree.args.get("order") is not None


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _channel(field: str) -> dict[str, str]:
    return {"field": field, "aggregate": "none"}


def _distinct(rows: list[list[Any]], index: int) -> int:
    return len({row[index] for row in rows})


def recommend_chart(
    result: ExecutionResult, plan: AnalysisPlan | None, question: str = "", ordered: bool = False,
) -> dict[str, Any] | None:
    if not result.columns or not result.rows:
        return None
    kinds = [column_kind(dtype) for dtype in result.column_types]
    names = list(result.columns)
    nums = [names[i] for i, kind in enumerate(kinds) if kind == "num"]
    texts = [i for i, kind in enumerate(kinds) if kind in {"str", "bool"}]
    times = [names[i] for i, kind in enumerate(kinds) if kind == "time"]
    shape = plan.answer_shape if plan is not None else "other"
    rows = result.rows

    def spec(kind: str, reason: str, **channels: str) -> dict[str, Any]:
        return {"chartKind": kind, "channels": {key: _channel(value) for key, value in channels.items()},
                "ordered": ordered, "reason": reason}

    if len(rows) == 1 and nums:
        label = next((names[i] for i in texts if rows[0][i] is not None and str(rows[0][i]).strip()), None)
        if label is None:
            return spec("kpi", "Một giá trị", y=nums[0])
        return spec("kpi", "Một mục", y=nums[0], x=label)  # T61: the item the value belongs to is shown with it
    # Months are often strings such as '2017-03' (the Olist conventions ask for strftime), so a date-shaped
    # first column or a "trend" plan also makes a time axis.
    dated = kinds[0] == "str" and all(isinstance(row[0], str) and _DATE.match(row[0]) for row in rows)
    trend_axis = times[0] if times else (names[0] if shape == "trend" or dated else None)
    values = [name for name in nums if name != trend_axis]
    if trend_axis and values:
        channels = {"x": trend_axis, "y": values[0]}
        others = [i for i in texts if names[i] != trend_axis]
        if len(others) == 1 and _distinct(rows, others[0]) <= MAX_COLORS:
            channels["color"] = names[others[0]]
        return spec("line", "Chuỗi theo thời gian", **channels)
    texts = [i for i in texts if names[i] != trend_axis]
    if len(texts) == 2 and len(nums) == 1 and _distinct(rows, texts[1]) <= MAX_COLORS:
        return spec("groupedBar", "So sánh theo hai chiều", x=names[texts[0]], y=nums[0], color=names[texts[1]])
    if len(texts) == 1 and len(nums) == 1:
        label, value = names[texts[0]], nums[0]
        wording = _fold(f"{question} {plan.intent if plan else ''}")
        if _SHARE.search(wording) and len(rows) <= MAX_COLORS:
            return spec("pie", "Tỷ trọng của từng nhóm", y=value, color=label)
        if shape == "ranking" or len(rows) > MAX_COLORS:
            return spec("barH", "Xếp hạng", x=value, y=label)
        return spec("barV", "So sánh giữa các nhóm", x=label, y=value)
    if not texts and len(nums) >= 2:
        return spec("scatter", "Quan hệ giữa hai chỉ số", x=nums[0], y=nums[1])
    return None
