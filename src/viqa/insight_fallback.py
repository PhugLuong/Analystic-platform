"""Fallback insight written as prose (T53a): used when the model's text is missing or fails the number check.

Each sentence is a template over the keyed facts of `Facts.named`; a sentence whose keys are not all present is dropped.
"""
from __future__ import annotations

import dataclasses
from typing import Any

from viqa.chart_vocab import _EXTREME_WORDS, _TIME_KINDS, NO_CHART, ChartVocab, trend_extremes
from viqa.insight import FALLBACK_FACTS, Facts, fmt, is_pct_key, leak_context, leak_reason, pct, period_label
from viqa.metricname import alias_words, display_name, is_identifier

MAX_FINDINGS = 2
MAX_SINGLE_SHOWN = 3
_SINGLE_PREFIX = "gia_tri_"
_PERIOD_WORDS = ("tháng ", "quý ", "năm ", "ngày ", "tuần ")  # spoken period labels, capitalised as usual


def _period(text: str) -> str:
    """Period labels as a reader says them (prose only; `lines` keep the raw labels)."""
    return period_label(text)


def _show(facts: Facts, key: str, absolute: bool = False) -> str | None:
    """A key's value as the reader sees it: percent keys with one decimal, other numbers by `fmt`, names as is."""
    fact = facts.named.get(key)
    if fact is None:
        return None
    if isinstance(fact.value, str):
        return _period(fact.value)
    value = abs(fact.value) if absolute else fact.value
    if is_pct_key(key):
        return pct(value)
    return fmt(value) + ("%" if facts.rate and key.startswith(_SINGLE_PREFIX) else "")


def _fill(template: str, facts: Facts, absolute: tuple[str, ...] = (), **extra: str) -> str:
    """The template with each `{key}` filled; empty when any key is missing (the whole sentence is dropped)."""
    values: dict[str, str] = dict(extra)
    for key in {part.split("}")[0] for part in template.split("{")[1:]}:
        if key in values:
            continue
        shown = _show(facts, key, key in absolute)
        if shown is None:
            return ""
        values[key] = shown
    return template.format(**values)


def _metric(facts: Facts) -> str:
    return (facts.metric_vi or "giá trị").replace("{", "(").replace("}", ")")


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _opening(sentence: str, facts: Facts) -> str:
    """Opens a sentence with a capital; one that starts with an item name (T53f) gets "Mục " before the name instead,
    so the name keeps its spelling ("Mục office_furniture có ..."). A period label still reads "Tháng 8/2018 ...";
    so does a numeric label with its dimension name ("Giờ 5 có ...", T56h)."""
    if facts.label_prefix and sentence.startswith(facts.label_prefix + " "):
        return _capital(sentence)
    names = sorted({fact.value for key, fact in facts.named.items()
                    if key.startswith("muc_") and isinstance(fact.value, str) and fact.value}, key=len, reverse=True)
    for name in names:
        if sentence.startswith(name) and name[:1].islower() and not name.startswith(_PERIOD_WORDS):
            return "Mục " + sentence
    return _capital(sentence)


def _listing(facts: Facts) -> str:
    """T55b: every item in order with its value, for a question that asks for the items ("năm hệ điều hành nào")."""
    if not facts.danh_sach or not facts.ask_list:
        return ""
    mark = "%" if facts.rate else ""  # T57c: the facts bundle's rule: a rate reads with %, a count does not
    shown = ", ".join(f"{name} ({fmt(facts.values[name])}{mark})" if name in facts.values else name
                      for name in facts.danh_sach)
    return f"Gồm {fmt(len(facts.danh_sach))} mục theo thứ tự: {shown}."


def _without_names(facts: Facts) -> tuple[str, list[str]]:
    """T55b: no item-name column: say so and give the values only."""
    values = facts.named.get("cac_gia_tri")
    shown = values.value if values is not None and isinstance(values.value, str) else ""
    return f"Kết quả không có tên mục; chỉ có giá trị {shown}.", []


def _grouped(facts: Facts) -> tuple[str, list[str]]:
    conclusion, findings = _grouped_core(facts)
    listing = _listing(facts)
    return (f"{conclusion} {listing}".strip() if conclusion else listing), findings


def _grouped_core(facts: Facts) -> tuple[str, list[str]]:
    metric = facts.metric_vi.replace("{", "(").replace("}", ")")
    lowest = "chieu" in facts.named and facts.named["chieu"].value == "thap_nhat"
    if "tong" in facts.named and "ty_trong_1" in facts.named:
        about = f" về {metric}" if metric else ""
        if lowest:
            conclusion = _fill("{muc_1} thấp nhất" + about + " với {gia_tri_1}, chiếm {ty_trong_1}% trong tổng {tong}.",
                               facts)
            findings = [_fill("{muc_2} gấp {lan_1_2} lần {muc_1} ({gia_tri_1}).", facts)
                        or _fill("{muc_2} cao hơn {muc_1} {hon_1_2_pt}%.", facts),
                        _fill("Mục cao nhất là {muc_cuoi} ({gia_tri_cuoi}).", facts)]
            return conclusion, findings
        conclusion = _fill("{muc_1} dẫn đầu" + about + " với {gia_tri_1}, chiếm {ty_trong_1}% trong tổng {tong}.",
                           facts)
        if facts.named.get("so_muc_80") is not None and facts.named["so_muc_80"].value == 1:
            # One item already holds 80%: saying so again would repeat the conclusion.
            concentration = _fill("{so_muc_con_lai} mục còn lại cộng lại chỉ chiếm {ty_trong_con_lai}%.", facts)
        else:
            concentration = _fill("{so_muc_80} trong {so_muc} mục đã chiếm 80% tổng.", facts)
        findings = [_fill("{muc_1} gấp {lan_1_2} lần {muc_2} ({gia_tri_2}).", facts)
                    or _fill("{muc_1} cao hơn {muc_2} {hon_1_2_pt}%.", facts),
                    concentration or _fill("3 mục đầu chiếm {ty_trong_top3}% tổng.", facts)]
        return conclusion, findings
    if lowest:
        has = f" có {metric} thấp nhất" if metric else " thấp nhất"
        conclusion = _fill("{muc_1}" + has + " ({gia_tri_1}); cao nhất là {muc_cuoi} ({gia_tri_cuoi}).", facts)
        return conclusion, [_fill("Chênh lệch giữa cao nhất và thấp nhất là {chenh_lech}.", facts)]
    has = f" có {metric} cao nhất" if metric else " cao nhất"
    conclusion = _fill("{muc_1}" + has + " ({gia_tri_1}); thấp nhất là {muc_cuoi} ({gia_tri_cuoi}).", facts)
    return conclusion, [_fill("Chênh lệch giữa cao nhất và thấp nhất là {chenh_lech}.", facts)]


def _trend(facts: Facts) -> tuple[str, list[str]]:
    change = facts.named.get("chenh_diem_pt" if facts.rate else "ty_le_thay_doi")
    conclusion = ""
    if change is not None and not isinstance(change.value, str):
        rising = change.value >= 0
        direction = (_capital(_metric(facts)) + (" tăng" if rising else " giảm")
                     + " từ {gia_tri_dau} ({ky_dau}) " + ("lên" if rising else "xuống")
                     + " {gia_tri_cuoi} ({ky_cuoi}), tương ứng " + ("tăng" if rising else "giảm"))
        if facts.rate:
            conclusion = _fill(direction + " {chenh_diem_pt} điểm phần trăm.", facts, ("chenh_diem_pt",))
        else:
            conclusion = _fill(direction + " {ty_le_thay_doi}%.", facts, ("ty_le_thay_doi",))
    if facts.rate:
        last_step = _fill("{ky_cuoi} {tang_giam_ky_truoc} {chenh_diem_pt_ky_truoc} điểm phần trăm so với {ky_truoc}.",
                          facts, ("chenh_diem_pt_ky_truoc",))
    else:
        last_step = _fill("{ky_cuoi} {tang_giam_ky_truoc} {ty_le_ky_truoc}% so với {ky_truoc}.", facts,
                          ("ty_le_ky_truoc",))
    findings = [_fill("Cao nhất ở {ky_dinh} ({gia_tri_dinh}), thấp nhất ở {ky_day} ({gia_tri_day}).", facts), last_step]
    return conclusion, findings


def _comparison(facts: Facts) -> tuple[str, list[str]]:
    if facts.rate:
        conclusion = _fill("{muc_2} đạt {gia_tri_2}, {tang_giam} {chenh_diem_pt} điểm phần trăm so với {muc_1} "
                           "({gia_tri_1}).", facts, ("chenh_diem_pt",))
    else:
        conclusion = _fill("{muc_2} đạt {gia_tri_2}, {tang_giam} {ty_le_thay_doi}% so với {muc_1} ({gia_tri_1}).",
                           facts, ("ty_le_thay_doi",))
    return conclusion, [_fill("Chênh lệch tuyệt đối là {chenh_lech}.", facts, ("chenh_lech",))]


def _column_label(facts: Facts, column: str, number: int, meanings: dict[str, str], alone: bool) -> str:
    """T56i: the reader's name of a result column: the aggregate over its source column (traced through the SQL),
    the catalog meaning, the display name of the only metric, else "giá trị n". Never an identifier."""
    if column.startswith(_PLAIN_VALUE):
        return column
    if words := alias_words(facts.sql, column, meanings):
        return words
    meaning = display_name(meanings.get(column, ""))
    if meaning and not is_identifier(meaning, facts.columns):
        return meaning
    if alone and facts.metric_vi and not is_identifier(facts.metric_vi, facts.columns):
        return facts.metric_vi
    ordinal = _ORDINALS[min(number, len(_ORDINALS)) - 1]  # words: a digit would not pass the number check
    return f"{_PLAIN_VALUE} {ordinal}"


def _single(facts: Facts, meanings: dict[str, str] | None = None) -> tuple[str, list[str]]:
    keys = [key for key in facts.named if key.startswith(_SINGLE_PREFIX)][:MAX_SINGLE_SHOWN]
    if not keys:
        return "", []
    if len(keys) == 1 and facts.metric_vi:
        return f"{_capital(facts.metric_vi)}: {_show(facts, keys[0])}.", []
    parts = [f"{_column_label(facts, key[len(_SINGLE_PREFIX):], number, meanings or {}, len(keys) == 1)}: "
             f"{_show(facts, key)}" for number, key in enumerate(keys, start=1)]
    return "; ".join(parts) + ".", []


def _caution(facts: Facts, shape: str) -> str:
    notes = []
    if "ky_thieu" in facts.named:
        notes.append(_fill("{ky_thieu} có số liệu rất thấp ({so_ky_thieu} kỳ cuối), nhiều khả năng dữ liệu chưa đủ "
                           "nên không đưa vào so sánh.", facts))
    if facts.truncated:
        notes.append("danh sách đã được giới hạn, không phải toàn bộ dữ liệu.")
    if shape == "ranking" and "ty_trong_1" in facts.named:
        notes.append("Tỷ trọng tính trên các mục được liệt kê, không phải toàn bộ dữ liệu.")
    return " ".join(_capital(note) for note in notes if note)


def fallback_text(facts: Facts, shape: str, meanings: dict[str, str] | None = None) -> dict[str, Any]:
    """{ket_luan, phat_hien, luu_y, gia_thuyet}: the facts as a short analyst's answer, no model involved. A metric
    name that is an identifier is replaced (T56i), a missing one stays missing as before."""
    if facts.metric_vi and is_identifier(facts.metric_vi, facts.columns):
        facts = dataclasses.replace(facts, metric_vi=metric_words(facts, meanings or {}))
    named = facts.named
    if "khong_ten_muc" in named:
        conclusion, findings = _without_names(facts)
    elif "ky_dau" in named:
        conclusion, findings = _trend(facts)
    elif "tang_giam" in named:
        conclusion, findings = _comparison(facts)
    elif "muc_1" in named:
        conclusion, findings = _grouped(facts)
    elif any(key.startswith(_SINGLE_PREFIX) for key in named):
        conclusion, findings = _single(facts, meanings)
    else:
        conclusion, findings = "", []
    if not conclusion:
        # No keyed sentence could be written: the first lines, as before.
        head = facts.lines[:FALLBACK_FACTS - 1]
        return {"ket_luan": head[0] if head else "", "phat_hien": head[1:], "luu_y": "", "gia_thuyet": ""}
    # Each sentence opens with a capital, or with "Mục" before an item name; names keep their spelling.
    return {"ket_luan": _opening(conclusion, facts),
            "phat_hien": [_opening(item, facts) for item in findings if item][:MAX_FINDINGS],
            "luu_y": _caution(facts, shape), "gia_thuyet": ""}


# ---------------------------------------------------------------------------------------------------------------
# T56b: the fallback of V3: the same facts, with a sentence that points at the chart, and never a raw column name.

MAX_FINDINGS_V3 = 3
_PLAIN_VALUE = "giá trị"
_ORDINALS = ("thứ nhất", "thứ hai", "thứ ba", "thứ tư", "thứ năm")


def metric_words(facts: Facts, meanings: dict[str, str]) -> str:
    """What the value column is called: the display name (unless it is an identifier such as `total_cases`), then
    the SQL alias traced to its source column's catalog meaning ("tổng số ca"), then the meaning of the column,
    then "giá trị". Never an identifier."""
    shown = facts.metric_vi.strip()
    if shown and not is_identifier(shown, facts.columns):
        return shown
    if words := alias_words(facts.sql, facts.metric, meanings):
        return words
    own = display_name(meanings.get(facts.metric, ""))
    return own if own and not is_identifier(own, facts.columns) else _PLAIN_VALUE


def _unit(facts: Facts) -> str:
    return "%" if facts.rate else (f" {facts.don_vi}" if facts.don_vi else "")


def _value(facts: Facts, label: str) -> str:
    return fmt(facts.values[label]) + _unit(facts)


def _anchor_sentence(facts: Facts, vocab: ChartVocab) -> str:
    """"Cột A cao nhất với …; cột B thấp nhất với …" (the words follow the kind of chart); empty when there is nothing
    to set apart."""
    top, low = trend_extremes(facts)
    if not top or not low or len(top) == len(facts.values) or top[0] == low[0]:
        return ""
    high, lowest = top[0], low[0]
    element = vocab.element
    if vocab.kind in _TIME_KINDS:
        return (f"{_capital(element)} đạt đỉnh ở {_period(high)} với {_value(facts, high)} và chạm đáy ở "
                f"{_period(lowest)} với {_value(facts, lowest)}.")
    high_word, low_word = _EXTREME_WORDS.get(vocab.kind, ("cao nhất", "thấp nhất"))
    if vocab.kind == NO_CHART:
        return (f"Trong bảng kết quả, dòng {_period(high)} cao nhất với {_value(facts, high)}; dòng {_period(lowest)} "
                f"thấp nhất với "
                f"{_value(facts, lowest)}.")
    return (f"{_capital(element)} {_period(high)} {high_word} với {_value(facts, high)}; {element} {_period(lowest)} "
            f"{low_word} với "
            f"{_value(facts, lowest)}.")


def _single_v3(facts: Facts, vocab: ChartVocab, meanings: dict[str, str]) -> tuple[str, list[str]]:
    keys = [key for key in facts.named if key.startswith(_SINGLE_PREFIX)][:MAX_SINGLE_SHOWN]
    if not keys:
        return "", []
    parts = [(_column_label(facts, key[len(_SINGLE_PREFIX):], number, meanings, len(keys) == 1), _show(facts, key))
             for number, key in enumerate(keys, start=1)]
    if len(parts) == 1:  # the reader sees only the number: state it, no word about the layout (T56i)
        label, shown = parts[0]
        return f"{_capital(label)}: {shown}.", []
    return "; ".join(f"{_capital(label)}: {shown}" for label, shown in parts) + ".", []


def fallback_text_v3(facts: Facts, shape: str, vocab: ChartVocab,
                     meanings: dict[str, str] | None = None) -> dict[str, Any]:
    """{ket_luan, phat_hien, luu_y, gia_thuyet} for V3: V2's facts-only sentences, a sentence that names the visible
    element of the chart, every item listed as in T55, and no raw column name."""
    meanings = meanings or {}
    facts = dataclasses.replace(facts, metric_vi=metric_words(facts, meanings))
    named = facts.named
    if "khong_ten_muc" in named:
        conclusion, findings = _without_names(facts)
    elif "ky_dau" in named:
        conclusion, findings = _trend(facts)
    elif "tang_giam" in named:
        conclusion, findings = _comparison(facts)
    elif "muc_1" in named:
        conclusion, findings = _grouped(facts)
    elif any(key.startswith(_SINGLE_PREFIX) for key in named):
        conclusion, findings = _single_v3(facts, vocab, meanings)
    else:
        conclusion, findings = "", []
    if not conclusion:
        context = leak_context(facts, None)
        head = [line for line in facts.lines[:FALLBACK_FACTS - 1] if not leak_reason(line, context)]
        return {"ket_luan": head[0] if head else "", "phat_hien": head[1:], "luu_y": "", "gia_thuyet": ""}
    anchor = _anchor_sentence(facts, vocab) if "khong_ten_muc" not in named else ""
    if anchor:  # the sentence about the extremes says what "Cao nhất ở …, thấp nhất ở …" said
        findings = [item for item in findings if not item.startswith("Cao nhất ở")]
    findings = ([anchor] if anchor else []) + [item for item in findings if item]
    return {"ket_luan": _opening(conclusion, facts),
            "phat_hien": [_opening(item, facts) for item in findings][:MAX_FINDINGS_V3],
            "luu_y": _caution(facts, shape), "gia_thuyet": ""}
