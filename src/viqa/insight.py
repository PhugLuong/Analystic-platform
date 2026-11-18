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
from viqa.knowledge.fields import GENERAL_MARK, has_meaning
from viqa.knowledge.model import KnowledgeItem
from viqa.knowledge.search import fold
from viqa.knowledge.styles import StyleCard, style_cards_block
from viqa.llm import LLMClient, LLMError

MAX_FACTS = 14
MAX_LAN_1_CUOI = 20  # T53g: a first-over-last multiple above this is a lopsided result, not a useful figure
MIN_ITEMS_FOR_MEAN = 4  # T53g: "gấp … lần mức trung bình" needs at least this many items
MAX_GAP_PERCENT = 95  # T53g: "kém … %" from here up is just "almost nothing"
COLUMN_MEANING_CHARS = 50
MAX_TABLE_COLUMNS = 15
HYPOTHESIS_COPY = 0.6  # T53g: Jaccard overlap with a sample card's hypothesis from which it counts as a copy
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
_NOT_ADDITIVE_VI = re.compile(r"trung bình|trung vị|tỷ lệ|tỉ lệ|phần trăm|%", re.IGNORECASE)
_RATE_STRONG = re.compile(r"ty_?le|tỷ lệ|tỉ lệ|phan_?tram|phần trăm|pct|percent|%", re.IGNORECASE)
_RATE_WEAK = re.compile(r"ratio|rate", re.IGNORECASE)
_MONEY = re.compile(r"doanh thu|giá trị|tiền|lợi nhuận")
_UNIT_PREFIXES = ("số lượng ", "số ", "tổng ")
_LOW_WORDS = ("thấp nhất", "ít nhất", "kém nhất", "chậm nhất", "nhỏ nhất")
_HIGH_WORDS = ("cao nhất", "nhiều nhất", "lớn nhất", "đứng đầu", "nhanh nhất", "tốt nhất")
THIN_RATIO = 0.5  # a last period below this share of the median of the full periods is "thiếu dữ liệu"
MIN_MULTIPLE = 1.2  # "gấp r lần" only from this ratio up; below it the gap reads as a percent
_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
_QUARTER = re.compile(r"^(\d{4})-Q([1-4])$")
_YEAR = re.compile(r"^\d{4}$")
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
    rate: bool = False  # T53e: the value column is a rate (changes read in percentage points)
    don_vi: str = ""  # T53e: counting unit taken from the display name ("hóa đơn"); empty for money, rates, averages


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


def period_label(text: str) -> str:
    """Period labels as a reader says them: '2025-10' -> 'tháng 10/2025', '2025-Q4' -> 'quý 4/2025'."""
    if match := _MONTH.match(text):
        return f"tháng {int(match.group(2))}/{match.group(1)}" if 1 <= int(match.group(2)) <= 12 else text
    if match := _QUARTER.match(text):
        return f"quý {match.group(2)}/{match.group(1)}"
    return f"năm {text}" if _YEAR.match(text) else text


def is_pct_key(key: str) -> bool:
    """Keys whose number is a percentage and reads with one decimal."""
    return key.startswith(("ty_", "hon_"))


def _is_rate(metric: str, metric_vi: str, values: list[float]) -> bool:
    """T53e: the metric is a rate/percentage (named so, or named like a ratio with every value in [0, 100])."""
    if _RATE_STRONG.search(metric) or _RATE_STRONG.search(metric_vi):
        return True
    return bool(_RATE_WEAK.search(metric)) and all(0 <= value <= 100 for value in values)


def unit_name(metric_vi: str, metric: str = "") -> str:
    """'số hóa đơn' -> 'hóa đơn'. Empty for money, averages, rates and names without a counting prefix."""
    text = metric_vi.strip().lower()
    if (not text or _MONEY.search(text) or _NOT_ADDITIVE.search(metric) or _NOT_ADDITIVE_VI.search(text)
            or _RATE_STRONG.search(text)):
        return ""
    stripped = text
    for _ in range(2):
        for prefix in _UNIT_PREFIXES:
            if stripped.startswith(prefix):
                stripped = stripped[len(prefix):].strip()
                break
    return stripped if stripped != text else ""


def _direction(question: str, points: list[tuple[str, float]]) -> str:
    """'thap_nhat' when the question asks for the lowest items or the rows already rise; else 'cao_nhat'."""
    text = question.lower()
    low = any(word in text for word in _LOW_WORDS)
    high = any(word in text for word in _HIGH_WORDS)
    if low and not high:
        return "thap_nhat"
    values = [value for _, value in points]
    if len(values) >= 3 and all(a <= b for a, b in zip(values, values[1:], strict=False)) and values[0] < values[-1]:
        return "thap_nhat"
    return "cao_nhat"


def thin_tail(values: list[float]) -> int:
    """How many periods at the end (at most 3) are far below the median of the full periods before them."""
    count = len(values)
    if count < 4:
        return 0
    for tail in (3, 2, 1):
        full = values[: count - tail]
        if len(full) < 3:
            continue
        median = statistics.median(full)
        if median > 0 and all(value < THIN_RATIO * median for value in values[count - tail:]):
            return tail
    return 0


def compute_facts(result: ExecutionResult, plan: AnalysisPlan | None, question: str = "") -> Facts:
    rows, names = result.rows, list(result.columns)
    if not rows or not names:
        return Facts()
    kinds = [column_kind(dtype) for dtype in result.column_types]
    nums = [i for i, kind in enumerate(kinds) if kind == "num"]
    if len(rows) == 1:
        shown = [i for i in nums if rows[0][i] is not None][:MAX_SINGLE_VALUES]
        lines = [f"{names[i]}: {fmt(float(rows[0][i]))}." for i in shown]
        metric_vi = _metric_vi(plan)
        don_vi = unit_name(metric_vi, names[shown[0]]) if len(shown) == 1 else ""
        named = _single_named(rows[0], names, shown, don_vi)
        if don_vi:
            named["don_vi"] = NamedFact("don_vi", don_vi, f"Đơn vị: {don_vi}.")
        return Facts(lines, named=named, metric_vi=metric_vi, shape=plan.answer_shape if plan is not None else "other",
                     don_vi=don_vi)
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
    metric_vi = _metric_vi(plan)
    rate = _is_rate(metric, metric_vi, [point for _, point in points])
    don_vi = unit_name(metric_vi, metric)
    suffix = "%" if rate else (f" {don_vi}" if don_vi else "")
    lines = [f"Kết quả có {fmt(len(rows))} dòng."]
    values = {_label(item): point for item, point in points}
    if len(points) <= MAX_LISTED:
        lines.append("Giá trị từng mục: " + "; ".join(f"{_label(item)} = {fmt(point)}" for item, point in points) + ".")
    total = sum(point for _, point in points)
    additive = (not _NOT_ADDITIVE.search(metric) and not _NOT_ADDITIVE_VI.search(metric_vi) and not rate
                and all(point >= 0 for _, point in points) and total > 0)
    thin = thin_tail([point for _, point in points]) if trend and additive else 0
    kept = points[: len(points) - thin] if thin else points  # T53e: trend keys read the full periods only
    top = max(kept, key=lambda point: point[1])
    low = min(kept, key=lambda point: point[1])
    if trend:
        (first_label, first), (last_label, last) = kept[0], kept[-1]
        change = last - first
        word = "tăng" if change >= 0 else "giảm"
        if rate:
            lines.append(f"{metric} từ {fmt(first)}% ({_label(first_label)}) đến {fmt(last)}% ({_label(last_label)}), "
                         f"{word} {fmt(abs(change))} điểm phần trăm.")
        else:
            text = (f"{metric} từ {fmt(first)} ({_label(first_label)}) đến {fmt(last)} ({_label(last_label)}), "
                    f"{word} {fmt(abs(change))}")
            lines.append(text + (f" ({pct(abs(change) / abs(first) * 100)}%)." if first else "."))
        lines.append(f"Cao nhất ở {_label(top[0])} với {fmt(top[1])}; thấp nhất ở {_label(low[0])} với {fmt(low[1])}.")
    else:
        lines.append(f"Cao nhất: {_label(top[0])} với {metric} = {fmt(top[1])}.")
        lines.append(f"Thấp nhất: {_label(low[0])} với {metric} = {fmt(low[1])}.")
    if additive:
        lines.append(f"Tổng {metric}: {fmt(total)}.")
        if not trend:  # a month's share of the period total answers nothing a trend question asks
            lines.append(f"{_label(top[0])} chiếm {pct(top[1] / total * 100)}% tổng.")
            if len(points) > 3:
                head = sum(sorted((point for _, point in points), reverse=True)[:3])
                lines.append(f"3 mục cao nhất chiếm {pct(head / total * 100)}% tổng.")
    comparison = shape == "comparison" and len(labels) == 1 and 2 <= len(points) <= 3
    if comparison:  # 2-3 groups read in the order given, even when their labels look like years
        named, extra = _comparison_named(points, additive, rate, suffix), _COMPARISON_LINES
    elif trend:
        named, extra = _trend_named(points, thin, rate, suffix), _TREND_LINES
    else:
        direction = _direction(question, points)
        named, extra = _grouped_named(points, additive, total, direction, rate, suffix), _GROUPED_LINES
        if direction == "thap_nhat" and "chieu" in named:
            lines.insert(1, named["chieu"].text)
    for key in extra:
        fact = named.get(key)
        if fact is not None and fact.text not in lines:
            lines.append(fact.text)
    if don_vi:
        named["don_vi"] = NamedFact("don_vi", don_vi, f"Đơn vị: {don_vi}.")
    return Facts(lines[:MAX_FACTS], values, named, metric, metric_vi, shape, rate, don_vi)


_GROUPED_LINES = ("lan_1_2", "hon_1_2_pt", "lan_1_tb", "so_muc_80", "ty_trong_duoi_1", "chenh_lech", "tb_muc",
                  "trung_vi", "muc_do_tap_trung", "khoang_cach_1_2")
_TREND_LINES = ("ty_le_ky_truoc", "chenh_diem_pt_ky_truoc", "ty_le_cung_ky", "chenh_diem_pt_cung_ky",
                "ky_cuoi_bat_thuong", "so_ky_tang", "tb_ky", "ky_tang_manh", "ky_giam_manh", "xu_huong")
_COMPARISON_LINES = ("ty_le_thay_doi", "chenh_diem_pt", "chenh_lech", "lan_lon_nho", "hon_lon_nho_pt")
_SHARE_COLUMN = re.compile(r"^(so|tong)_", re.IGNORECASE)
_YEAR_MONTH = re.compile(r"^(\d{4})-(\d{2})$")


def _metric_vi(plan: AnalysisPlan | None) -> str:
    return plan.metrics[0].strip() if plan is not None and len(plan.metrics) == 1 else ""


class _Named(dict):
    def put(self, key: str, value: float | str, text: str) -> None:
        digits = 1 if is_pct_key(key) else 2  # shares and rates read with one decimal, ratios with two
        self[key] = NamedFact(key, round(value, digits) if isinstance(value, float) else value, text)


def _single_named(row: list[Any], names: list[str], shown: list[int], don_vi: str = "") -> dict[str, NamedFact]:
    named = _Named()
    for i in shown:
        unit = "%" if _RATE_STRONG.search(names[i]) else (f" {don_vi}" if don_vi and len(shown) == 1 else "")
        named.put(f"gia_tri_{names[i]}", float(row[i]), f"{names[i]}: {fmt(float(row[i]))}{unit}.")
    if len(shown) == 2:
        first, second = float(row[shown[0]]), float(row[shown[1]])
        if (_SHARE_COLUMN.match(names[shown[0]]) and _SHARE_COLUMN.match(names[shown[1]])
                and 0 <= first <= second and second != 0):
            named.put("ty_le_hai_cot", first / second * 100,
                      f"{names[shown[0]]} chiếm {pct(first / second * 100)}% {names[shown[1]]}.")
    return dict(named)


def _multiple(named: _Named, key: str, big_label: str, big: float, small_label: str, small: float, more_key: str,
              show: Any) -> None:
    """`big` over `small` (both > 0): 'gấp r lần' from 1,2 up, else the percent by which it is higher."""
    if small <= 0 or big < small:
        return
    ratio = big / small
    if ratio >= MIN_MULTIPLE:
        named.put(key, ratio, f"{big_label} gấp {fmt(round(ratio, 2))} lần {small_label} ({show(small)}).")
    elif big > small:
        more = (big - small) / small * 100
        named.put(more_key, more, f"{big_label} cao hơn {small_label} {pct(more)}% ({show(small)}).")


def _comparison_named(points: list[tuple[str, float]], additive: bool = False, rate: bool = False,
                      suffix: str = "") -> dict[str, NamedFact]:
    """2-3 groups, read in the order the result gives them (never re-sorted)."""
    named = _Named()

    def show(number: float) -> str:
        return fmt(number) + suffix

    first_label, first = period_label(_label(points[0][0])), points[0][1]
    second_label, second = period_label(_label(points[1][0])), points[1][1]
    named.put("muc_1", first_label, f"Mục thứ nhất: {first_label}.")
    named.put("gia_tri_1", first, f"{first_label}: {show(first)}.")
    named.put("muc_2", second_label, f"Mục thứ hai: {second_label}.")
    named.put("gia_tri_2", second, f"{second_label}: {show(second)}.")
    diff = second - first
    named.put("chenh_lech", diff, f"Chênh lệch tuyệt đối giữa {second_label} và {first_label} là {fmt(abs(diff))}.")
    word = "tăng" if diff >= 0 else "giảm"
    if rate:  # a rate moves in percentage points, never as a relative percent
        named.put("chenh_diem_pt", diff,
                  f"{second_label} đạt {show(second)}, {word} {fmt(abs(diff))} điểm phần trăm so với {first_label} "
                  f"({show(first)}).")
        named.put("tang_giam", word, f"{second_label} {word} so với {first_label}.")
    elif first:
        change = diff / abs(first) * 100
        named.put("ty_le_thay_doi", change,
                  f"{second_label} đạt {show(second)}, {word} {pct(abs(change))}% so với {first_label} "
                  f"({show(first)}).")
        named.put("tang_giam", word, f"{second_label} {word} so với {first_label}.")
    if additive:
        big_label, big = max(((period_label(_label(label)), value) for label, value in points), key=lambda p: p[1])
        small_label, small = min(((period_label(_label(label)), value) for label, value in points), key=lambda p: p[1])
        named.put("muc_lon", big_label, f"Mục lớn nhất: {big_label}.")
        named.put("muc_nho", small_label, f"Mục nhỏ nhất: {small_label}.")
        _multiple(named, "lan_lon_nho", big_label, big, small_label, small, "hon_lon_nho_pt", show)
    return dict(named)


def _concentration(top_share: float, needed: int, count: int) -> str:
    if top_share >= 50:
        return "rất cao"
    if needed <= 0.3 * count:
        return "cao"
    if top_share < 1.5 * (100 / count):
        return "phân tán"
    return "vừa"


def _gap_label(big: float, small: float) -> str | None:
    if small < 0 or big < small or big == 0:
        return None
    if small == 0 or big / small >= 2:
        return "rất xa"
    return "rõ" if big / small >= MIN_MULTIPLE else "sát nhau"


def _grouped_named(points: list[tuple[str, float]], additive: bool, total: float, direction: str = "cao_nhat",
                   rate: bool = False, suffix: str = "") -> dict[str, NamedFact]:
    named = _Named()
    lowest_first = direction == "thap_nhat"
    ranked = sorted(points, key=lambda point: point[1], reverse=not lowest_first)  # item 1 = the one asked about
    descending = ranked[::-1] if lowest_first else ranked
    count = len(ranked)
    word = "thấp" if lowest_first else "cao"

    def show(number: float) -> str:
        return fmt(number) + suffix

    if count >= 2:
        first_name = _label(ranked[0][0])
        named.put("chieu", direction, f"Câu hỏi hỏi các mục {word} nhất; {first_name} là mục {word} nhất.")
    named.put("so_muc", float(count), f"Có {fmt(count)} mục.")
    if additive:
        named.put("tong", total, f"Tổng cộng {fmt(total)}.")
    for index in range(min(count, 2)):
        label, value = _label(ranked[index][0]), ranked[index][1]
        named.put(f"muc_{index + 1}", label, f"Mục xếp thứ {index + 1}: {label}.")
        named.put(f"gia_tri_{index + 1}", value, f"{label}: {show(value)}.")
    for index in (3, 4):
        if count > index:
            label = _label(ranked[index][0])
            named.put(f"muc_{index + 1}", label, f"Mục xếp thứ {index + 1}: {label}.")
    if count >= 2:
        top_label, top = _label(ranked[0][0]), ranked[0][1]
        low_label, low = _label(ranked[-1][0]), ranked[-1][1]
        second_label, second = _label(ranked[1][0]), ranked[1][1]
        extreme = "cao" if lowest_first else "thấp"
        named.put("muc_cuoi", low_label, f"Mục {extreme} nhất: {low_label}.")
        named.put("gia_tri_cuoi", low, f"{low_label}: {show(low)}.")
        if additive:
            named.put("ty_trong_1", top / total * 100, f"{top_label} chiếm {pct(top / total * 100)}% tổng.")
            named.put("ty_trong_2", second / total * 100, f"{second_label} chiếm {pct(second / total * 100)}% tổng.")
            named.put("ty_trong_con_lai", 100 - top / total * 100,
                      f"Các mục còn lại chiếm {pct(100 - top / total * 100)}% tổng.")
            named.put("so_muc_con_lai", float(count - 1), f"Còn lại {fmt(count - 1)} mục.")
            if count > 3:
                head = sum(value for _, value in ranked[:3])
                named.put("ty_trong_top3", head / total * 100, f"3 mục đầu chiếm {pct(head / total * 100)}% tổng.")
            big_first = ranked[1] if lowest_first else ranked[0]
            small_first = ranked[0] if lowest_first else ranked[1]
            _multiple(named, "lan_1_2", _label(big_first[0]), big_first[1], _label(small_first[0]), small_first[1],
                      "hon_1_2_pt", show)
            mean_all = total / count
            if not lowest_first and count >= MIN_ITEMS_FOR_MEAN and mean_all > 0 and top / mean_all >= MIN_MULTIPLE:
                named.put("lan_1_tb", top / mean_all,
                          f"{top_label} gấp {fmt(round(top / mean_all, 2))} lần mức trung bình các mục.")
            big_end, small_end = (ranked[-1], ranked[0]) if lowest_first else (ranked[0], ranked[-1])
            if small_end[1] > 0 and MIN_MULTIPLE <= big_end[1] / small_end[1] <= MAX_LAN_1_CUOI:
                named.put("lan_1_cuoi", big_end[1] / small_end[1],
                          f"{_label(big_end[0])} gấp {fmt(round(big_end[1] / small_end[1], 2))} lần "
                          f"{_label(small_end[0])}.")
        highest, lowest = max(value for _, value in ranked), min(value for _, value in ranked)
        mean = sum(value for _, value in ranked) / count
        if "lan_1_2" not in named:  # T53g: the multiple already says it
            named.put("chenh_1_2", abs(top - second),
                      f"Chênh lệch giữa {top_label} và {second_label} là {fmt(abs(top - second))}.")
        named.put("chenh_lech", highest - lowest, f"Chênh lệch giữa cao nhất và thấp nhất là {fmt(highest - lowest)}.")
        named.put("tb_muc", mean, f"Trung bình các mục: {show(round(mean, 2))}.")
        median = statistics.median(value for _, value in ranked)
        named.put("trung_vi", median, f"Trung vị các mục: {show(round(median, 2))}.")
        if highest and not rate and (highest - lowest) / highest * 100 < MAX_GAP_PERCENT:
            named.put("ty_le_chenh", (highest - lowest) / highest * 100,
                      f"Mục thấp nhất kém mục cao nhất {pct((highest - lowest) / highest * 100)}%.")
        label = _gap_label(max(top, second), min(top, second))
        if label is not None:
            named.put("khoang_cach_1_2", label, f"Khoảng cách giữa {top_label} và {second_label}: {label}.")
    needed = count
    if additive and count >= 4:
        running = 0.0
        for index, (_, value) in enumerate(descending, start=1):
            running += value
            if running >= 0.8 * total:
                needed = index
                break
        level = _concentration(descending[0][1] / total * 100, needed, count)
        named.put("muc_do_tap_trung", level, f"Mức độ tập trung của {fmt(count)} mục: {level}.")
    if additive and count >= 5:
        named.put("so_muc_80", float(needed), f"{fmt(needed)} trong {fmt(count)} mục đã chiếm 80% tổng.")
    if additive and count >= 8:
        small = [value for _, value in ranked if value / total < 0.01]
        if small:
            share = sum(small) / total * 100
            named.put("so_muc_duoi_1", float(len(small)), f"{fmt(len(small))} mục mỗi mục dưới 1% tổng.")
            named.put("ty_trong_duoi_1", share,
                      f"{fmt(len(small))} mục nhỏ (mỗi mục dưới 1%) cộng lại chiếm {pct(share)}% tổng.")
    return dict(named)  # `chieu` was put first, so it leads the pack


def _xu_huong(values: list[float], rate: bool) -> str:
    """'tăng', 'giảm', 'đi ngang' or 'biến động' over the full periods."""
    count = len(values)
    steps = [values[i] - values[i - 1] for i in range(1, count)]
    ups, downs = sum(1 for step in steps if step > 0), sum(1 for step in steps if step < 0)
    mean = sum(values) / count
    if count >= 4 and abs(ups - downs) <= 1 and mean > 0 and max(values) - min(values) >= 0.3 * mean:
        return "biến động"
    first, last = values[0], values[-1]
    moved = abs(last - first) >= 1 if rate else (abs(last - first) >= 0.1 * abs(first) if first else last != first)
    if moved:
        return "tăng" if last > first else "giảm"
    return "đi ngang"


def _trend_named(points: list[tuple[str, float]], thin: int = 0, rate: bool = False,
                 suffix: str = "") -> dict[str, NamedFact]:
    """Trend keys of the full periods; the `thin` last periods (almost empty) are named apart in `ky_thieu`."""
    full = points[: len(points) - thin] if thin else points
    if len(full) < 2:
        return {}
    named = _Named()
    raw = [_label(label) for label, _ in full]
    labels = [period_label(text) for text in raw]
    values = [value for _, value in full]

    def show(number: float) -> str:
        return fmt(number) + suffix

    first_label, first, last_label, last = labels[0], values[0], labels[-1], values[-1]
    named.put("ky_dau", first_label, f"Kỳ đầu: {first_label}.")
    named.put("gia_tri_dau", first, f"{first_label}: {show(first)}.")
    named.put("ky_cuoi", last_label, f"Kỳ cuối: {last_label}.")
    named.put("gia_tri_cuoi", last, f"{last_label}: {show(last)}.")
    if rate:
        diff = last - first
        named.put("chenh_diem_pt", diff, f"Từ {first_label} đến {last_label} {'tăng' if diff >= 0 else 'giảm'} "
                                         f"{fmt(abs(diff))} điểm phần trăm.")
    elif first:
        change = (last - first) / abs(first) * 100
        named.put("ty_le_thay_doi", change,
                  f"Từ {first_label} đến {last_label} {'tăng' if change >= 0 else 'giảm'} {pct(abs(change))}%.")
    peak = max(range(len(values)), key=lambda i: values[i])
    trough = min(range(len(values)), key=lambda i: values[i])
    named.put("ky_dinh", labels[peak], f"Cao nhất ở {labels[peak]}.")
    named.put("gia_tri_dinh", values[peak], f"{labels[peak]}: {show(values[peak])}.")
    named.put("ky_day", labels[trough], f"Thấp nhất ở {labels[trough]}.")
    named.put("gia_tri_day", values[trough], f"{labels[trough]}: {show(values[trough])}.")
    mean = sum(values) / len(values)
    named.put("tb_ky", mean, f"Trung bình mỗi kỳ: {show(round(mean, 2))}.")
    steps = [values[i] - values[i - 1] for i in range(1, len(values))]
    ups, downs = sum(1 for step in steps if step > 0), sum(1 for step in steps if step < 0)
    text = f"Có {fmt(ups)} kỳ tăng và {fmt(downs)} kỳ giảm so với kỳ liền trước."
    named.put("so_ky_tang", float(ups), text)
    named.put("so_ky_giam", float(downs), text)
    previous_label, previous = labels[-2], values[-2]
    named.put("ky_truoc", previous_label, f"Kỳ liền trước: {previous_label}.")
    unit = " điểm phần trăm" if rate else ""
    if rate:
        diff = last - previous
        word = "tăng" if diff >= 0 else "giảm"
        named.put("chenh_diem_pt_ky_truoc", diff,
                  f"{last_label} {word} {fmt(abs(diff))} điểm phần trăm so với {previous_label}.")
        named.put("tang_giam_ky_truoc", word, f"{last_label} {word} so với {previous_label}.")
    elif previous:
        change = (last - previous) / abs(previous) * 100
        word = "tăng" if change >= 0 else "giảm"
        named.put("ty_le_ky_truoc", change, f"{last_label} {word} {pct(abs(change))}% so với {previous_label}.")
        named.put("tang_giam_ky_truoc", word, f"{last_label} {word} so với {previous_label}.")
    up = max(range(len(steps)), key=lambda i: steps[i])
    if steps[up] > 0:
        named.put("ky_tang_manh", labels[up + 1], f"Tăng mạnh nhất ở {labels[up + 1]}.")
        named.put("muc_tang_manh", steps[up], f"Tăng mạnh nhất ở {labels[up + 1]}, thêm {fmt(steps[up])}{unit}.")
    down = min(range(len(steps)), key=lambda i: steps[i])
    if steps[down] < 0:
        named.put("ky_giam_manh", labels[down + 1], f"Giảm mạnh nhất ở {labels[down + 1]}.")
        named.put("muc_giam_manh", abs(steps[down]),
                  f"Giảm mạnh nhất ở {labels[down + 1]}, bớt {fmt(abs(steps[down]))}{unit}.")
    match = _YEAR_MONTH.match(raw[-1])
    if match:
        year_ago = f"{int(match.group(1)) - 1:04d}-{match.group(2)}"
        before = values[raw.index(year_ago)] if year_ago in raw else 0.0
        ago_label = period_label(year_ago)
        if before and rate:
            diff = last - before
            word = "tăng" if diff >= 0 else "giảm"
            named.put("chenh_diem_pt_cung_ky", diff,
                      f"{last_label} {word} {fmt(abs(diff))} điểm phần trăm so với cùng kỳ năm trước ({ago_label}).")
            named.put("tang_giam_cung_ky", word, f"{last_label} {word} so với {ago_label}.")
        elif before:
            change = (last - before) / abs(before) * 100
            word = "tăng" if change >= 0 else "giảm"
            named.put("ty_le_cung_ky", change,
                      f"{last_label} {word} {pct(abs(change))}% so với cùng kỳ năm trước ({ago_label}).")
            named.put("tang_giam_cung_ky", word, f"{last_label} {word} so với {ago_label}.")
    trend_word = _xu_huong(values, rate)
    named.put("xu_huong", trend_word, f"Xu hướng chung của các kỳ đầy đủ: {trend_word}.")
    if thin:
        thin_labels = ", ".join(period_label(_label(label)) for label, _ in points[len(full):])
        warning = (f"{thin_labels} có số liệu rất thấp ({fmt(thin)} kỳ cuối), nhiều khả năng dữ liệu chưa đủ "
                   "nên không đưa vào so sánh.")
        named.put("ky_thieu", thin_labels, warning)
        named.put("so_ky_thieu", float(thin), warning)
        named.put("ky_cuoi_bat_thuong", 1.0, warning)
        median = statistics.median(values)
        if median > 0:
            named.put("ty_le_ky_cuoi_trung_vi", points[len(full)][1] / median * 100, warning)
    return dict(named)


def _close(number: float, other: float) -> bool:
    return abs(number - other) <= max(RELATIVE_TOLERANCE * abs(other), ABSOLUTE_TOLERANCE)


def _allowed_numbers(facts: Facts, question: str) -> list[float]:
    allowed = parse_numbers(" ".join(facts.lines)) + parse_numbers(question)
    for fact in facts.named.values():
        if isinstance(fact.value, int | float):
            allowed += [float(fact.value), abs(float(fact.value))]
        else:
            allowed += parse_numbers(fact.value)  # a period name such as "tháng 9/2018"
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


def _meaning(description: str) -> str:
    """The Vietnamese meaning of a column without the "(tri thức chung)" mark, cut to COLUMN_MEANING_CHARS."""
    text = description.strip()
    if text.endswith(GENERAL_MARK):
        text = text[: -len(GENERAL_MARK)].strip()
    if not has_meaning(text):
        return ""
    return text if len(text) <= COLUMN_MEANING_CHARS else text[: COLUMN_MEANING_CHARS - 1].rstrip() + "…"


def _column_text(column: Any) -> str:
    meaning = _meaning(column.description_vi)
    return f"{column.name} ({meaning})" if meaning else column.name


def _tables(schema: SchemaContext) -> str:
    """One line per table: its name and meaning, then `column (meaning)` for up to MAX_TABLE_COLUMNS columns."""
    lines = []
    for table in schema.tables:
        title = table.name
        about = _meaning(table.description_vi)
        if about:
            title += f" — {about}"
        lines.append(f"- {title}: {', '.join(_column_text(column) for column in table.columns[:MAX_TABLE_COLUMNS])}")
    return "\n".join(lines)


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
            shown = pct(fact.value) if is_pct_key(fact.key) else fmt(fact.value)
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


# ---------------------------------------------------------------------------------------------------------------
# T53g: a hypothesis must be checkable with the data, and must not be copied from a sample card.

# Words for things the tables cannot show; a hypothesis that names one is dropped unless the schema has such a column.
_EXTERNAL_BASE = ("khuyến mãi", "chính sách", "chiến lược", "marketing", "quảng cáo", "đối thủ", "cạnh tranh",
                  "thời tiết", "kinh tế", "dịch bệnh", "tâm lý")
EXTERNAL_FACTORS = tuple(dict.fromkeys((*_EXTERNAL_BASE, *(fold(word) for word in _EXTERNAL_BASE))))
STOPWORDS = frozenset(
    "các của những một và là có thể nhiều khả năng được trong với cho này đó khi thì mà hay hoặc cũng vẫn đã sẽ đang "
    "hơn nhất rất bởi vì do nên như theo từ đến tại ở không chưa còn lại ra vào lên xuống trên dưới giữa sau trước "
    "bao nhiêu nào gì sao thế đâu ai mỗi từng mọi tất cả phải cần nếu vậy song nhưng tuy nên nhờ bị".split())
_WORD = re.compile(r"\w+")
_BLANK = re.compile(r"\{[^{}]*\}")
_YES_NO = re.compile(r"(?<!\w)có\b[^?]*\bkhông\s*\??\s*$|(?<!\w)có thể nào(?!\w)", re.IGNORECASE)


def _plain(text: str) -> str:
    """Folded text with underscores as spaces, so `khuyen_mai` and "khuyến mãi" read the same."""
    return re.sub(r"[_\s]+", " ", fold(text))


def schema_vocabulary(schema: SchemaContext) -> str:
    """Names and Vietnamese meanings of the tables and columns, folded: what a hypothesis may talk about."""
    words: list[str] = []
    for table in schema.tables:
        words += [table.name, table.description_vi]
        for column in table.columns:
            words += [column.name, column.description_vi]
    return _plain(" ".join(words))


def external_factors(text: str, vocabulary: str) -> list[str]:
    """The EXTERNAL_FACTORS words (folded) in `text` that the schema vocabulary does not have."""
    plain = _plain(text)
    found: list[str] = []
    for word in EXTERNAL_FACTORS:
        key = _plain(word)
        if (key not in found and key not in vocabulary
                and re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", plain)):
            found.append(key)
    return found


def hypothesis_words(text: str) -> set[str]:
    """Content words (3 letters or more, no stop word) of a sentence, blanks `{key}` left out."""
    return {word for word in _WORD.findall(_BLANK.sub(" ", text).lower()) if len(word) >= 3 and word not in STOPWORDS}


def hypothesis_overlap(first: str, second: str) -> float:
    """Jaccard overlap of the content words of two hypotheses."""
    one, two = hypothesis_words(first), hypothesis_words(second)
    return len(one & two) / len(one | two) if one and two else 0.0


def copies_a_card(hypothesis: str, cards: list[StyleCard]) -> bool:
    return any(card.gia_thuyet and hypothesis_overlap(hypothesis, card.gia_thuyet) >= HYPOTHESIS_COPY
               for card in cards)


def is_yes_no(question: str) -> bool:
    """'… có … không?' and 'có thể nào …': a question that can be answered with yes or no."""
    return bool(_YES_NO.search(question.strip()))


def _settle(parts: dict[str, Any], written: str, questions: list[str], vocabulary: str, cards: list[StyleCard],
            dropped: int) -> tuple[dict[str, Any], list[str], int]:
    """Drops a hypothesis that names a factor outside the data or copies a sample card (the questions stay);
    when the model's hypothesis (`written`) is gone for any reason, a yes/no first question moves to the end."""
    hypothesis = parts["gia_thuyet"]
    if hypothesis:
        outside = external_factors(" ".join([hypothesis, *questions[:1]]), vocabulary)
        if outside or copies_a_card(hypothesis, cards):
            parts, dropped = {**parts, "gia_thuyet": ""}, dropped + 1
    if written.strip() and not parts["gia_thuyet"] and questions and is_yes_no(questions[0]):
        questions = [*questions[1:], questions[0]]
    return parts, questions, dropped


def write_insight_v2(llm: LLMClient, question: str, facts: Facts, schema: SchemaContext, names: str = "",
                     methods: list[KnowledgeItem] | None = None, cards: list[StyleCard] | None = None) -> Insight:
    """One call for the analyst's parts, a number check per sentence, and at most one rewrite of a bad conclusion."""
    from viqa.insight_fallback import fallback_text  # late import: that module needs this one's formatters

    fallback_parts = fallback_text(facts, facts.shape)
    fallback = compose_text(fallback_parts) or " ".join(facts.lines[:FALLBACK_FACTS])
    guide = "\n".join(f"- {item.prompt_line()}" for item in methods or []) or "- (không có)"
    vocabulary = schema_vocabulary(schema)
    system = prompts.render("insight_v2", facts=keyed_facts(facts, names), tables=_tables(schema), methods=guide,
                            cards=style_cards_block(cards or []))
    messages = [{"role": "system", "content": system}, {"role": "user", "content": question}]
    try:
        output, usage = llm.complete(messages, InsightOutputV2)
    except LLMError as error:
        return Insight(fallback, "facts", [], error.usage, f"Không viết được nhận xét: {error}", fallback_parts)
    questions = [item.strip() for item in output.next_questions if item.strip()][:MAX_NEXT_QUESTIONS]
    parts, dropped = _check_parts(output, facts, question)
    parts, questions, dropped = _settle(parts, output.gia_thuyet, questions, vocabulary, cards or [], dropped)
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
        parts, questions, dropped = _settle(parts, second.gia_thuyet, questions, vocabulary, cards or [], dropped)
        source = "llm_retry"
        if not parts["ket_luan"] or not numbers_supported(parts["ket_luan"], facts, question):
            return Insight(fallback, "facts", questions, usage, None, fallback_parts)
    return Insight(compose_text(parts), source, questions, usage, None, parts, dropped)
