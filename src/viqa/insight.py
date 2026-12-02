"""Insight with numbers (T17b, merges T08).

The facts are computed here from the result; the model only rewords them and proposes next questions. Every number
in the model's text must match a fact (or the question), otherwise the facts themselves are shown.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from viqa import prompts
from viqa.contracts import AnalysisPlan, ExecutionResult, InsightOutput, InsightOutputV2, SchemaContext, Usage
from viqa.kinds import column_kind
from viqa.knowledge.fields import GENERAL_MARK, has_meaning
from viqa.knowledge.model import KnowledgeItem
from viqa.knowledge.search import fold
from viqa.knowledge.styles import StyleCard, style_cards_block
from viqa.llm import LLMClient, LLMError
from viqa.metricname import display_name

MAX_FACTS = 14
MAX_LAN_1_CUOI = 20  # T53g: a first-over-last multiple above this is a lopsided result, not a useful figure
MIN_ITEMS_FOR_MEAN = 4  # T53g: "gấp … lần mức trung bình" needs at least this many items
MAX_GAP_PERCENT = 95  # T53g: "kém … %" from here up is just "almost nothing"
COLUMN_MEANING_CHARS = 50
MAX_TABLE_COLUMNS = 15
HYPOTHESIS_COPY = 0.6  # T53g: Jaccard overlap with a sample card's hypothesis from which it counts as a copy
MAX_LISTED = 10  # results this small list every item's value, so the model copies instead of guessing
MAX_SINGLE_VALUES = 4
MAX_SINGLE_LABELS = 2  # T61: label columns told for a one-row result
MAX_NEXT_QUESTIONS = 3
FALLBACK_FACTS = 3
MAX_CATEGORY_ROWS = 31
LABEL_CHARS = 60
RELATIVE_TOLERANCE = 0.005
ABSOLUTE_TOLERANCE = 0.01
# Columns whose values must not be summed or shared out (averages, rates, percentages).
_NOT_ADDITIVE = re.compile(r"trung_?binh|\btb\b|ty_?le|phan_?tram|pct|percent|ratio|rate|avg|mean|%|_tb$|^tb_"
                           r"|average|median|binh_?quan|trung_?vi|(?<![a-z])per_|_per(?![a-z])", re.IGNORECASE)  # T55b
_NOT_ADDITIVE_VI = re.compile(r"trung bình|trung vị|bình quân|trên mỗi|tỷ lệ|tỉ lệ|phần trăm|%", re.IGNORECASE)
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
    raw_numbers: list[float] = field(default_factory=list)  # T55b: values before a 0-1 rate became a percent
    raw_values: dict[str, float] = field(default_factory=dict)  # T55b: label -> the value before the change of scale
    columns: list[str] = field(default_factory=list)  # T55b: result columns (a raw name in the text is a leak)
    items: set[str] = field(default_factory=set)  # T55b: item names of the result, lowercased (allowed as data)
    danh_sach: list[str] = field(default_factory=list)  # T55b: every item name in the order given (<= MAX_LISTED)
    asked_n: int = 0  # T55b: the number of items the question asks for (0 when it names none)
    truncated: bool = False  # T55b: the list is cut (LIMIT or the asked count): no total, no share of a total
    no_names: bool = False  # T55b: ranking/list result without an item-name column
    count_like: bool = False  # T55f: the display name said rate but the values are counts
    count_cells: list[float] = field(default_factory=list)  # T55f: whole numbers above 100 of the result (counts)
    ask_list: bool = False  # T55b2: the question asks for the items ("những … nào", or a count): list them all
    label_prefix: str = ""  # T56h: numeric item labels read "giờ 5": the dimension's name put before the number
    label_numbers: list[float] = field(default_factory=list)  # T56h: the numeric labels (allowed in the text)
    sql: str = ""  # T56i: the SQL of the result (an alias is traced to its source column for the reader's wording)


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


_FOUR_DIGITS = re.compile(r"^\d{4}$")


def label_prefix(rows: list[list[Any]], index: int, column: str, meanings: dict[str, str],
                 plan: AnalysisPlan | None) -> str:
    """T56h: the words put before a numeric item label ("giờ" in "giờ 5"): the plan's only dimension, else the
    catalog meaning of the column (each cut to 3 words, no bracket). Empty (the label stays a bare number) for
    years, which read as "năm 2015" already, and when the dimension has no name to put there."""
    if all(_FOUR_DIGITS.match(_compact(row[index])) for row in rows):
        return ""
    candidates = [plan.dimensions[0] if plan is not None and len(plan.dimensions) == 1 else "",
                  meanings.get(column, "")]
    for candidate in candidates:
        words = clean_metric_name(re.sub(r"\([^)]*\)", " ", candidate)).split()
        if words and "_" not in "".join(words):
            return " ".join(words[:3]).lower()
    return ""


_TIME_NAME = re.compile(r"year|month|quarter|date|period|week|năm|tháng|quý|ngày|kỳ|tuần", re.IGNORECASE)


def _time_axis(rows: list[list[Any]], nums: list[int], names: list[str], meanings: dict[str, str],
               shape: str) -> int | None:
    """T56i: the numeric column that is the time axis of a series: whole, distinct years (1900-2100) or months (1-12)
    in a trend, or when the column's name or catalog meaning says time. None when no column is one."""
    for index in nums:
        values = [row[index] for row in rows]
        if any(not isinstance(value, int | float) or isinstance(value, bool) or not float(value).is_integer()
               for value in values) or len(set(values)) != len(values):
            continue
        years = all(1900 <= value <= 2100 for value in values)
        months = all(1 <= value <= 12 for value in values)
        named = bool(_TIME_NAME.search(f"{names[index]} {meanings.get(names[index], '')}"))
        if (years or months) and (shape == "trend" or named):
            return index
    return None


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
    return key.startswith(("ty_", "hon_", "kem_"))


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


# ---------------------------------------------------------------------------------------------------------------
# T55b: scale of a rate, the name of a metric, a cut list, 0/1 codes.

_RATE_NAME = re.compile(r"rate|ratio|conversion|share", re.IGNORECASE)
_PERCENT_NAME = re.compile(r"pct|percent", re.IGNORECASE)
_SQL_EXPR = re.compile(r"\b(?:count|sum|avg|min|max|round|cast)\s*\(", re.IGNORECASE)
_LIMIT = re.compile(r"\blimit\s+\d+", re.IGNORECASE)
_NUMBER_WORDS = {"một": 1, "hai": 2, "ba": 3, "bốn": 4, "năm": 5, "sáu": 6, "bảy": 7, "tám": 8, "chín": 9, "mười": 10}
_ASKED = re.compile(
    r"\btop\s*(\d+)\b|(?<![\w/-])(\d+|" + "|".join(_NUMBER_WORDS) + r")\s+[^?,.;\d]{2,40}?\bnào\b", re.IGNORECASE)
_YES_CODES = {"1", "1.0", "true"}
_NO_CODES = {"0", "0.0", "false"}


def asked_count(question: str) -> int:
    """How many items the question asks for ('top 5', 'mười hãng nào'); 0 when it names no number."""
    match = _ASKED.search(question)
    if match is None:
        return 0
    word = (match.group(1) or match.group(2)).lower()
    return int(word) if word.isdigit() else _NUMBER_WORDS.get(word, 0)


def is_sql_expression(text: str) -> bool:
    """A display name that is really SQL: `COUNT(*)`, `AVG(age)`, `a = b`."""
    return bool(_SQL_EXPR.search(text) or re.search(r"\w\(|\(\s*\*\s*\)|\w\s*=\s*\w", text))


def metric_label(name: str, metric_vi: str = "") -> str:
    """The column name for facts and the model; an expression such as `count(number)` is never shown."""
    return name if not is_sql_expression(name) else (metric_vi if metric_vi and not is_sql_expression(metric_vi)
                                                     else "giá trị")


def scales_to_percent(metric: str, metric_vi: str, values: list[float]) -> bool:
    """A rate written in 0-1 (every value in [0, 1], some strictly inside) that has to be read as a percent."""
    if _PERCENT_NAME.search(metric) or not values or any(not 0 <= value <= 1 for value in values):
        return False
    if not any(0 < value < 1 for value in values):
        return False
    return bool(_is_rate(metric, metric_vi, values) or _RATE_NAME.search(metric))


def _not_a_rate(metric: str, metric_vi: str, values: list[float]) -> bool:
    """The display name says rate but the column does not, and the values are counts (> 100, or whole numbers > 1)."""
    if _RATE_STRONG.search(metric) or _RATE_WEAK.search(metric) or not _RATE_STRONG.search(metric_vi):
        return False
    whole = all(float(value).is_integer() and value > 1 for value in values) and "%" not in metric_vi
    return max(values) > 100 or whole


def _limited(sql: str, question: str, row_count: int) -> tuple[bool, int]:
    """(the list is cut, the number of items asked): LIMIT in the SQL, or as many rows as the question asks for."""
    asked = asked_count(question)
    return bool(_LIMIT.search(sql) or (asked and row_count == asked)), asked


_ASK_LIST = re.compile(r"(?<!\w)(?:nhung|cac)\s[^?]{0,60}?(?<!\w)nao(?!\w)")  # on the folded question


def column_meanings(schema: SchemaContext | None) -> dict[str, str]:
    """Column name -> short Vietnamese meaning from the catalog (the first table that has the column wins)."""
    found: dict[str, str] = {}
    for table in schema.tables if schema is not None else []:
        for column in table.columns:
            if column.name not in found and (meaning := _meaning(column.description_vi)):
                found[column.name] = meaning
    return found


def _decode_codes(rows: list[list[Any]], index: int, meaning: str) -> dict[Any, str]:
    """{cell: 'Có (meaning)' / 'Không (meaning)'} when the column holds only 0/1 or true/false, else {}."""
    cells = {row[index] for row in rows if row[index] is not None}
    keys = {str(cell).lower() for cell in cells}
    if not keys or not keys <= (_YES_CODES | _NO_CODES) or isinstance(next(iter(cells)), str) and not keys <= {
            "true", "false"}:
        return {}
    suffix = f" ({meaning})" if meaning else ""
    return {cell: ("Có" if str(cell).lower() in _YES_CODES else "Không") + suffix for cell in cells}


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


def _cells(rows: list[list[Any]], extra: list[str]) -> set[str]:
    """Text cells of the result, lowercased, plus `extra`: names that are data, not column leaks."""
    found = {str(cell).lower() for row in rows for cell in row if isinstance(cell, str)}
    return found | {item.lower() for item in extra}


NO_NAMES_LINE = "Kết quả không có tên mục, không được tự đặt tên."


def _without_names(rows: list[list[Any]], names: list[str], index: int, plan: AnalysisPlan | None) -> Facts:
    """T55b: a ranking/list result with numbers only: the facts say so, and the items stay unnamed."""
    values = [float(row[index]) for row in rows if row[index] is not None]
    metric_vi = _metric_vi(plan)
    shape = plan.answer_shape if plan is not None else "other"
    if not values:
        return Facts([f"Kết quả có {fmt(len(rows))} dòng."])
    listed = values[:MAX_LISTED]
    lines = [f"Kết quả có {fmt(len(rows))} dòng.", NO_NAMES_LINE,
             "Giá trị theo thứ tự: " + "; ".join(fmt(value) for value in listed) + "."]
    named = _Named()
    named.put("khong_ten_muc", "không có tên mục", NO_NAMES_LINE)
    named.put("so_dong", float(len(rows)), f"Có {fmt(len(rows))} dòng.")
    named.put("gia_tri_lon_nhat", max(values), f"Giá trị lớn nhất: {fmt(max(values))}.")
    named.put("gia_tri_nho_nhat", min(values), f"Giá trị nhỏ nhất: {fmt(min(values))}.")
    named.put("cac_gia_tri", "; ".join(fmt(value) for value in listed), lines[2])
    lines += [named["gia_tri_lon_nhat"].text, named["gia_tri_nho_nhat"].text]
    return Facts(lines, named=dict(named), metric=names[index], metric_vi=clean_metric_name(metric_vi), shape=shape,
                 columns=names,
                 items=_cells(rows, []), no_names=True)


_RATE_COLUMN = re.compile(r"rate|ratio|pct|percent|ty_?le|ti_?le|phan_?tram", re.IGNORECASE)
_PARENT_CTE = re.compile(r"^kq_\d+$", re.IGNORECASE)


def _words(text: str) -> list[str]:
    return fold(text).replace("_", " ").split()


def _carried_columns(sql: str) -> set[str]:
    """T69: output names of the final SELECT that are plain columns of a parent-result CTE (`kq_<n>`): context."""
    try:
        tree = parse_one(sql, read="duckdb")
    except SqlglotError:
        return set()
    if not isinstance(tree, exp.Select):
        return set()
    parents = {cte.alias.lower() for cte in tree.find_all(exp.CTE) if _PARENT_CTE.match(cte.alias or "")}
    if not parents:
        return set()
    source = tree.args.get("from_") or tree.args.get("from")
    joined = bool(tree.args.get("joins"))
    only = source.this.name.lower() if isinstance(getattr(source, "this", None), exp.Table) and not joined else ""
    carried: set[str] = set()
    for projection in tree.expressions:
        inner = projection.this if isinstance(projection, exp.Alias) else projection
        if isinstance(inner, exp.Column) and (inner.table.lower() in parents or not inner.table and only in parents):
            carried.add(projection.alias_or_name.lower())
    return carried


def pick_value_column(names: list[str], nums: list[int], plan: AnalysisPlan | None, sql: str = "") -> int:
    """T69: the numeric column the facts are about. In order: a column named like a plan metric; the only rate-like
    column when a metric is a rate; the first column a follow-up query computed itself (not carried from the parent
    result `kq_<n>`); else the first numeric column."""
    metrics = [m.split("=", 1)[0] for m in plan.metrics] if plan is not None else []
    wanted_all = [w for metric in metrics if (w := _words(clean_metric_name(metric)))]
    for exact in (True, False):  # an exact name anywhere beats a column that only contains the words
        for wanted in wanted_all:
            for i in nums:
                column = _words(names[i])
                if column == wanted if exact else set(wanted) <= set(column):
                    return i
    if any(_RATE_STRONG.search(m) or _PERCENT_NAME.search(m) for m in metrics):
        rated = [i for i in nums if _RATE_COLUMN.search(fold(names[i]))]
        if len(rated) == 1:
            return rated[0]
    if sql:
        carried = _carried_columns(sql)
        fresh = [i for i in nums if names[i].lower() not in carried]
        if carried and fresh and len(fresh) < len(nums):
            return fresh[0]
    return nums[0]


def compute_facts(result: ExecutionResult, plan: AnalysisPlan | None, question: str = "", sql: str = "",
                  meanings: dict[str, str] | None = None) -> Facts:
    """`sql` (LIMIT) and `meanings` (column -> Vietnamese meaning, for 0/1 codes) are optional: without them a cut
    list is told by the count in the question, and a 0/1 code takes the plan's dimension name."""
    rows, names = result.rows, list(result.columns)
    if not rows or not names:
        return Facts()
    kinds = [column_kind(dtype) for dtype in result.column_types]
    nums = [i for i, kind in enumerate(kinds) if kind == "num"]
    shape = plan.answer_shape if plan is not None else "other"
    if len(rows) == 1:
        shown = [i for i in nums if rows[0][i] is not None][:MAX_SINGLE_VALUES]
        metric_vi = _metric_vi(plan)
        scaled = {i for i in shown if scales_to_percent(names[i], metric_vi, [float(rows[0][i])])}
        raw = [float(rows[0][i]) for i in scaled]
        row = [float(cell) * 100 if i in scaled and cell is not None else cell for i, cell in enumerate(rows[0])]
        lines = [f"{metric_label(names[i], metric_vi)}: {fmt(round(float(row[i]), 6))}{'%' if i in scaled else ''}."
                 for i in shown]
        if scaled:
            lines.append("Giá trị gốc ở thang 0–1, đã đổi sang %.")
        don_vi = unit_name(metric_vi, names[shown[0]]) if len(shown) == 1 else ""
        named = _single_named(row, names, shown, don_vi, scaled, metric_vi)
        if don_vi:
            named["don_vi"] = NamedFact("don_vi", don_vi, f"Đơn vị: {don_vi}.")
        label_cols = [i for i, kind in enumerate(kinds) if kind in {"str", "bool", "time"}
                      and rows[0][i] is not None and _compact(rows[0][i]).strip()][:MAX_SINGLE_LABELS]
        label_lines, label_named = [], {}
        for rank, i in enumerate(label_cols):  # T61: the item the single row is about leads the facts
            text = _compact(rows[0][i]).strip()
            label_lines.append(f"{names[i]}: {text}.")
            key = "nhan" if rank == 0 else f"nhan_{rank + 1}"
            label_named[key] = NamedFact(key, text, f"{names[i]}: {text}.")
        lines = [*label_lines, *lines]
        named = {**label_named, **named}
        facts = Facts(lines, named=named, metric_vi=clean_metric_name(metric_vi), shape=shape, rate=bool(scaled),
                      don_vi=don_vi,
                      raw_numbers=raw, columns=names, items=_cells(rows, []))
        facts.count_cells = _count_cells(rows, shown)
        if label_cols and shown:  # label-number pairing check: "snacks: 52.584,59"
            label = _compact(rows[0][label_cols[0]]).strip()
            facts.values[label] = float(row[shown[0]])
            if shown[0] in scaled:
                facts.raw_values[label] = float(rows[0][shown[0]])
        return facts
    labels = [i for i, kind in enumerate(kinds) if kind in {"str", "bool", "time"}]
    numeric_label: tuple[int, str] | None = None
    if not labels and len(nums) >= 2 and (_numeric_category(rows, nums[0]) or (
            axis := _time_axis(rows, nums, names, meanings or {}, shape)) is not None):
        if not _numeric_category(rows, nums[0]):  # T56i: a long run of years or months is the time axis
            nums = [axis, *[i for i in nums if i != axis]]
        labels, nums = [nums[0]], nums[1:]  # T18a: "review_score, so_luong" reads as a category list
        numeric_label = (labels[0], label_prefix(rows, labels[0], names[labels[0]], meanings or {}, plan))
    if not labels and nums and shape in {"ranking", "list"}:
        return _without_names(rows, names, pick_value_column(names, nums, plan, sql), plan)
    if not labels or not nums:
        return Facts([f"Kết quả có {fmt(len(rows))} dòng."])
    value = pick_value_column(names, nums, plan, sql)
    # Two label columns (state × month): each row is one combination, so no trend is read along the first one.
    monthly = {i: all(_MONTH_START.match(_compact(row[i])) for row in rows) for i in labels}
    decoded: dict[int, dict[Any, str]] = {}
    for i in labels:  # T55b: a 0/1 or true/false item column reads "Có" / "Không" with the column's meaning
        meaning = (meanings or {}).get(names[i], "") or (plan.dimensions[0].strip() if plan is not None
                                                          and len(plan.dimensions) == 1 else "")
        decoded[i] = _decode_codes(rows, i, meaning)

    def name(row: list[Any], i: int) -> str:
        if decoded[i]:
            return decoded[i][row[i]]
        text = _compact(row[i])
        if numeric_label is not None and i == numeric_label[0] and numeric_label[1]:
            return f"{numeric_label[1]} {text}"
        return text[:7] if monthly[i] else text

    points = [(", ".join(name(row, i) for i in labels), float(row[value])) for row in rows if row[value] is not None]
    if not points:
        return Facts([f"Kết quả có {fmt(len(rows))} dòng."])
    trend = len(labels) == 1 and (kinds[labels[0]] == "time" or shape == "trend" or all(
        isinstance(item, str) and _DATE.match(item) for item, _ in points))
    metric = names[value]
    shown_metric = metric_label(metric, _metric_vi(plan))
    metric_vi = _metric_vi(plan)
    raw_points = [point for _, point in points]
    scaled = scales_to_percent(metric, metric_vi, raw_points)
    rate = scaled or _is_rate(metric, metric_vi, raw_points)
    count_like = not scaled and rate and _not_a_rate(metric, metric_vi, raw_points)
    if count_like:
        rate = False
    raw_by_label: dict[str, float] = {}
    if scaled:  # T55b: 0.19 -> 19 (%), the raw value stays allowed in the text
        raw_by_label = {_label(item): point for item, point in points}
        points = [(item, round(point * 100, 6)) for item, point in points]
    truncated, asked = _limited(sql, question, len(rows))
    if trend:
        truncated = False
    don_vi = unit_name(metric_vi, metric)
    suffix = "%" if rate else (f" {don_vi}" if don_vi else "")
    lines = [f"Kết quả có {fmt(len(rows))} dòng."]
    if scaled:
        lines.append("Giá trị gốc ở thang 0–1, đã đổi sang %.")
    if truncated:
        lines.append(f"Danh sách chỉ có {fmt(len(rows))} mục đã giới hạn, không có tổng toàn bộ.")
    values = {_label(item): point for item, point in points}
    if len(points) <= MAX_LISTED:
        lines.append("Giá trị từng mục: " + "; ".join(
            f"{_label(item)} = {fmt(point)}{'%' if scaled else ''}" for item, point in points) + ".")
    total = sum(point for _, point in points)
    additive = (not _NOT_ADDITIVE.search(metric) and (count_like or not _NOT_ADDITIVE_VI.search(metric_vi))
                and not rate and all(point >= 0 for _, point in points) and total > 0)
    tally = additive and not truncated  # a total and shares of it need the whole list
    thin = thin_tail([point for _, point in points]) if trend and additive else 0
    kept = points[: len(points) - thin] if thin else points  # T53e: trend keys read the full periods only
    top = max(kept, key=lambda point: point[1])
    low = min(kept, key=lambda point: point[1])
    if trend:
        (first_label, first), (last_label, last) = kept[0], kept[-1]
        change = last - first
        word = "tăng" if change >= 0 else "giảm"
        if rate:
            lines.append(f"{shown_metric} từ {fmt(first)}% ({_label(first_label)}) đến {fmt(last)}% "
                         f"({_label(last_label)}), {word} {fmt(abs(change))} điểm phần trăm.")
        else:
            text = (f"{shown_metric} từ {fmt(first)} ({_label(first_label)}) đến {fmt(last)} ({_label(last_label)}), "
                    f"{word} {fmt(abs(change))}")
            lines.append(text + (f" ({pct(abs(change) / abs(first) * 100)}%)." if first else "."))
        lines.append(f"Cao nhất ở {_label(top[0])} với {fmt(top[1])}; thấp nhất ở {_label(low[0])} với {fmt(low[1])}.")
    else:
        mark = "%" if scaled else ""
        lines.append(f"Cao nhất: {_label(top[0])} với {shown_metric} = {fmt(top[1])}{mark}.")
        lines.append(f"Thấp nhất: {_label(low[0])} với {shown_metric} = {fmt(low[1])}{mark}.")
    if tally:
        lines.append(f"Tổng {shown_metric}: {fmt(total)}.")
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
        named = _grouped_named(points, additive, total, direction, rate, suffix, tally)
        extra = _GROUPED_LINES
        if direction == "thap_nhat" and "chieu" in named:
            lines.insert(1, named["chieu"].text)
    for key in extra:
        fact = named.get(key)
        if fact is not None and fact.text not in lines:
            lines.append(fact.text)
    if don_vi:
        named["don_vi"] = NamedFact("don_vi", don_vi, f"Đơn vị: {don_vi}.")
    if truncated:
        named["danh_sach_cat"] = NamedFact("danh_sach_cat", float(len(rows)), lines[2 if scaled else 1])
    listed = [_label(item) for item, _ in points] if not trend and len(points) <= MAX_LISTED else []
    need_list = bool(listed) and (shape in {"ranking", "list"} or asked > 0)
    if need_list:
        text = f"Danh sách đủ {fmt(len(listed))} mục theo thứ tự: {', '.join(listed)}."
        named["danh_sach"] = NamedFact("danh_sach", ", ".join(listed), text)
    facts = Facts(lines[:MAX_FACTS], values, named, metric, clean_metric_name(metric_vi), shape, rate, don_vi,
                  list(raw_by_label.values()),
                  raw_by_label, names, _cells(rows, [label for label, _ in points]),
                  listed if need_list else [], asked, truncated)
    facts.count_like = count_like
    facts.sql = sql
    if numeric_label is not None:
        facts.label_prefix = numeric_label[1]
        facts.label_numbers = [float(row[numeric_label[0]]) for row in rows if row[numeric_label[0]] is not None]
    facts.count_cells = _count_cells(rows, nums)
    if count_like:
        facts.metric_vi = count_name(clean_metric_name(metric_vi))
    facts.ask_list = need_list and bool(asked or _ASK_LIST.search(fold(question)))
    return facts


_GROUPED_LINES = ("lan_1_2", "hon_1_2_pt", "kem_2_1_pt", "lan_1_tb", "so_muc_80", "ty_trong_duoi_1", "chenh_lech",
                  "tb_muc", "trung_vi", "muc_do_tap_trung", "khoang_cach_1_2")
_TREND_LINES = ("ty_le_ky_truoc", "chenh_diem_pt_ky_truoc", "ty_le_cung_ky", "chenh_diem_pt_cung_ky",
                "ky_cuoi_bat_thuong", "so_ky_tang", "tb_ky", "ky_tang_manh", "ky_giam_manh", "xu_huong")
_COMPARISON_LINES = ("ty_le_thay_doi", "chenh_diem_pt", "chenh_lech", "lan_lon_nho", "hon_lon_nho_pt", "kem_nho_lon_pt")
_SHARE_COLUMN = re.compile(r"^(so|tong)_", re.IGNORECASE)
_YEAR_MONTH = re.compile(r"^(\d{4})-(\d{2})$")


_FORMULA_PAREN = re.compile(r"\([^()]*(?:%|[=*/+]|\b(?:sum|count|avg|round|cast|min|max)\b)[^()]*\)", re.IGNORECASE)
_RATE_WORDS = re.compile(r"tỷ lệ phần trăm|tỉ lệ phần trăm|tỷ lệ|tỉ lệ|phần trăm|%", re.IGNORECASE)


def clean_metric_name(text: str) -> str:
    """T55f: a display name as words only: no formula after `=`, no bracket holding `%` or a formula, no stray blanks.
    Empty when nothing readable is left or what is left is still SQL."""
    cleaned = text.split("=", 1)[0]
    if is_sql_expression(cleaned):
        return ""
    cleaned = _FORMULA_PAREN.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;:-")
    return "" if is_sql_expression(cleaned) else cleaned


def with_currency(facts_block: str, currency: str) -> str:
    """T67: the facts block of an insight prompt plus, when the workspace has a money unit, the line that tells the
    writer to name it after an amount. Without a unit the block is returned unchanged."""
    if not currency:
        return facts_block
    return (f"{facts_block}\nĐơn vị tiền của dữ liệu: {currency}. "
            f"Khi nêu một số tiền, ghi đơn vị {currency} ngay sau con số.")


def count_name(text: str) -> str:
    """T55f: the display name of a count that the planner called a rate: the rate words are dropped."""
    stripped = re.sub(r"\s+", " ", _RATE_WORDS.sub(" ", text)).strip(" ,;:-()")
    return stripped or "số lượng"


def _metric_vi(plan: AnalysisPlan | None) -> str:
    """The display name of the only metric; a SQL expression is never a display name (T55b), a formula is cut (T55f)."""
    name = plan.metrics[0].strip() if plan is not None and len(plan.metrics) == 1 else ""
    name = name.split("=", 1)[0].strip()  # rate words stay for rate detection
    return "" if is_sql_expression(name) else name


def _count_cells(rows: list[list[Any]], indexes: list[int]) -> list[float]:
    """Whole numbers above 100 in the numeric columns: values that must never be written with a `%`."""
    return sorted({float(row[i]) for row in rows for i in indexes
                   if isinstance(row[i], int | float) and not isinstance(row[i], bool)
                   and float(row[i]).is_integer() and abs(float(row[i])) > 100})


class _Named(dict):
    def put(self, key: str, value: float | str, text: str) -> None:
        digits = 1 if is_pct_key(key) else 2  # shares and rates read with one decimal, ratios with two
        self[key] = NamedFact(key, round(value, digits) if isinstance(value, float) else value, text)


def _single_named(row: list[Any], names: list[str], shown: list[int], don_vi: str = "", percent: set[int] | None = None,
                  metric_vi: str = "") -> dict[str, NamedFact]:
    named = _Named()
    for i in shown:
        unit = ("%" if _RATE_STRONG.search(names[i]) or i in (percent or set())
                else (f" {don_vi}" if don_vi and len(shown) == 1 else ""))
        key = names[i] if not is_sql_expression(names[i]) else ("giá trị" if len(shown) == 1 else f"giá trị {i + 1}")
        named.put(f"gia_tri_{key}", float(row[i]), f"{metric_label(names[i], metric_vi)}: {fmt(float(row[i]))}{unit}.")
    if len(shown) == 2:
        first, second = float(row[shown[0]]), float(row[shown[1]])
        if (_SHARE_COLUMN.match(names[shown[0]]) and _SHARE_COLUMN.match(names[shown[1]])
                and 0 <= first <= second and second != 0):
            named.put("ty_le_hai_cot", first / second * 100,
                      f"{names[shown[0]]} chiếm {pct(first / second * 100)}% {names[shown[1]]}.")
    return dict(named)


def _multiple(named: _Named, key: str, big_label: str, big: float, small_label: str, small: float, more_key: str,
              show: Any, less_key: str = "") -> None:
    """`big` over `small` (both > 0): 'gấp r lần' from 1,2 up, else the percent by which it is higher.
    T55b: a relative gap has two bases, so both are given and each says which one it is measured against."""
    if small <= 0 or big < small:
        return
    ratio = big / small
    if ratio >= MIN_MULTIPLE:
        named.put(key, ratio, f"{big_label} gấp {fmt(round(ratio, 2))} lần {small_label} ({show(small)}).")
    elif big > small:
        more = (big - small) / small * 100
        named.put(more_key, more,
                  f"{big_label} cao hơn {small_label} {pct(more)}% (so với {small_label}, {show(small)}).")
        if less_key:
            less = (big - small) / big * 100
            named.put(less_key, less,
                      f"{small_label} thấp hơn {big_label} {pct(less)}% (so với {big_label}, {show(big)}).")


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
        _multiple(named, "lan_lon_nho", big_label, big, small_label, small, "hon_lon_nho_pt", show, "kem_nho_lon_pt")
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
                   rate: bool = False, suffix: str = "", tally: bool | None = None) -> dict[str, NamedFact]:
    """`tally`: the list is whole, so a total and shares of it are meaningful (T55b; defaults to `additive`)."""
    tally = additive if tally is None else tally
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
    if tally:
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
        if tally:
            named.put("ty_trong_1", top / total * 100, f"{top_label} chiếm {pct(top / total * 100)}% tổng.")
            named.put("ty_trong_2", second / total * 100, f"{second_label} chiếm {pct(second / total * 100)}% tổng.")
            named.put("ty_trong_con_lai", 100 - top / total * 100,
                      f"Các mục còn lại chiếm {pct(100 - top / total * 100)}% tổng.")
            named.put("so_muc_con_lai", float(count - 1), f"Còn lại {fmt(count - 1)} mục.")
            if count > 3:
                head = sum(value for _, value in ranked[:3])
                named.put("ty_trong_top3", head / total * 100, f"3 mục đầu chiếm {pct(head / total * 100)}% tổng.")
        if additive:
            big_first = ranked[1] if lowest_first else ranked[0]
            small_first = ranked[0] if lowest_first else ranked[1]
            _multiple(named, "lan_1_2", _label(big_first[0]), big_first[1], _label(small_first[0]), small_first[1],
                      "hon_1_2_pt", show, "kem_2_1_pt")
            mean_all = total / count
            if (tally and not lowest_first and count >= MIN_ITEMS_FOR_MEAN and mean_all > 0
                    and top / mean_all >= MIN_MULTIPLE):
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
    if tally and count >= 4:
        running = 0.0
        for index, (_, value) in enumerate(descending, start=1):
            running += value
            if running >= 0.8 * total:
                needed = index
                break
        level = _concentration(descending[0][1] / total * 100, needed, count)
        named.put("muc_do_tap_trung", level, f"Mức độ tập trung của {fmt(count)} mục: {level}.")
    if tally and count >= 5:
        named.put("so_muc_80", float(needed), f"{fmt(needed)} trong {fmt(count)} mục đã chiếm 80% tổng.")
    if tally and count >= 8:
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
    allowed = parse_numbers(" ".join(facts.lines)) + parse_numbers(question) + facts.raw_numbers + facts.label_numbers
    allowed += list(facts.raw_values.values())  # T55b: a 0-1 rate may still be written as it was in the data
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
            raw = facts.raw_values.get(label)
            if written and not _close(written[0], value) and not (raw is not None and _close(written[0], raw)):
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
    chart_kind: str = ""  # T56b: the kind of chart the insight was written for (V3 only)
    notes: list[str] = field(default_factory=list)  # T56b: findings that name no visible element (V3 only)
    anchor: dict[str, int] = field(default_factory=dict)  # T56b: written / kept / anchored / wrong findings (V3 only)
    fallback_reason: str = ""  # T56h: why the facts-only text was used (a short code); empty otherwise
    drops: list[dict[str, str]] = field(default_factory=list)  # T58c: {part, reason, text} per dropped sentence


_REASONS = (  # (words of the retry message, code); the first that matches wins
    ("đang trống", "empty"), ("không có trong dữ kiện", "number_mismatch"), ("chỗ trống chưa điền", "placeholder"),
    ("biểu thức SQL", "raw_sql"), ("tên cột thô", "raw_name"), ("nhãn tiếng Anh", "raw_name"),
    ("sai cơ sở", "wrong_basis"), ("Danh sách bị cắt", "false_total"), ("số đếm như phần trăm", "pct_on_count"),
    ("mục này cho mục khác", "number_other_item"), ("tả sai biểu đồ", "wrong_anchor"),
    ("chép lại câu của thẻ", "card_copy"), ("nêu thiếu", "list_incomplete"),
    ("không có trong kết quả", "foreign_label"), ("thiếu dấu tiếng Việt", "no_diacritics"),
)


def fallback_reason(problem: str) -> str:
    """T56h: a short code for the problem message that sent the answer to the facts-only text."""
    return next((code for words, code in _REASONS if words in problem), "other")


def write_insight(llm: LLMClient, question: str, facts: Facts, schema: SchemaContext,
                  methods: list[KnowledgeItem] | None = None, examples: str = "") -> Insight:
    from viqa.insight_fallback import fallback_text  # late import: that module needs this one's formatters

    parts = fallback_text(facts, facts.shape, column_meanings(schema))
    written = " ".join([parts["ket_luan"], *parts["phat_hien"]]).strip()
    fallback = written or " ".join(facts.lines[:FALLBACK_FACTS])
    numbered = "\n".join(f"{index}. {line}" for index, line in enumerate(facts.lines, start=1))
    guide = "\n".join(f"- {item.prompt_line()}" for item in methods or []) or "- (không có)"
    system = prompts.render("insight", facts=with_currency(numbered, schema.currency), tables=_tables(schema),
                            methods=guide, examples=examples)
    try:
        output, usage = llm.complete(
            [{"role": "system", "content": system}, {"role": "user", "content": question}], InsightOutput,
        )
    except LLMError as error:
        return Insight(fallback, "facts", [], error.usage, f"Không viết được nhận xét: {error}", parts,
                       fallback_reason="llm_error")
    questions = [item.strip() for item in output.next_questions if item.strip()][:MAX_NEXT_QUESTIONS]
    text = output.insight.strip()
    if not text or not numbers_supported(text, facts, question):
        return Insight(fallback, "facts", questions, usage, None, parts,
                       fallback_reason="empty" if not text else "number_mismatch")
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
    planned = [clean_metric_name(name.strip()) for name in (plan.metrics + plan.dimensions if plan is not None else [])]
    planned = [name for name in planned if name]
    return ", ".join(planned or [name.replace("_", " ") if not is_sql_expression(name) else "giá trị"
                                 for name in columns])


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


# T55b: output rules that need no model: no blanks, no raw SQL or column names, no wrong basis, no false total.

_PLACEHOLDER = re.compile(r"\{[^{}]*\}|\[[^\[\]]*[^\W\d_][^\[\]]*\]|<[^\W\d_][^<>]{0,40}>")
_RAW_SQL = re.compile(r"\b(?:count|sum|avg|min|max|round|cast)\s*\(|\b[A-Za-z_]\w*\s*=\s*[A-Za-z_]\w*\b", re.IGNORECASE)
_NAME_TOKEN = re.compile(r"(?<![^\W_])[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*(?![^\W_])")
_LESS = r"(?:thấp hơn|kém hơn|kém|ít hơn)"
_MORE = r"(?:cao hơn|nhiều hơn|lớn hơn)"
_SKIP = r"(?:[^.;]|(?<=\d)\.(?=\d))"  # anything but a sentence end (a dot inside a number is no end)
_GAP_TOLERANCE = 0.11  # a percent written with one decimal
_TOTAL_WORDS = re.compile(r"tổng|toàn bộ|tất cả", re.IGNORECASE)
_SHARE_WORDS = re.compile(r"chiếm|tỷ trọng|tỉ trọng|\d\s*%", re.IGNORECASE)


@dataclass
class LeakContext:
    """Names a sentence must not show raw: the columns of the result and the schema; `allowed` are data values."""
    columns: frozenset[str] = frozenset()
    allowed: frozenset[str] = frozenset()
    known: frozenset[str] = frozenset()  # T57c: sample values of the text columns of the tables the SQL uses
    haystack: str = ""  # T57c: what the reader was shown (items, question, facts, names), lowercased
    question_text: str = ""  # T67: the question and the metric display name, lowercased: words the user already reads


def leak_context(facts: Facts, schema: SchemaContext | None, question: str = "") -> LeakContext:
    columns = set(facts.columns)
    if schema is not None:
        columns |= {column.name for table in schema.tables for column in table.columns}
    words = {token.lower() for token in _NAME_TOKEN.findall(question)}
    return LeakContext(frozenset(name.lower() for name in columns if name), frozenset(facts.items | words),
                       known_values(facts, schema), _shown_text(facts, question),
                       f"{question} {facts.metric_vi}".lower())


_MIN_KNOWN = 3  # a known value shorter than this ("No", "A") is too likely to be an ordinary word
_CODE_MIN = 4  # a letters-and-digits word shorter than this ("km2", "m3") is a unit, not a code


def _shown_text(facts: Facts, question: str) -> str:
    """T57c: everything the reader has seen of the result (items, question, facts, display names), lowercased."""
    named = " ".join(fact.text + " " + (fact.value if isinstance(fact.value, str) else "")
                     for fact in facts.named.values())
    return "\n".join([*facts.items, question, *facts.lines, named, facts.metric, facts.metric_vi,
                      *facts.columns]).lower()


def known_values(facts: Facts, schema: SchemaContext | None) -> frozenset[str]:
    """T57c: the sample values of the text columns of the tables the SQL uses (all tables when the SQL is unknown),
    lowercased; a value that is a number or too short is left out. Taken from the catalog, no new query."""
    if schema is None:
        return frozenset()
    sql = facts.sql.lower()
    used = [table for table in schema.tables if re.search(r"(?<!\w)" + re.escape(table.name.lower()) + r"(?!\w)", sql)]
    found: set[str] = set()
    for table in used or schema.tables:
        for column in table.columns:
            for sample in column.samples:
                text = str(sample).strip().lower() if isinstance(sample, str) else ""
                if len(text) >= _MIN_KNOWN and not parse_numbers(text) and not _NUMBER.fullmatch(text):
                    found.add(text)
    return frozenset(found)


def _is_code(token: str) -> bool:
    """A word that reads as a code: it has an underscore, or letters mixed with digits ("prd_1", "SKU123")."""
    if "_" in token:
        return True
    letters = sum(char.isalpha() for char in token)
    return len(token) >= _CODE_MIN and letters >= 2 and any(char.isdigit() for char in token)


def _present(word: str, haystack: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", haystack) is not None


def _result_numbers(facts: Facts) -> list[float]:
    found = [*facts.values.values(), *facts.raw_values.values(), *facts.count_cells]
    found += [float(fact.value) for fact in facts.named.values() if isinstance(fact.value, int | float)]
    return found


def foreign_label(text: str, facts: Facts, context: LeakContext) -> str:
    """T57c: the first item name of `text` that the result does not have, or ''. The name is a known value of a
    label column (catalog samples) or a code-like word, it is not in the result rows, the question or the facts,
    and the sentence carries a number of the result: the number is real, the item is invented."""
    shown = context.haystack
    foreign = [value for value in context.known if _present(value, text.lower()) and not _present(value, shown)]
    for token in _NAME_TOKEN.findall(text):
        low = token.lower()
        if (_is_code(token) and low not in context.columns and low not in context.allowed
                and not _present(low, shown) and low not in foreign):
            foreign.append(low)
    if not foreign:
        return ""
    rest = text.lower()
    for value in foreign:
        rest = re.sub(r"(?<!\w)" + re.escape(value) + r"(?!\w)", " ", rest)
    results = _result_numbers(facts)
    if any(_close(number, other) for number in parse_numbers(rest) for other in results):
        return foreign[0]
    return ""


def leak_reason(text: str, context: LeakContext) -> str:
    """Why `text` shows something raw ('chỗ trống', 'biểu thức SQL', 'tên cột thô'), or '' when it is clean."""
    if _PLACEHOLDER.search(text):
        return "chỗ trống chưa điền"
    if _RAW_SQL.search(text):
        return "biểu thức SQL thô"
    for token in _NAME_TOKEN.findall(text):
        low = token.lower()
        if low in context.columns and low not in context.allowed and ("_" in low or len(low) >= 3):
            return f"tên cột thô {token}"
    plain = text.lower()
    for name in context.columns:  # an English label such as "Total freight cost:" is the column name spelt out
        phrase = name.replace("_", " ")
        if "_" in name and phrase in plain and name not in context.allowed and phrase not in context.allowed:
            if re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", context.question_text):
                continue  # T67: the user's own words ("doanh thu"), not an English label
            return f"nhãn tiếng Anh {phrase}"
    return ""


def wrong_basis(text: str, facts: Facts) -> bool:
    """'Y thấp hơn X 14,9%' or 'X cao hơn Y 5%' whose percent is not the one measured against the right item."""
    for first, one in facts.values.items():
        for second, two in facts.values.items():
            if first == second or len(first) < 2 or len(second) < 2 or two == 0:
                continue
            for word, pattern in (("less", _LESS), ("more", _MORE)):
                match = re.search(re.escape(first) + _SKIP + r"{0,40}?" + pattern + r"\s+(?:so với\s+)?"
                                  + re.escape(second) + _SKIP.replace("[^.;]", "[^%.;]") + r"{0,40}?("
                                  + _NUMBER.pattern + r")\s*%", text)
                if match is None:
                    continue
                written = parse_numbers(match.group(1))
                if not written:
                    continue
                expected = (two - one) / two * 100 if word == "less" else (one - two) / two * 100
                if abs(written[0] - expected) > _GAP_TOLERANCE:
                    return True
    return False


def false_total(text: str, facts: Facts) -> bool:
    """A share of a "total" taken on a list that was cut, without saying it is the listed items only."""
    return (facts.truncated and bool(_SHARE_WORDS.search(text)) and bool(_TOTAL_WORDS.search(text))
            and "được liệt kê" not in text)


_PERCENT_WORD = re.compile(r"(" + _NUMBER.pattern + r")\s*(?:%|phần trăm)", re.IGNORECASE)
_SHARE_TOLERANCE = 0.06  # a share written with one decimal


def count_as_percent(text: str, facts: Facts) -> bool:
    """T55f: a count written as a percent ("phone chiếm 8.728%"): a number above 100 with `%`/"phần trăm" that is a
    whole-number value of the result."""
    for token in _PERCENT_WORD.findall(text):
        for number in parse_numbers(token):
            if number > 100 and any(_close(number, cell) for cell in facts.count_cells):
                return True
    return False


def _item_numbers(facts: Facts) -> dict[str, list[float]]:
    """Per item the numbers that may be written next to its name: its value and, when a total exists, its share."""
    total = facts.named["tong"].value if "tong" in facts.named and not isinstance(facts.named["tong"].value, str) else 0
    found: dict[str, list[float]] = {}
    for label, value in facts.values.items():
        numbers = [value, facts.raw_values.get(label, value)]
        if total:
            numbers.append(value / total * 100)
        found[label] = numbers
    return found


def _matches(number: float, candidates: list[float]) -> bool:
    return any(_close(number, other) or abs(number - other) <= _SHARE_TOLERANCE for other in candidates)


def number_of_another_item(text: str, facts: Facts) -> bool:
    """T55f: the sentence names exactly one item and carries the value (or share) of a different item, and not its
    own: "Rural chiếm 45,0%" where 45,0% belongs to Surburban. A sentence with two or more items is not checked."""
    items = _item_numbers(facts)
    named = [label for label in items if len(label) >= 2
             and re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", text, re.IGNORECASE)]
    if len(named) != 1:
        return False
    own = named[0]
    rest = re.sub(r"(?<!\w)" + re.escape(own) + r"(?!\w)", " ", text, flags=re.IGNORECASE)
    others = [number for label, numbers in items.items() if label != own for number in numbers]
    return any(not _matches(number, items[own]) and _matches(number, others) for number in parse_numbers(rest))


# T61: common Vietnamese words that always carry a mark; written bare they show a text that lost its diacritics.
_BARE_WORDS = ("tong", "dat", "cua", "duoc", "khong", "co the", "gia tri", "chi so", "nhat", "nhieu", "trong",
               "nhung", "voi", "cac", "mot", "theo", "thang", "nam", "ban", "hang", "so luong", "ty le", "tang",
               "giam", "cao", "thap")
MISSING_DIACRITICS = "thiếu dấu tiếng Việt"
_QUOTED = re.compile(r"`[^`]*`|\"[^\"]*\"|“[^”]*”|‘[^’]*’")


def missing_diacritics(text: str, facts: Facts | None = None, question: str = "") -> bool:
    """T61: True when the text has two or more of the common always-marked words written without marks. A word that
    is also a column name, an item name or a word of the question is data, not a lost mark, and text between quotes
    or backticks is skipped."""
    plain = _QUOTED.sub(" ", text).lower()
    data = question.lower()
    if facts is not None:
        data += " " + " ".join([*facts.columns, *facts.items, *facts.danh_sach, facts.metric, *facts.lines]).lower()
    known = set(re.findall(r"[^\W_]+", data))
    hits = 0
    for word in _BARE_WORDS:
        if all(part in known for part in word.split()):
            continue
        hits += len(re.findall(r"(?<![\w])" + word.replace(" ", r"\s+") + r"(?!\w)", plain))
    return hits >= 2


def sentence_problem(text: str, facts: Facts, question: str, context: LeakContext | None) -> str:
    """'' when the sentence passes every output rule, else the reason (used by the filter and by the retry)."""
    if not numbers_supported(text, facts, question):
        return "số không có trong dữ kiện"
    if missing_diacritics(text, facts, question):
        return MISSING_DIACRITICS
    if context is not None and (reason := leak_reason(text, context)):
        return reason
    if wrong_basis(text, facts):
        return "so sánh sai cơ sở"
    if false_total(text, facts):
        return "tỷ trọng trên danh sách bị cắt"
    if count_as_percent(text, facts):
        return "số đếm viết như phần trăm"
    if number_of_another_item(text, facts):
        return "số của mục khác"
    if context is not None and (label := foreign_label(text, facts, context)):
        return f"tên mục không có trong kết quả {label}"
    return ""


def record_drop(drops: list[dict[str, str]] | None, part: str, reason: str, text: str) -> None:
    """T58c: note one dropped sentence (`part`: phat_hien, luu_y, gia_thuyet or ket_luan) when a list is kept."""
    if drops is not None:
        drops.append({"part": part, "reason": reason, "text": text})


def _keep_supported(text: str, facts: Facts, question: str, context: LeakContext | None = None,
                    drops: list[dict[str, str]] | None = None, part: str = "") -> tuple[str, int]:
    """`text` without the sentences that carry a number the facts do not have (or break an output rule), and how
    many were removed (each also noted in `drops` under `part`, with the reason, T58c)."""
    kept, dropped = [], 0
    for sentence in split_sentences(text):
        reason = sentence_problem(sentence, facts, question, context)
        if not reason:
            kept.append(sentence)
        else:
            dropped += 1
            record_drop(drops, part, reason, sentence)
    return " ".join(kept), dropped


def items_named(text: str, names: list[str]) -> int:
    """How many of `names` the text writes (case-insensitive)."""
    plain = text.lower()
    return sum(1 for name in names if name.lower() in plain)


def conclusion_problem(text: str, facts: Facts, question: str, context: LeakContext | None) -> str:
    """The retry message for a conclusion that is empty, unsupported, raw, wrongly based, or lists too few items."""
    if not text:
        return "Kết luận đang trống. Viết lại toàn bộ JSON."
    if not numbers_supported(text, facts, question):
        bad = unsupported_numbers(text, facts, question) or ["(một số gắn sai mục)"]
        return (f"Kết luận có số {', '.join(dict.fromkeys(bad))} không có trong dữ kiện. "
                "Viết lại toàn bộ JSON, chỉ dùng số trong dữ kiện.")
    if missing_diacritics(text, facts, question):
        return "Kết luận thiếu dấu tiếng Việt. Viết lại toàn bộ JSON, viết tiếng Việt có đủ dấu."
    if context is not None and (reason := leak_reason(text, context)):
        return (f"Kết luận có {reason}. Viết lại toàn bộ JSON, dùng tên hiển thị và tên mục thật trong dữ kiện, "
                "không có chỗ trống hay biểu thức.")
    if wrong_basis(text, facts):
        return ("Kết luận so sánh sai cơ sở: chỉ dùng cặp dữ kiện đúng chiều (hon_… hoặc kem_…). "
                "Viết lại toàn bộ JSON.")
    if false_total(text, facts):
        return "Danh sách bị cắt nên không có tổng toàn bộ. Viết lại toàn bộ JSON, không nêu tỷ trọng trên tổng."
    if count_as_percent(text, facts):
        return "Kết luận viết một số đếm như phần trăm. Viết lại toàn bộ JSON, số đếm không kèm %."
    if number_of_another_item(text, facts):
        return "Kết luận gắn số của mục này cho mục khác. Viết lại toàn bộ JSON, mỗi số đi với đúng mục của nó."
    if context is not None and (label := foreign_label(text, facts, context)):
        return (f"Kết luận nêu tên mục {label} không có trong kết quả. Viết lại toàn bộ JSON, "
                "chỉ nêu tên mục có trong dữ kiện.")
    expected = min(facts.asked_n, len(facts.danh_sach)) if 0 < facts.asked_n <= MAX_LISTED else 0
    if expected and items_named(text, facts.danh_sach) < expected:
        return (f"Câu hỏi cần {expected} mục nhưng kết luận nêu thiếu. Viết lại toàn bộ JSON, kể đủ tên theo "
                f"danh_sach: {', '.join(facts.danh_sach)}.")
    return ""


REPEAT_REASON = "trùng kết luận"
REPEAT_OVERLAP = 0.6  # T57c: Jaccard overlap from which a finding with the same numbers repeats the conclusion


def _number_set(text: str) -> list[float]:
    return parse_numbers(text)


def _within(numbers: list[float], others: list[float]) -> bool:
    return all(any(_close(number, other) for other in others) for number in numbers)


def drop_repeated_findings(parts: dict[str, Any],
                           drops: list[dict[str, str]] | None = None) -> tuple[dict[str, Any], list[str]]:
    """T57c: a finding sentence whose numbers all stand in the conclusion (or an earlier finding) and whose words
    overlap it (Jaccard >= REPEAT_OVERLAP) says the same thing again: it goes, with a note (and an entry in `drops`,
    T58c; the dropped count does not include these). Not a fallback cause."""
    seen = [parts["ket_luan"]] if parts.get("ket_luan") else []
    notes: list[str] = []
    findings = []
    for item in parts["phat_hien"]:
        kept = []
        for sentence in split_sentences(item):
            numbers = _number_set(sentence)
            repeat = bool(numbers) and any(
                _within(numbers, _number_set(earlier)) and hypothesis_overlap(sentence, earlier) >= REPEAT_OVERLAP
                for earlier in seen)
            if repeat:
                notes.append(f"trùng kết luận: {sentence}")
                record_drop(drops, "phat_hien", REPEAT_REASON, sentence)
            else:
                kept.append(sentence)
                seen.append(sentence)
        if kept:
            findings.append(" ".join(kept))
    return {**parts, "phat_hien": findings}, notes


def _check_parts(output: InsightOutputV2, facts: Facts, question: str, context: LeakContext | None = None,
                 drops: list[dict[str, str]] | None = None) -> tuple[dict[str, Any], int]:
    """Filter each part: unsupported sentences of findings and caveat go, a hypothesis with any digit (or a blank,
    raw SQL, raw column name: T55b) goes. The conclusion is returned as written; the caller decides whether it
    needs a second try."""
    dropped = 0
    findings = []
    for item in output.phat_hien:
        text, count = _keep_supported(item, facts, question, context, drops, "phat_hien")
        dropped += count
        if text:
            findings.append(text)
    caveat, count = _keep_supported(output.luu_y, facts, question, context, drops, "luu_y")
    dropped += count
    hypothesis = output.gia_thuyet.strip()
    if _DIGIT.search(hypothesis):
        record_drop(drops, "gia_thuyet", "giả thuyết có chữ số", hypothesis)
        hypothesis, dropped = "", dropped + 1
    elif context is not None and (reason := leak_reason(hypothesis, context)):
        record_drop(drops, "gia_thuyet", reason, hypothesis)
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
            dropped: int, drops: list[dict[str, str]] | None = None) -> tuple[dict[str, Any], list[str], int]:
    """Drops a hypothesis that names a factor outside the data or copies a sample card (the questions stay);
    when the model's hypothesis (`written`) is gone for any reason, a yes/no first question moves to the end."""
    hypothesis = parts["gia_thuyet"]
    if hypothesis:
        outside = external_factors(" ".join([hypothesis, *questions[:1]]), vocabulary)
        if outside or copies_a_card(hypothesis, cards):
            record_drop(drops, "gia_thuyet", "giả thuyết nêu yếu tố ngoài dữ liệu" if outside
                        else "giả thuyết chép thẻ mẫu", hypothesis)
            parts, dropped = {**parts, "gia_thuyet": ""}, dropped + 1
    if written.strip() and not parts["gia_thuyet"] and questions and is_yes_no(questions[0]):
        questions = [*questions[1:], questions[0]]
    return parts, questions, dropped


def _expression_meaning(facts: Facts, schema: SchemaContext) -> str:
    """T55b: the metric column is an SQL expression (`COUNT(number)`): the Vietnamese meaning of the column inside it,
    or 'giá trị'."""
    match = re.search(r"\(\s*(?:distinct\s+)?(\w+)\s*\)", facts.metric, re.IGNORECASE)
    if match is not None:
        for table in schema.tables:
            for column in table.columns:
                if (column.name.lower() == match.group(1).lower()
                        and (meaning := display_name(_meaning(column.description_vi)))):
                    return meaning
    return "giá trị"


def _clean_questions(questions: list[str], context: LeakContext) -> list[str]:
    """T55b: a follow-up question with a blank, raw SQL or a raw column name is dropped."""
    return [item for item in questions if not leak_reason(item, context)]


def resolve_names(facts: Facts, schema: SchemaContext, names: str) -> str:
    """The display names of the result columns for the prompt: when there is none that reads well, the meaning of the
    column in the catalog (T55f); a count the planner called a rate loses its rate words."""
    if is_sql_expression(facts.metric) and names.strip() in {"", "giá trị"}:
        names = _expression_meaning(facts, schema)
    elif names.strip() in {"", "giá trị"} and (
            short := display_name(column_meanings(schema).get(facts.metric, ""))):
        names = short  # T55f/T70: no usable display name: the short name part of the column's catalog meaning
    if facts.count_like:  # T55f: a count the planner called a rate must not read as one
        names = ", ".join(count_name(part) if _RATE_WORDS.search(part) else part for part in names.split(", "))
    return names


def with_name_numbers(facts: Facts, names: str) -> Facts:
    """T70: `facts` that also allow the numbers written in the display names given to the writer ("Top 5 danh mục")."""
    extra = parse_numbers(names)
    return replace(facts, label_numbers=[*facts.label_numbers, *extra]) if extra else facts


def write_insight_v2(llm: LLMClient, question: str, facts: Facts, schema: SchemaContext, names: str = "",
                     methods: list[KnowledgeItem] | None = None, cards: list[StyleCard] | None = None) -> Insight:
    """One call for the analyst's parts, a check per sentence (numbers, blanks, raw names, basis of a comparison,
    a total on a cut list), and at most one rewrite of a bad conclusion."""
    from viqa.insight_fallback import fallback_text  # late import: that module needs this one's formatters

    fallback_parts = fallback_text(facts, facts.shape, column_meanings(schema))
    fallback = compose_text(fallback_parts) or " ".join(facts.lines[:FALLBACK_FACTS])
    guide = "\n".join(f"- {item.prompt_line()}" for item in methods or []) or "- (không có)"
    vocabulary = schema_vocabulary(schema)
    context = leak_context(facts, schema, question)
    names = resolve_names(facts, schema, names)
    system = prompts.render("insight_v2", facts=with_currency(keyed_facts(facts, names), schema.currency),
                            tables=_tables(schema), methods=guide, cards=style_cards_block(cards or []))
    facts = with_name_numbers(facts, names)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": question}]
    try:
        output, usage = llm.complete(messages, InsightOutputV2)
    except LLMError as error:
        return Insight(fallback, "facts", [], error.usage, f"Không viết được nhận xét: {error}", fallback_parts,
                       fallback_reason="llm_error")
    questions = _clean_questions(
        [item.strip() for item in output.next_questions if item.strip()][:MAX_NEXT_QUESTIONS], context)
    drops: list[dict[str, str]] = []
    parts, dropped = _check_parts(output, facts, question, context, drops)
    parts, questions, dropped = _settle(parts, output.gia_thuyet, questions, vocabulary, cards or [], dropped, drops)
    source = "llm"
    problem = conclusion_problem(parts["ket_luan"], facts, question, context)
    if problem:
        messages = [*messages, {"role": "assistant", "content": output.model_dump_json()},
                    {"role": "user", "content": problem}]
        try:
            second, extra = llm.complete(messages, InsightOutputV2)
        except LLMError as error:
            usage.add(error.usage)
            return Insight(fallback, "facts", questions, usage, f"Không viết lại được nhận xét: {error}",
                           fallback_parts, fallback_reason="llm_error")
        usage.add(extra)
        questions = _clean_questions(
            [item.strip() for item in second.next_questions if item.strip()][:MAX_NEXT_QUESTIONS], context) or questions
        drops = []
        parts, dropped = _check_parts(second, facts, question, context, drops)
        parts, questions, dropped = _settle(parts, second.gia_thuyet, questions, vocabulary, cards or [], dropped,
                                            drops)
        source = "llm_retry"
        if last := conclusion_problem(parts["ket_luan"], facts, question, context):
            drops = []
            record_drop(drops, "ket_luan", last, parts["ket_luan"])
            return Insight(fallback, "facts", questions, usage, None, fallback_parts,
                           fallback_reason=fallback_reason(last), drops=drops)
    parts, notes = drop_repeated_findings(parts, drops)
    return Insight(compose_text(parts), source, questions, usage, None, parts, dropped, notes=notes, drops=drops)
