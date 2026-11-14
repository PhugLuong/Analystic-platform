"""Insight with numbers (T17b, merges T08).

The facts are computed here from the result; the model only rewords them and proposes next questions. Every number
in the model's text must match a fact (or the question), otherwise the facts themselves are shown.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from viqa import prompts
from viqa.contracts import AnalysisPlan, ExecutionResult, InsightOutput, SchemaContext, Usage
from viqa.kinds import column_kind
from viqa.knowledge.model import KnowledgeItem
from viqa.llm import LLMClient, LLMError

MAX_FACTS = 8
MAX_LISTED = 10  # results this small list every item's value, so the model copies instead of guessing
MAX_SINGLE_VALUES = 4
MAX_NEXT_QUESTIONS = 3
FALLBACK_FACTS = 3
MAX_CATEGORY_ROWS = 31
LABEL_CHARS = 60
RELATIVE_TOLERANCE = 0.005
ABSOLUTE_TOLERANCE = 0.01
# Columns whose values must not be summed or shared out (averages, rates, percentages).
_NOT_ADDITIVE = re.compile(r"trung_?binh|\btb\b|ty_?le|phan_?tram|pct|percent|ratio|rate|avg|mean|%|_tb$|^tb_",
                           re.IGNORECASE)
_DATE = re.compile(r"^\d{4}(-\d{2}){0,2}$|^\d{4}-Q[1-4]$")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


@dataclass
class Facts:
    lines: list[str] = field(default_factory=list)
    # Label -> value of each row, for the label/number pairing check.
    values: dict[str, float] = field(default_factory=dict)


def fmt(value: float) -> str:
    """Vietnamese style: dot groups thousands, comma marks decimals; at most 2 decimals."""
    if float(value).is_integer():
        return f"{int(value):,}".replace(",", ".")
    text = f"{value:,.2f}".rstrip("0").rstrip(".")
    return text.replace(",", " ").replace(".", ",").replace(" ", ".")


def pct(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def parse_numbers(text: str) -> list[float]:
    """Numbers as a reader sees them: '1.234,5' (Vietnamese), '1.234' (grouped), '12,5' and '12.5' (decimal)."""
    found: list[float] = []
    for token in _NUMBER.findall(text):
        if "." in token and "," in token:
            normalized = token.replace(".", "").replace(",", ".")
        elif "," in token:
            normalized = token.replace(".", "").replace(",", ".") if token.count(",") == 1 else token.replace(",", "")
        elif re.fullmatch(r"\d{1,3}(\.\d{3})+", token):
            normalized = token.replace(".", "")
        else:
            normalized = token
        try:
            found.append(float(normalized))
        except ValueError:
            continue
    return found


_MIDNIGHT = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T]00:00:00$")
_MONTH_START = re.compile(r"^\d{4}-\d{2}-01$")


def _compact(value: Any) -> str:
    """Date-like values without a meaningless time of day: midnight -> day, otherwise hour and minute only."""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d" if not (value.hour or value.minute or value.second) else "%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    text = str(value)
    match = _MIDNIGHT.match(text)
    return match.group(1) if match else text


def _label(value: Any) -> str:
    text = _compact(value)
    return text if len(text) <= LABEL_CHARS else text[: LABEL_CHARS - 1] + "…"


def _numeric_category(rows: list[list[Any]], index: int) -> bool:
    """A small set of distinct whole numbers used as labels (review score 1–5, a weekday number)."""
    values = [row[index] for row in rows]
    if len(rows) > MAX_CATEGORY_ROWS or any(not isinstance(value, int | float) or isinstance(value, bool)
                                           for value in values):
        return False
    return all(float(value).is_integer() for value in values) and len(set(values)) == len(values)


def compute_facts(result: ExecutionResult, plan: AnalysisPlan | None) -> Facts:
    rows, names = result.rows, list(result.columns)
    if not rows or not names:
        return Facts()
    kinds = [column_kind(dtype) for dtype in result.column_types]
    nums = [i for i, kind in enumerate(kinds) if kind == "num"]
    if len(rows) == 1:
        lines = [f"{names[i]}: {fmt(float(rows[0][i]))}." for i in nums if rows[0][i] is not None]
        return Facts(lines[:MAX_SINGLE_VALUES])
    labels = [i for i, kind in enumerate(kinds) if kind in {"str", "bool", "time"}]
    if not labels and len(nums) >= 2 and _numeric_category(rows, nums[0]):
        labels, nums = [nums[0]], nums[1:]  # T18a: "review_score, so_luong" reads as a category list
    if not labels or not nums:
        return Facts([f"Kết quả có {fmt(len(rows))} dòng."])
    value = nums[0]
    # Two label columns (state × month): each row is one combination, so no trend is read along the first one.
    monthly = {i: all(_MONTH_START.match(_compact(row[i])) for row in rows) for i in labels}

    def name(row: list[Any], i: int) -> str:
        text = _compact(row[i])
        return text[:7] if monthly[i] else text

    points = [(", ".join(name(row, i) for i in labels), float(row[value])) for row in rows if row[value] is not None]
    if not points:
        return Facts([f"Kết quả có {fmt(len(rows))} dòng."])
    shape = plan.answer_shape if plan is not None else "other"
    trend = len(labels) == 1 and (kinds[labels[0]] == "time" or shape == "trend" or all(
        isinstance(item, str) and _DATE.match(item) for item, _ in points))
    metric = names[value]
    lines = [f"Kết quả có {fmt(len(rows))} dòng."]
    values = {_label(item): point for item, point in points}
    if len(points) <= MAX_LISTED:
        lines.append("Giá trị từng mục: " + "; ".join(f"{_label(item)} = {fmt(point)}" for item, point in points) + ".")
    top = max(points, key=lambda point: point[1])
    low = min(points, key=lambda point: point[1])
    if trend:
        (first_label, first), (last_label, last) = points[0], points[-1]
        change = last - first
        text = (f"{metric} từ {fmt(first)} ({_label(first_label)}) đến {fmt(last)} ({_label(last_label)}), "
                f"{'tăng' if change >= 0 else 'giảm'} {fmt(abs(change))}")
        lines.append(text + (f" ({pct(abs(change) / abs(first) * 100)}%)." if first else "."))
        lines.append(f"Cao nhất ở {_label(top[0])} với {fmt(top[1])}; thấp nhất ở {_label(low[0])} với {fmt(low[1])}.")
    else:
        lines.append(f"Cao nhất: {_label(top[0])} với {metric} = {fmt(top[1])}.")
        lines.append(f"Thấp nhất: {_label(low[0])} với {metric} = {fmt(low[1])}.")
    total = sum(point for _, point in points)
    additive = not _NOT_ADDITIVE.search(metric) and all(point >= 0 for _, point in points) and total > 0
    if additive:
        lines.append(f"Tổng {metric}: {fmt(total)}.")
        if not trend:  # a month's share of the period total answers nothing a trend question asks
            lines.append(f"{_label(top[0])} chiếm {pct(top[1] / total * 100)}% tổng.")
            if len(points) > 3:
                head = sum(sorted((point for _, point in points), reverse=True)[:3])
                lines.append(f"3 mục cao nhất chiếm {pct(head / total * 100)}% tổng.")
    return Facts(lines[:MAX_FACTS], values)


def _close(number: float, other: float) -> bool:
    return abs(number - other) <= max(RELATIVE_TOLERANCE * abs(other), ABSOLUTE_TOLERANCE)


def numbers_supported(text: str, facts: Facts, question: str) -> bool:
    """Every number must come from the facts or the question, and a number written right after an item's label
    (`A (6.000)`, `A: 6.000`, `A = 6.000`) must be that item's own value: a real number on the wrong item fails."""
    allowed = parse_numbers(" ".join(facts.lines)) + parse_numbers(question)
    for number in parse_numbers(text):
        if not any(_close(number, other) for other in allowed):
            return False
    for label, value in facts.values.items():
        if len(label) < 2:
            continue
        for match in re.finditer(re.escape(label) + r"\s*[(:=–-]\s*(" + _NUMBER.pattern + ")", text):
            written = parse_numbers(match.group(1))
            if written and not _close(written[0], value):
                return False
    return True


def _tables(schema: SchemaContext) -> str:
    return "\n".join(f"- {table.name}: {', '.join(column.name for column in table.columns[:15])}"
                     for table in schema.tables)


@dataclass
class Insight:
    text: str
    source: str  # "llm" or "facts"
    next_questions: list[str]
    usage: Usage
    warning: str | None = None


def write_insight(llm: LLMClient, question: str, facts: Facts, schema: SchemaContext,
                  methods: list[KnowledgeItem] | None = None, examples: str = "") -> Insight:
    fallback = " ".join(facts.lines[:FALLBACK_FACTS])
    numbered = "\n".join(f"{index}. {line}" for index, line in enumerate(facts.lines, start=1))
    guide = "\n".join(f"- {item.prompt_line()}" for item in methods or []) or "- (không có)"
    system = prompts.render("insight", facts=numbered, tables=_tables(schema), methods=guide, examples=examples)
    try:
        output, usage = llm.complete(
            [{"role": "system", "content": system}, {"role": "user", "content": question}], InsightOutput,
        )
    except LLMError as error:
        return Insight(fallback, "facts", [], error.usage, f"Không viết được nhận xét: {error}")
    questions = [item.strip() for item in output.next_questions if item.strip()][:MAX_NEXT_QUESTIONS]
    text = output.insight.strip()
    if not text or not numbers_supported(text, facts, question):
        return Insight(fallback, "facts", questions, usage)
    return Insight(text, "llm", questions, usage)
