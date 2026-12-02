"""Chart vocabulary (T56b): what a reader can see on the chart that is drawn, as words, derived by rules.

From the chart spec (kind and channels), the result and the facts: the visual element of the kind ("cột", "đường",
"lát"), one sentence per channel ("trục ngang là tháng"), the order, the items that stand out, and the phrases the
card file allows for that kind. The model writes with these words; it does not guess what the chart looks like.
No LLM is involved. Without a chart spec the vocabulary is "bảng kết quả" and has no sentence about axes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from viqa.contracts import ExecutionResult
from viqa.insight import Facts, fmt, period_label
from viqa.kinds import column_kind
from viqa.metricname import alias_words, display_name, is_identifier

NO_CHART = "bang"
PLAIN_KINDS = frozenset({"kpi", "table", NO_CHART})  # T56i: the reader sees numbers or a table, no figure
TABLE_ELEMENT = "bảng kết quả"
_DEFAULT_ELEMENT = "mục"
# Kind -> the visual elements, the first one is the main element.
ELEMENTS: dict[str, tuple[str, ...]] = {
    "barV": ("cột",), "groupedBar": ("cột",), "barH": ("thanh",), "line": ("đường", "điểm"),
    "area": ("miền", "đường biên"), "pie": ("lát",), "donut": ("lát",), "scatter": ("điểm",),
    "stackedBar": ("đoạn màu", "cột"), "heatmap": ("ô",), "histogram": ("cột tần suất",), "boxplot": ("hộp",),
    "kpi": ("con số",), "table": ("dòng",),
}
# Kinds that read along a time axis.
_TIME_KINDS = frozenset({"line", "area"})
# Words of a highlight by direction: kind -> (high word, low word).
_EXTREME_WORDS: dict[str, tuple[str, str]] = {
    "barH": ("dài nhất", "ngắn nhất"), "line": ("đỉnh", "đáy"), "area": ("đỉnh", "đáy"),
    "pie": ("lớn nhất", "nhỏ nhất"), "donut": ("lớn nhất", "nhỏ nhất"),
}
_DEFAULT_EXTREME = ("cao nhất", "thấp nhất")


@dataclass
class ChartVocab:
    kind: str  # chart kind, or NO_CHART when nothing can be drawn
    element: str  # the main visual element ("cột"); TABLE_ELEMENT without a chart
    elements: tuple[str, ...] = ()  # every word that points at something visible (an "anchor")
    phrases: tuple[str, ...] = ()  # the phrases the card file allows for this kind
    channels: list[str] = field(default_factory=list)  # one sentence per channel
    order: str = ""
    highlights: list[str] = field(default_factory=list)

    def block(self) -> str:
        """The text block of the V3 prompt."""
        from viqa.chart import CHART_LABELS  # late import: chart.py is a sibling of this module

        if self.kind in PLAIN_KINDS:  # T56i: nothing to point at: no element, no axis, no layout
            shown = "con số" if self.kind == "kpi" else TABLE_ELEMENT
            return (f"Người dùng chỉ thấy {shown} của kết quả, không có hình nào để mô tả. KHÔNG tả bố cục hay vị "
                    "trí (ô, góc, cạnh, phía trên hay dưới) và không nhắc yếu tố hình; chỉ nêu rõ các con số và "
                    "tên mục có trong dữ kiện.")
        else:
            label = CHART_LABELS.get(self.kind, self.kind)
            head = (f"Biểu đồ đang vẽ: {label} ({self.kind}). Yếu tố hình: {', '.join(self.elements)}; "
                    f"yếu tố chính là {self.element}.")
        lines = [head]
        if self.channels:
            lines += ["Trục và kênh:", *(f"- {item}" for item in self.channels)]
        if self.order:
            lines.append(f"Thứ tự: {self.order}.")
        if self.highlights:
            lines += ["Mục nổi bật trên hình:", *(f"- {item}" for item in self.highlights)]
        if self.phrases:
            lines.append("Cụm tả hình được phép dùng: " + "; ".join(self.phrases) + ".")
        return "\n".join(lines)


def _meaning(field_name: str, kind: str, facts: Facts, meanings: dict[str, str], time_axis: bool = False) -> str:
    """The Vietnamese words of a column: the catalog meaning, the display name of the metric, else a plain word for
    its kind. Never the raw column name."""
    if field_name == facts.metric:  # the value column: its display name, else the aggregate over its source column
        if facts.metric_vi and not is_identifier(facts.metric_vi, facts.columns):
            return facts.metric_vi
        if words := alias_words(facts.sql, field_name, meanings):
            return words
    if meaning := display_name(meanings.get(field_name, "")):
        return meaning
    return "thời gian" if time_axis or kind == "time" else {"num": "giá trị"}.get(kind, "mục")


def _channel_sentence(chart: str, channel: str, label: str, element: str) -> str:
    if chart == "kpi":
        return f"con số lớn là {label}"
    if chart in {"pie", "donut"}:
        return {"y": f"độ lớn của {element} là {label}", "color": f"mỗi {element} là một {label}"}.get(
            channel, f"{channel} là {label}")
    if chart == "barH":
        return {"x": f"độ dài {element} là {label}", "y": f"mỗi {element} là một {label}",
                "color": f"màu là {label}"}.get(channel, f"{channel} là {label}")
    if chart == "scatter":
        return {"x": f"trục ngang là {label}", "y": f"trục dọc là {label}", "color": f"màu là {label}",
                "size": f"cỡ điểm là {label}"}.get(channel, f"{channel} là {label}")
    if chart == "heatmap":
        return {"x": f"trục ngang là {label}", "y": f"trục dọc là {label}",
                "color": f"độ đậm của ô là {label}"}.get(channel, f"{channel} là {label}")
    if chart == "histogram":
        return f"trục ngang là {label}, chiều cao {element} là số quan sát"
    if chart == "boxplot":
        return {"y": f"trục dọc là {label}", "x": f"mỗi {element} là một {label}"}.get(channel, f"{channel} là {label}")
    height = {"line": "độ cao của đường", "area": "độ cao của miền"}.get(chart, f"chiều cao {element}")
    return {"x": f"trục ngang là {label}", "y": f"{height} là {label}",
            "color": f"màu là {label}", "size": f"cỡ là {label}"}.get(channel, f"{channel} là {label}")


def _value_text(facts: Facts, value: float) -> str:
    return fmt(value) + ("%" if facts.rate else "")


def _label_text(name: str) -> str:
    return period_label(name)


def extremes(facts: Facts) -> tuple[list[str], list[str]]:
    """Labels of the highest and of the lowest item (ties kept), from the facts alone."""
    if not facts.values:
        return [], []
    top, low = max(facts.values.values()), min(facts.values.values())
    return ([name for name, value in facts.values.items() if value == top],
            [name for name, value in facts.values.items() if value == low])


def resolve_label(facts: Facts, written: str) -> str | None:
    """The label of the result that a name in the facts stands for ("tháng 4/2017" -> "2017-04"), or None."""
    if written in facts.values:
        return written
    return next((label for label in facts.values if _label_text(label) == written), None)


def trend_extremes(facts: Facts) -> tuple[list[str], list[str]]:
    """Highest and lowest item; for a trend the peak and trough the facts name (the last thin periods are no
    extreme), else the extremes of the values."""
    top, low = extremes(facts)
    if "ky_dinh" in facts.named and "ky_day" in facts.named:
        peak = resolve_label(facts, str(facts.named["ky_dinh"].value))
        trough = resolve_label(facts, str(facts.named["ky_day"].value))
        top, low = ([peak] if peak else top), ([trough] if trough else low)
    return top, low


def _order(kind: str, facts: Facts) -> str:
    values = list(facts.values.values())
    if kind in _TIME_KINDS:
        return "theo thời gian từ trái sang phải" + (
            f", từ {_label_text(next(iter(facts.values)))} đến {_label_text(list(facts.values)[-1])}"
            if facts.values else "")
    if len(values) >= 3 and kind not in {"scatter", "kpi", NO_CHART}:
        if all(a >= b for a, b in zip(values, values[1:], strict=False)) and values[0] > values[-1]:
            return "xếp từ cao xuống thấp"
        if all(a <= b for a, b in zip(values, values[1:], strict=False)) and values[0] < values[-1]:
            return "xếp từ thấp lên cao"
    return ""


def _highlights(kind: str, element: str, facts: Facts) -> list[str]:
    if kind in {"kpi", "scatter", "histogram", "boxplot", NO_CHART} or not facts.values:
        if kind == NO_CHART and facts.values and len(facts.values) > 1:
            first, last = next(iter(facts.values)), list(facts.values)[-1]
            return [f"dòng đầu: {first} ({_value_text(facts, facts.values[first])})",
                    f"dòng cuối: {last} ({_value_text(facts, facts.values[last])})"]
        return []
    high_word, low_word = _EXTREME_WORDS.get(kind, _DEFAULT_EXTREME)
    named = facts.named
    if kind in _TIME_KINDS and "ky_dinh" in named and "ky_day" in named:
        top, low = trend_extremes(facts)
        lines = [f"{high_word}: {_label_text(top[0])} ({_value_text(facts, facts.values[top[0]])})",
                 f"{low_word}: {_label_text(low[0])} ({_value_text(facts, facts.values[low[0]])})"]
        end = resolve_label(facts, str(named["ky_cuoi"].value)) if "ky_cuoi" in named else None
        if end:
            lines.append(f"điểm cuối: {_label_text(end)} ({_value_text(facts, facts.values[end])})")
        return lines
    top, low = extremes(facts)
    lines = []
    if top and len(top) < len(facts.values):
        lines.append(f"{element} {high_word}: {top[0]} ({_value_text(facts, facts.values[top[0]])})")
        first = named.get("muc_1")
        if kind in {"pie", "donut"} and "ty_trong_1" in named and first is not None and first.value == top[0]:
            lines[-1] += f", chiếm {fmt(float(named['ty_trong_1'].value))}% tổng"
        lines.append(f"{element} {low_word}: {low[0]} ({_value_text(facts, facts.values[low[0]])})")
    if kind == "table":
        first, last = next(iter(facts.values)), list(facts.values)[-1]
        lines += [f"dòng đầu: {first}", f"dòng cuối: {last}"]
    return lines


def chart_vocab(chart_spec: dict[str, Any] | None, result: ExecutionResult | None, facts: Facts,
                meanings: dict[str, str] | None = None,
                vocabulary: dict[str, dict[str, tuple[str, ...]]] | None = None) -> ChartVocab:
    """The vocabulary of the chart in `chart_spec`; `vocabulary` is the `vocabulary` block of bieu_do.yaml."""
    meanings = meanings or {}
    vocabulary = vocabulary or {}
    if not chart_spec or not chart_spec.get("chartKind"):
        return ChartVocab(NO_CHART, TABLE_ELEMENT, (TABLE_ELEMENT, "dòng", "cột của bảng"),
                          highlights=_highlights(NO_CHART, TABLE_ELEMENT, facts))
    kind = str(chart_spec["chartKind"])
    elements = ELEMENTS.get(kind, (_DEFAULT_ELEMENT,))
    element = elements[0]
    words = vocabulary.get(kind, {})
    kinds_by_column = ({name: column_kind(dtype)
                        for name, dtype in zip(result.columns, result.column_types, strict=False)}
                       if result is not None else {})
    channels = []
    for channel, value in (chart_spec.get("channels") or {}).items():
        field_name = (value or {}).get("field", "")
        label = _meaning(field_name, kinds_by_column.get(field_name, ""), facts, meanings,
                         kind in _TIME_KINDS and channel == "x")
        channels.append(_channel_sentence(kind, channel, label, element))
    anchors = tuple(dict.fromkeys((*elements, *words.get("yeu_to", ()))))
    return ChartVocab(kind, element, anchors, tuple(words.get("cum_chung", ())), channels, _order(kind, facts),
                      _highlights(kind, element, facts))


# ---------------------------------------------------------------------------------------------------------------
# Rules on what the model wrote about the chart.

_HIGH_WORDS = ("cao nhất", "lớn nhất", "dài nhất", "nhiều nhất", "đỉnh")
_LOW_WORDS = ("thấp nhất", "nhỏ nhất", "ngắn nhất", "ít nhất", "đáy")
_SUPERLATIVE = re.compile("|".join(sorted((re.escape(word) for word in (*_HIGH_WORDS, *_LOW_WORDS)), key=len,
                                          reverse=True)), re.IGNORECASE)
_CLAUSE_END = re.compile(r"[;]|,(?!\d)|\s[—–-]\s")
_COMPARING = re.compile(r"gấp|so với|hơn|kém|chênh", re.IGNORECASE)
_LINKS = {"là", "thuộc về", "thuộc", "của", "ở", ":"}


def anchored(text: str, vocab: ChartVocab) -> bool:
    """True when the sentence names a visible element of the chart ("cột", "đường", "lát", ...)."""
    return any(re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", text, re.IGNORECASE) for word in vocab.elements)


def _item_names(facts: Facts) -> dict[str, list[str]]:
    """Written form (lowercase) -> the labels of the result it can stand for."""
    found: dict[str, list[str]] = {}
    for label in facts.values:
        for written in {label.lower(), _label_text(label).lower()}:
            if len(written) >= 2:
                found.setdefault(written, []).append(label)
    return found


def wrong_anchor(text: str, facts: Facts) -> bool:
    """A sentence that says an item is the highest or the lowest ("cột Music cao nhất", "đáy ở tháng 3") when it is
    not. Each superlative is bound to the item it belongs to (the item right before it, or the one after "là"); a
    superlative with no clear item is not judged."""
    if len(facts.values) < 2:
        return False
    top, low = trend_extremes(facts)
    names = _item_names(facts)
    ordered = sorted(names, key=len, reverse=True)
    for clause in _CLAUSE_END.split(text):
        lower = clause.lower()
        taken: list[tuple[int, int, str]] = []
        for written in ordered:  # longest names first so "tháng 12/2017" is not read as "tháng 1"
            for match in re.finditer(r"(?<!\w)" + re.escape(written) + r"(?!\w)", lower):
                if not any(start < match.end() and match.start() < end for start, end, _ in taken):
                    taken.append((match.start(), match.end(), written))
        taken.sort()
        for sup in _SUPERLATIVE.finditer(lower):
            high = sup.group(0) in _HIGH_WORDS
            bound = _bind(lower, sup, taken)
            if bound is None:
                continue
            extreme = top if high else low
            if not any(label in extreme for label in names[bound]):
                return True
    return False


def _bind(lower: str, sup: re.Match[str], taken: list[tuple[int, int, str]]) -> str | None:
    """The written item name a superlative belongs to, or None when unclear."""
    after = [item for item in taken if item[0] >= sup.end()]
    if after and lower[sup.end():after[0][0]].strip() in _LINKS:
        return after[0][2]
    before = [item for item in taken if item[1] <= sup.start()]
    if before and not _COMPARING.search(lower[before[-1][1]:sup.start()]):
        return before[-1][2]
    return None


__all__ = ["PLAIN_KINDS", "ChartVocab", "NO_CHART", "TABLE_ELEMENT", "anchored", "chart_vocab", "extremes",
           "resolve_label", "trend_extremes", "wrong_anchor"]
