"""Insight with numbers (T17b, merges T08).

The facts are computed here from the result; the model only rewords them and proposes next questions. Every number
in the model's text must match a fact (or the question), otherwise the facts themselves are shown.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from viqa import prompts
from viqa.contracts import AnalysisPlan, ExecutionResult, InsightOutput, InsightOutputV2, SchemaContext, Usage
from viqa.kinds import column_kind
from viqa.knowledge.model import KnowledgeItem
from viqa.knowledge.styles import StyleCard, style_cards_block
from viqa.llm import LLMClient, LLMError

MAX_FACTS = 14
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
class NamedFact:
    """T53a: one fact under a stable key; `value` is a number (checked) or an item/period name, `text` a sentence."""
    key: str
    value: float | str
    text: str


@dataclass
class Facts:
    lines: list[str] = field(default_factory=list)
    # Label -> value of each row, for the label/number pairing check.
    values: dict[str, float] = field(default_factory=dict)
    named: dict[str, NamedFact] = field(default_factory=dict)
    metric: str = ""  # the value column's name
    metric_vi: str = ""  # display name when the plan has exactly one metric
    shape: str = "other"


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
        shown = [i for i in nums if rows[0][i] is not None][:MAX_SINGLE_VALUES]
        lines = [f"{names[i]}: {fmt(float(rows[0][i]))}." for i in shown]
        return Facts(lines, named=_single_named(rows[0], names, shown), metric_vi=_metric_vi(plan),
                     shape=plan.answer_shape if plan is not None else "other")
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
    comparison = shape == "comparison" and len(labels) == 1 and 2 <= len(points) <= 3
    if comparison:  # 2-3 groups read in the order given, even when their labels look like years
        named, extra = _comparison_named(points), _COMPARISON_LINES
    elif trend:
        named, extra = _trend_named(points), _TREND_LINES
    else:
        named, extra = _grouped_named(points, additive, total), _GROUPED_LINES
    for key in extra:
        fact = named.get(key)
        if fact is not None and fact.text not in lines:
            lines.append(fact.text)
    return Facts(lines[:MAX_FACTS], values, named, metric, _metric_vi(plan), shape)


_GROUPED_LINES = ("lan_1_2", "lan_1_tb", "so_muc_80", "ty_trong_duoi_1", "chenh_lech", "tb_muc", "trung_vi")
_TREND_LINES = ("ty_le_ky_truoc", "ty_le_cung_ky", "ty_le_ky_cuoi_trung_vi", "so_ky_tang", "tb_ky", "ky_tang_manh",
                "ky_giam_manh")
_COMPARISON_LINES = ("ty_le_thay_doi", "chenh_lech", "lan_1_cuoi")
_SHARE_COLUMN = re.compile(r"^(so|tong)_", re.IGNORECASE)
_YEAR_MONTH = re.compile(r"^(\d{4})-(\d{2})$")


def _metric_vi(plan: AnalysisPlan | None) -> str:
    return plan.metrics[0].strip() if plan is not None and len(plan.metrics) == 1 else ""


class _Named(dict):
    def put(self, key: str, value: float | str, text: str) -> None:
        digits = 1 if key.startswith("ty_") else 2  # shares and rates read with one decimal, ratios with two
        self[key] = NamedFact(key, round(value, digits) if isinstance(value, float) else value, text)


def _single_named(row: list[Any], names: list[str], shown: list[int]) -> dict[str, NamedFact]:
    named = _Named()
    for i in shown:
        named.put(f"gia_tri_{names[i]}", float(row[i]), f"{names[i]}: {fmt(float(row[i]))}.")
    if len(shown) == 2:
        first, second = float(row[shown[0]]), float(row[shown[1]])
        if (_SHARE_COLUMN.match(names[shown[0]]) and _SHARE_COLUMN.match(names[shown[1]])
                and 0 <= first <= second and second != 0):
            named.put("ty_le_hai_cot", first / second * 100,
                      f"{names[shown[0]]} chiếm {pct(first / second * 100)}% {names[shown[1]]}.")
    return dict(named)


def _comparison_named(points: list[tuple[str, float]]) -> dict[str, NamedFact]:
    """2-3 groups, read in the order the result gives them (never re-sorted)."""
    named = _Named()
    first_label, first = _label(points[0][0]), points[0][1]
    second_label, second = _label(points[1][0]), points[1][1]
    named.put("muc_1", first_label, f"Mục thứ nhất: {first_label}.")
    named.put("gia_tri_1", first, f"{first_label}: {fmt(first)}.")
    named.put("muc_2", second_label, f"Mục thứ hai: {second_label}.")
    named.put("gia_tri_2", second, f"{second_label}: {fmt(second)}.")
    diff = second - first
    named.put("chenh_lech", diff, f"Chênh lệch tuyệt đối giữa {second_label} và {first_label} là {fmt(abs(diff))}.")
    if first:
        change = diff / abs(first) * 100
        word = "tăng" if diff >= 0 else "giảm"
        named.put("ty_le_thay_doi", change,
                  f"{second_label} đạt {fmt(second)}, {word} {pct(abs(change))}% so với {first_label} ({fmt(first)}).")
        named.put("tang_giam", word, f"{second_label} {word} so với {first_label}.")
    last_label, last = _label(points[-1][0]), points[-1][1]
    if last > 0:
        named.put("lan_1_cuoi", first / last, f"{first_label} gấp {fmt(round(first / last, 2))} lần {last_label}.")
    return dict(named)


def _grouped_named(points: list[tuple[str, float]], additive: bool, total: float) -> dict[str, NamedFact]:
    named = _Named()
    ranked = sorted(points, key=lambda point: point[1], reverse=True)
    count = len(ranked)
    named.put("so_muc", float(count), f"Có {fmt(count)} mục.")
    if additive:
        named.put("tong", total, f"Tổng cộng {fmt(total)}.")
    for index in range(min(count, 2)):
        label, value = _label(ranked[index][0]), ranked[index][1]
        named.put(f"muc_{index + 1}", label, f"Mục xếp thứ {index + 1}: {label}.")
        named.put(f"gia_tri_{index + 1}", value, f"{label}: {fmt(value)}.")
    for index in (3, 4):
        if count > index:
            label = _label(ranked[index][0])
            named.put(f"muc_{index + 1}", label, f"Mục xếp thứ {index + 1}: {label}.")
    if count >= 2:
        top_label, top = _label(ranked[0][0]), ranked[0][1]
        low_label, low = _label(ranked[-1][0]), ranked[-1][1]
        second_label, second = _label(ranked[1][0]), ranked[1][1]
        named.put("muc_cuoi", low_label, f"Mục thấp nhất: {low_label}.")
        named.put("gia_tri_cuoi", low, f"{low_label}: {fmt(low)}.")
        if additive:
            named.put("ty_trong_1", top / total * 100, f"{top_label} chiếm {pct(top / total * 100)}% tổng.")
            named.put("ty_trong_2", second / total * 100, f"{second_label} chiếm {pct(second / total * 100)}% tổng.")
            named.put("ty_trong_con_lai", 100 - top / total * 100,
                      f"Các mục còn lại chiếm {pct(100 - top / total * 100)}% tổng.")
            named.put("so_muc_con_lai", float(count - 1), f"Còn lại {fmt(count - 1)} mục.")
            if count > 3:
                head = sum(value for _, value in ranked[:3])
                named.put("ty_trong_top3", head / total * 100, f"3 mục đầu chiếm {pct(head / total * 100)}% tổng.")
        if second > 0:
            named.put("lan_1_2", top / second,
                      f"{top_label} gấp {fmt(round(top / second, 2))} lần {second_label} ({fmt(second)}).")
        mean = sum(value for _, value in ranked) / count
        if mean > 0:
            named.put("lan_1_tb", top / mean,
                      f"{top_label} gấp {fmt(round(top / mean, 2))} lần mức trung bình các mục.")
        if low > 0:
            named.put("lan_1_cuoi", top / low, f"{top_label} gấp {fmt(round(top / low, 2))} lần {low_label}.")
        named.put("chenh_1_2", top - second, f"Chênh lệch giữa {top_label} và {second_label} là {fmt(top - second)}.")
        named.put("chenh_lech", top - low, f"Chênh lệch giữa cao nhất và thấp nhất là {fmt(top - low)}.")
        named.put("tb_muc", mean, f"Trung bình các mục: {fmt(round(mean, 2))}.")
        median = statistics.median(value for _, value in ranked)
        named.put("trung_vi", median, f"Trung vị các mục: {fmt(round(median, 2))}.")
        if top:
            named.put("ty_le_chenh", (top - low) / top * 100,
                      f"Mục thấp nhất kém mục cao nhất {pct((top - low) / top * 100)}%.")
    if additive and count >= 5:
        running, needed = 0.0, count
        for index, (_, value) in enumerate(ranked, start=1):
            running += value
            if running >= 0.8 * total:
                needed = index
                break
        named.put("so_muc_80", float(needed), f"{fmt(needed)} trong {fmt(count)} mục đã chiếm 80% tổng.")
    if additive and count >= 8:
        small = [value for _, value in ranked if value / total < 0.01]
        if small:
            share = sum(small) / total * 100
            named.put("so_muc_duoi_1", float(len(small)), f"{fmt(len(small))} mục mỗi mục dưới 1% tổng.")
            named.put("ty_trong_duoi_1", share,
                      f"{fmt(len(small))} mục nhỏ (mỗi mục dưới 1%) cộng lại chiếm {pct(share)}% tổng.")
    return dict(named)


def _trend_named(points: list[tuple[str, float]]) -> dict[str, NamedFact]:
    if len(points) < 2:
        return {}
    named = _Named()
    labels = [_label(label) for label, _ in points]
    values = [value for _, value in points]
    first_label, first, last_label, last = labels[0], values[0], labels[-1], values[-1]
    named.put("ky_dau", first_label, f"Kỳ đầu: {first_label}.")
    named.put("gia_tri_dau", first, f"{first_label}: {fmt(first)}.")
    named.put("ky_cuoi", last_label, f"Kỳ cuối: {last_label}.")
    named.put("gia_tri_cuoi", last, f"{last_label}: {fmt(last)}.")
    if first:
        change = (last - first) / abs(first) * 100
        named.put("ty_le_thay_doi", change,
                  f"Từ {first_label} đến {last_label} {'tăng' if change >= 0 else 'giảm'} {pct(abs(change))}%.")
    peak = max(range(len(values)), key=lambda i: values[i])
    trough = min(range(len(values)), key=lambda i: values[i])
    named.put("ky_dinh", labels[peak], f"Cao nhất ở {labels[peak]}.")
    named.put("gia_tri_dinh", values[peak], f"{labels[peak]}: {fmt(values[peak])}.")
    named.put("ky_day", labels[trough], f"Thấp nhất ở {labels[trough]}.")
    named.put("gia_tri_day", values[trough], f"{labels[trough]}: {fmt(values[trough])}.")
    mean = sum(values) / len(values)
    named.put("tb_ky", mean, f"Trung bình mỗi kỳ: {fmt(round(mean, 2))}.")
    steps = [values[i] - values[i - 1] for i in range(1, len(values))]
    ups, downs = sum(1 for step in steps if step > 0), sum(1 for step in steps if step < 0)
    text = f"Có {fmt(ups)} kỳ tăng và {fmt(downs)} kỳ giảm so với kỳ liền trước."
    named.put("so_ky_tang", float(ups), text)
    named.put("so_ky_giam", float(downs), text)
    previous_label, previous = labels[-2], values[-2]
    named.put("ky_truoc", previous_label, f"Kỳ liền trước: {previous_label}.")
    if previous:
        change = (last - previous) / abs(previous) * 100
        word = "tăng" if change >= 0 else "giảm"
        named.put("ty_le_ky_truoc", change, f"{last_label} {word} {pct(abs(change))}% so với {previous_label}.")
        named.put("tang_giam_ky_truoc", word, f"{last_label} {word} so với {previous_label}.")
    up = max(range(len(steps)), key=lambda i: steps[i])
    if steps[up] > 0:
        named.put("ky_tang_manh", labels[up + 1], f"Tăng mạnh nhất ở {labels[up + 1]}.")
        named.put("muc_tang_manh", steps[up], f"Tăng mạnh nhất ở {labels[up + 1]}, thêm {fmt(steps[up])}.")
    down = min(range(len(steps)), key=lambda i: steps[i])
    if steps[down] < 0:
        named.put("ky_giam_manh", labels[down + 1], f"Giảm mạnh nhất ở {labels[down + 1]}.")
        named.put("muc_giam_manh", abs(steps[down]),
                  f"Giảm mạnh nhất ở {labels[down + 1]}, bớt {fmt(abs(steps[down]))}.")
    match = _YEAR_MONTH.match(last_label)
    if match:
        year_ago = f"{int(match.group(1)) - 1:04d}-{match.group(2)}"
        before = values[labels.index(year_ago)] if year_ago in labels else 0.0
        if before:
            change = (last - before) / abs(before) * 100
            word = "tăng" if change >= 0 else "giảm"
            named.put("ty_le_cung_ky", change,
                      f"{last_label} {word} {pct(abs(change))}% so với cùng kỳ năm trước ({year_ago}).")
            named.put("tang_giam_cung_ky", word, f"{last_label} {word} so với {year_ago}.")
    if len(values) >= 4:
        median = statistics.median(values[:-1])
        if median > 0 and last < 0.5 * median:
            warning = (f"{last_label} chỉ bằng {pct(last / median * 100)}% trung vị các kỳ trước; "
                       "nhiều khả năng dữ liệu kỳ này chưa đủ.")
            named.put("ty_le_ky_cuoi_trung_vi", last / median * 100, warning)
            named.put("ky_cuoi_bat_thuong", 1.0, warning)
    return dict(named)


def _close(number: float, other: float) -> bool:
    return abs(number - other) <= max(RELATIVE_TOLERANCE * abs(other), ABSOLUTE_TOLERANCE)


def _allowed_numbers(facts: Facts, question: str) -> list[float]:
    allowed = parse_numbers(" ".join(facts.lines)) + parse_numbers(question)
    for fact in facts.named.values():
        if isinstance(fact.value, int | float):
            allowed += [float(fact.value), abs(float(fact.value))]
    return allowed


def unsupported_numbers(text: str, facts: Facts, question: str) -> list[str]:
    """The numbers of `text` (as written) that are in neither the facts nor the question."""
    allowed = _allowed_numbers(facts, question)
    return [token for token in _NUMBER.findall(text)
            if not any(_close(number, other) for number in parse_numbers(token) for other in allowed)]


def numbers_supported(text: str, facts: Facts, question: str) -> bool:
    """Every number must come from the facts or the question, and a number written right after an item's label
    (`A (6.000)`, `A: 6.000`, `A = 6.000`) must be that item's own value: a real number on the wrong item fails."""
    allowed = _allowed_numbers(facts, question)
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
    parts: dict[str, Any] | None = None  # T53a: the written-out fallback (ket_luan, phat_hien, luu_y, gia_thuyet)
    dropped: int = 0  # T53b: sentences removed by the per-sentence number check


def write_insight(llm: LLMClient, question: str, facts: Facts, schema: SchemaContext,
                  methods: list[KnowledgeItem] | None = None, examples: str = "") -> Insight:
    from viqa.insight_fallback import fallback_text  # late import: that module needs this one's formatters

    parts = fallback_text(facts, facts.shape)
    written = " ".join([parts["ket_luan"], *parts["phat_hien"]]).strip()
    fallback = written or " ".join(facts.lines[:FALLBACK_FACTS])
    numbered = "\n".join(f"{index}. {line}" for index, line in enumerate(facts.lines, start=1))
    guide = "\n".join(f"- {item.prompt_line()}" for item in methods or []) or "- (không có)"
    system = prompts.render("insight", facts=numbered, tables=_tables(schema), methods=guide, examples=examples)
    try:
        output, usage = llm.complete(
            [{"role": "system", "content": system}, {"role": "user", "content": question}], InsightOutput,
        )
    except LLMError as error:
        return Insight(fallback, "facts", [], error.usage, f"Không viết được nhận xét: {error}", parts)
    questions = [item.strip() for item in output.next_questions if item.strip()][:MAX_NEXT_QUESTIONS]
    text = output.insight.strip()
    if not text or not numbers_supported(text, facts, question):
        return Insight(fallback, "facts", questions, usage, None, parts)
    return Insight(text, "llm", questions, usage)


# ---------------------------------------------------------------------------------------------------------------
# T53b: the analyst's answer in parts, checked sentence by sentence.

HYPOTHESIS_LABEL = "Giả thuyết (cần kiểm chứng):"
_SENTENCE_END = re.compile(r"(?<=[.;])\s+")
_DIGIT = re.compile(r"\d")


def split_sentences(text: str) -> list[str]:
    """Sentences cut after '. ' or '; '; a number such as 1.234,5 has no space after its dot and stays whole."""
    return [piece.strip() for piece in _SENTENCE_END.split(text.strip()) if piece.strip()]


def display_names(columns: list[str], plan: AnalysisPlan | None) -> str:
    """Display names of the result columns: the plan's metrics and dimensions, else the column names with spaces."""
    planned = [name.strip() for name in (plan.metrics + plan.dimensions if plan is not None else []) if name.strip()]
    return ", ".join(planned or [name.replace("_", " ") for name in columns])


def keyed_facts(facts: Facts, names: str) -> str:
    """The facts as `- key = value — sentence` lines, led by the display names of the result's columns."""
    lines = [f"- metric_vi = {names or facts.metric_vi or 'giá trị'} — tên hiển thị của các cột kết quả"]
    for fact in facts.named.values():
        if isinstance(fact.value, str):
            shown = fact.value
        else:
            shown = pct(fact.value) if fact.key.startswith("ty_") else fmt(fact.value)
        lines.append(f"- {fact.key} = {shown} — {fact.text}")
    return "\n".join(lines)


def compose_text(parts: dict[str, Any]) -> str:
    """The flat text older readers use: conclusion and findings, then the labelled hypothesis."""
    text = " ".join([parts["ket_luan"], *parts["phat_hien"]]).strip()
    if parts["gia_thuyet"]:
        text = f"{text} {HYPOTHESIS_LABEL} {parts['gia_thuyet']}".strip()
    return text


def _keep_supported(text: str, facts: Facts, question: str) -> tuple[str, int]:
    """`text` without the sentences that carry a number the facts do not have, and how many were removed."""
    kept, dropped = [], 0
    for sentence in split_sentences(text):
        if numbers_supported(sentence, facts, question):
            kept.append(sentence)
        else:
            dropped += 1
    return " ".join(kept), dropped


def _check_parts(output: InsightOutputV2, facts: Facts, question: str) -> tuple[dict[str, Any], int]:
    """Filter each part: unsupported sentences of findings and caveat go, a hypothesis with any digit goes.
    The conclusion is returned as written; the caller decides whether it needs a second try."""
    dropped = 0
    findings = []
    for item in output.phat_hien:
        text, count = _keep_supported(item, facts, question)
        dropped += count
        if text:
            findings.append(text)
    caveat, count = _keep_supported(output.luu_y, facts, question)
    dropped += count
    hypothesis = output.gia_thuyet.strip()
    if _DIGIT.search(hypothesis):
        hypothesis, dropped = "", dropped + 1
    return {"ket_luan": output.ket_luan.strip(), "phat_hien": findings, "luu_y": caveat,
            "gia_thuyet": hypothesis}, dropped


def write_insight_v2(llm: LLMClient, question: str, facts: Facts, schema: SchemaContext, names: str = "",
                     methods: list[KnowledgeItem] | None = None, cards: list[StyleCard] | None = None) -> Insight:
    """One call for the analyst's parts, a number check per sentence, and at most one rewrite of a bad conclusion."""
    from viqa.insight_fallback import fallback_text  # late import: that module needs this one's formatters

    fallback_parts = fallback_text(facts, facts.shape)
    fallback = compose_text(fallback_parts) or " ".join(facts.lines[:FALLBACK_FACTS])
    guide = "\n".join(f"- {item.prompt_line()}" for item in methods or []) or "- (không có)"
    system = prompts.render("insight_v2", facts=keyed_facts(facts, names), tables=_tables(schema), methods=guide,
                            cards=style_cards_block(cards or []))
    messages = [{"role": "system", "content": system}, {"role": "user", "content": question}]
    try:
        output, usage = llm.complete(messages, InsightOutputV2)
    except LLMError as error:
        return Insight(fallback, "facts", [], error.usage, f"Không viết được nhận xét: {error}", fallback_parts)
    questions = [item.strip() for item in output.next_questions if item.strip()][:MAX_NEXT_QUESTIONS]
    parts, dropped = _check_parts(output, facts, question)
    source = "llm"
    if not parts["ket_luan"] or not numbers_supported(parts["ket_luan"], facts, question):
        bad = unsupported_numbers(parts["ket_luan"], facts, question) or ["(một số gắn sai mục)"]
        retry = (f"Kết luận có số {', '.join(dict.fromkeys(bad))} không có trong dữ kiện. "
                 "Viết lại toàn bộ JSON, chỉ dùng số trong dữ kiện.")
        messages = [*messages, {"role": "assistant", "content": output.model_dump_json()},
                    {"role": "user", "content": retry}]
        try:
            second, extra = llm.complete(messages, InsightOutputV2)
        except LLMError as error:
            usage.add(error.usage)
            return Insight(fallback, "facts", questions, usage, f"Không viết lại được nhận xét: {error}",
                           fallback_parts)
        usage.add(extra)
        questions = [item.strip() for item in second.next_questions if item.strip()][:MAX_NEXT_QUESTIONS] or questions
        parts, dropped = _check_parts(second, facts, question)
        source = "llm_retry"
        if not parts["ket_luan"] or not numbers_supported(parts["ket_luan"], facts, question):
            return Insight(fallback, "facts", questions, usage, None, fallback_parts)
    return Insight(compose_text(parts), source, questions, usage, None, parts, dropped)
