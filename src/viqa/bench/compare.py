from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, time
from decimal import Decimal
from numbers import Number
from typing import Any, NamedTuple

from viqa.contracts import ExecutionResult


class Comparison(NamedTuple):
    match: bool
    strict_match: bool
    reason: str
    equiv_match: bool = False  # T39: third level; equiv_match is always True when match is


def normalize_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (Number, Decimal)):
        number = float(value)
        if math.isnan(number):
            return "NaN"
        rounded = round(number, 2)
        return 0.0 if rounded == 0 else rounded
    if isinstance(value, datetime):
        if value.tzinfo is None and value.time() == time(0, 0):
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, str):
        return value.strip()
    return str(value)


def _normalized_rows(result: ExecutionResult) -> list[tuple[Any, ...]]:
    return [tuple(normalize_value(value) for value in row) for row in result.rows]


def _projection(rows: list[tuple[Any, ...]], indices: tuple[int, ...], ordered: bool) -> Any:
    projected = [tuple(row[index] for index in indices) for row in rows]
    return projected if ordered else Counter(projected)


_MONTH_START = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])-01(?: 00:00:00)?$")
_YEAR_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_YEAR_START = re.compile(r"^(\d{4})-01-01(?: 00:00:00)?$")
_PLAIN_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")


def _alternatives(values: list[Any]) -> list[list[Any]]:
    """Value lists a column may be read as (the column itself first): month label, month number, year number."""
    alternatives: list[list[Any]] = [values]
    present = [value for value in values if value is not None]
    if not present or not all(isinstance(value, str) for value in present):
        return alternatives
    month_parts = []
    for value in present:
        found = _MONTH_START.match(value) or _YEAR_MONTH.match(value)
        if found is None:
            break
        month_parts.append((found.group(1), found.group(2)))
    else:
        alternatives.append([None if value is None else value[:7] for value in values])
        if len({year for year, _ in month_parts}) == 1:
            alternatives.append([None if value is None else float(int(value[5:7])) for value in values])
    if all(_PLAIN_NUMBER.match(value) for value in present):
        alternatives.append([None if value is None else float(value) for value in values])
    if all(_YEAR_START.match(value) for value in present):
        alternatives.append([None if value is None else float(int(value[:4])) for value in values])
    return alternatives


_DATE_NAME_PARTS = ("thang", "month", "nam", "year")
_DATE_NAME_CALLS = ("month(", "year(", "extract", "date_part", "strftime", "date_trunc")


def _names_a_date_part(name: str) -> bool:
    folded = unicodedata.normalize("NFD", name.lower().replace("đ", "d"))
    folded = "".join(char for char in folded if not unicodedata.combining(char))
    return any(part in folded for part in _DATE_NAME_PARTS + _DATE_NAME_CALLS)


def _is_number_reading(values: list[Any]) -> bool:
    return any(value is not None for value in values) and all(
        value is None or isinstance(value, float) for value in values
    )


def _match_columns(
    gold_rows: list[tuple[Any, ...]],
    pred_rows: list[tuple[Any, ...]],
    gold_count: int,
    pred_count: int,
    ordered: bool,
    equivalent: bool = False,
    gold_names: list[str] | None = None,
    pred_names: list[str] | None = None,
) -> tuple[bool, str]:
    """Column matching shared by match and equiv_match; equivalent=True lets columns match through readings."""

    def readings(rows: list[tuple[Any, ...]], count: int) -> list[list[list[Any]]]:
        columns = []
        for index in range(count):
            values = [row[index] for row in rows]
            columns.append(_alternatives(values) if equivalent else [values])
        return columns

    def signature(values: list[Any]) -> Any:
        return values if ordered else Counter(values)

    def number_reading_allowed(
        gold_index: int, gold_alt: int, gold_values: list[Any], pred_index: int, pred_alt: int, pred_values: list[Any]
    ) -> bool:
        # A month/year number read from a date may only meet a plain number column that is named like a date part.
        if pred_alt > 0 and _is_number_reading(pred_values) and gold_alt == 0 and _is_number_reading(gold_values):
            return _names_a_date_part((gold_names or [""] * gold_count)[gold_index])
        if gold_alt > 0 and _is_number_reading(gold_values) and pred_alt == 0 and _is_number_reading(pred_values):
            return _names_a_date_part((pred_names or [""] * pred_count)[pred_index])
        return True

    gold_readings, pred_readings = readings(gold_rows, gold_count), readings(pred_rows, pred_count)
    candidates: list[list[tuple[int, int, int]]] = []
    for gold_index in range(gold_count):
        choices = []
        for pred_index in range(pred_count):
            for gold_alt, gold_values in enumerate(gold_readings[gold_index]):
                for pred_alt, pred_values in enumerate(pred_readings[pred_index]):
                    if equivalent and not number_reading_allowed(
                        gold_index, gold_alt, gold_values, pred_index, pred_alt, pred_values
                    ):
                        continue
                    if signature(gold_values) == signature(pred_values):
                        choices.append((pred_index, gold_alt, pred_alt))
        if not choices:
            return False, "Không có phép ghép cột khớp"
        candidates.append(choices)

    attempts = 0
    mapping: list[tuple[int, int, int]] = []

    def verify() -> bool:
        gold_view = [
            tuple(gold_readings[index][mapping[index][1]][row] for index in range(gold_count))
            for row in range(len(gold_rows))
        ]
        pred_view = [
            tuple(pred_readings[pred][alt][row] for pred, _, alt in mapping) for row in range(len(pred_rows))
        ]
        return signature(gold_view) == signature(pred_view)

    def search() -> bool:
        nonlocal attempts
        if len(mapping) == gold_count:
            attempts += 1
            if attempts > 10_000:
                return False
            if not equivalent:
                return _projection(gold_rows, tuple(range(gold_count)), ordered) == _projection(
                    pred_rows, tuple(item[0] for item in mapping), ordered
                )
            return verify()
        for candidate in candidates[len(mapping)]:
            if any(candidate[0] == used[0] for used in mapping):
                continue
            mapping.append(candidate)
            if search():
                return True
            mapping.pop()
            if attempts > 10_000:
                return False
        return False

    if search():
        return True, ""
    return False, "Vượt quá 10 000 phép ghép cột" if attempts > 10_000 else "Các dòng không khớp sau khi ghép cột"


def _numeric_row(row: tuple[Any, ...]) -> bool:
    return all(isinstance(value, float) for value in row)


def _transposed(gold_rows: list[tuple[Any, ...]], pred_rows: list[tuple[Any, ...]], pred_columns: int) -> bool:
    """E2: one gold row of k numbers against k prediction rows (or the reverse); never used when ordered."""
    if len(gold_rows) == 1 and len(gold_rows[0]) >= 2 and _numeric_row(gold_rows[0]):
        k = len(gold_rows[0])
        if len(pred_rows) != k:
            return False
        target = Counter(gold_rows[0])
        return any(
            Counter(row[index] for row in pred_rows) == target for index in range(pred_columns)
        )
    if len(pred_rows) == 1 and pred_columns >= 2 and _numeric_row(pred_rows[0]):
        k = pred_columns
        if len(gold_rows) != k or any(len(row) != 1 or not _numeric_row(row) for row in gold_rows):
            return False
        return Counter(row[0] for row in gold_rows) == Counter(pred_rows[0])
    return False


def _full_name_match(
    gold: ExecutionResult,
    pred: ExecutionResult,
    gold_rows: list[tuple[Any, ...]],
    pred_rows: list[tuple[Any, ...]],
    ordered: bool,
) -> bool:
    """Two gold text columns a, b may be answered by one column holding 'a b' or 'b a' on every row."""
    gold_count, pred_count = len(gold.columns), len(pred.columns)
    if len(gold_rows) != len(pred_rows) or not gold_rows or gold_count < 2:
        return False

    def is_text(rows: list[tuple[Any, ...]], index: int) -> bool:
        return all(isinstance(row[index], str) for row in rows)

    for first in range(gold_count):
        for second in range(first + 1, gold_count):
            if not (is_text(gold_rows, first) and is_text(gold_rows, second)):
                continue
            joined = [f"{row[first]} {row[second]}" for row in gold_rows]
            reverse = {f"{row[second]} {row[first]}": f"{row[first]} {row[second]}" for row in gold_rows}
            kept = [index for index in range(gold_count) if index not in (first, second)]
            reduced_gold = [
                (*(row[index] for index in kept), name) for row, name in zip(gold_rows, joined, strict=True)
            ]
            reduced_names = [gold.columns[index] for index in kept] + ["ho_ten"]
            for pred_index in range(pred_count):
                if not is_text(pred_rows, pred_index):
                    continue
                canonical = [
                    (*row[:pred_index], reverse.get(row[pred_index], row[pred_index]), *row[pred_index + 1 :])
                    for row in pred_rows
                ]
                if _match_columns(
                    reduced_gold, canonical, len(reduced_names), pred_count, ordered, True,
                    reduced_names, list(pred.columns),
                )[0]:
                    return True
    return False


def _equivalent(
    gold: ExecutionResult,
    pred: ExecutionResult,
    gold_rows: list[tuple[Any, ...]],
    pred_rows: list[tuple[Any, ...]],
    ordered: bool,
) -> str:
    """Reason of the first equivalence that holds, or an empty string."""
    gold_count, pred_count = len(gold.columns), len(pred.columns)
    if len(gold_rows) == len(pred_rows) and gold_count <= pred_count and gold_count > 0:
        if _match_columns(
            gold_rows, pred_rows, gold_count, pred_count, ordered, True, list(gold.columns), list(pred.columns)
        )[0]:
            return "tương đương: tháng"
    if _full_name_match(gold, pred, gold_rows, pred_rows, ordered):
        return "tương đương: ghép họ tên"
    if not ordered and gold_count > 0 and _transposed(gold_rows, pred_rows, pred_count):
        return "tương đương: chuyển vị"
    return ""


def compare_results(gold: ExecutionResult, pred: ExecutionResult | None, ordered: bool) -> Comparison:
    if pred is None:
        return Comparison(False, False, "Không có kết quả dự đoán")
    if pred.error:
        return Comparison(False, False, f"Kết quả dự đoán có lỗi: {pred.error}")
    if pred.truncated:
        return Comparison(False, False, "Kết quả dự đoán bị cắt")
    gold_rows, pred_rows = _normalized_rows(gold), _normalized_rows(pred)
    gold_count, pred_count = len(gold.columns), len(pred.columns)
    if len(gold.rows) != len(pred.rows):
        reason = "Khác số dòng"
    elif gold_count > pred_count:
        reason = "Dự đoán thiếu cột"
    else:
        matched, reason = _match_columns(gold_rows, pred_rows, gold_count, pred_count, ordered)
        if matched:
            return Comparison(True, gold_count == pred_count, "", True)
    equivalence = _equivalent(gold, pred, gold_rows, pred_rows, ordered)
    if equivalence:
        return Comparison(False, False, equivalence, True)
    return Comparison(False, False, reason)
