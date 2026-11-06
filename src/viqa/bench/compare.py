from __future__ import annotations

import math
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


def compare_results(gold: ExecutionResult, pred: ExecutionResult | None, ordered: bool) -> Comparison:
    if pred is None:
        return Comparison(False, False, "Không có kết quả dự đoán")
    if pred.error:
        return Comparison(False, False, f"Kết quả dự đoán có lỗi: {pred.error}")
    if pred.truncated:
        return Comparison(False, False, "Kết quả dự đoán bị cắt")
    if len(gold.rows) != len(pred.rows):
        return Comparison(False, False, "Khác số dòng")
    if len(gold.columns) > len(pred.columns):
        return Comparison(False, False, "Dự đoán thiếu cột")
    gold_rows, pred_rows = _normalized_rows(gold), _normalized_rows(pred)
    gold_count, pred_count = len(gold.columns), len(pred.columns)
    candidates: list[list[int]] = []
    for gold_index in range(gold_count):
        gold_values = [row[gold_index] for row in gold_rows]
        gold_signature = gold_values if ordered else Counter(gold_values)
        choices = []
        for pred_index in range(pred_count):
            pred_values = [row[pred_index] for row in pred_rows]
            pred_signature = pred_values if ordered else Counter(pred_values)
            if gold_signature == pred_signature:
                choices.append(pred_index)
        if not choices:
            return Comparison(False, False, "Không có phép ghép cột khớp")
        candidates.append(choices)

    attempts = 0
    mapping: list[int] = []

    def search() -> bool:
        nonlocal attempts
        if len(mapping) == gold_count:
            attempts += 1
            if attempts > 10_000:
                return False
            return _projection(gold_rows, tuple(range(gold_count)), ordered) == _projection(
                pred_rows, tuple(mapping), ordered
            )
        for candidate in candidates[len(mapping)]:
            if candidate in mapping:
                continue
            mapping.append(candidate)
            if search():
                return True
            mapping.pop()
            if attempts > 10_000:
                return False
        return False

    matched = search()
    if not matched:
        reason = "Vượt quá 10 000 phép ghép cột" if attempts > 10_000 else "Các dòng không khớp sau khi ghép cột"
        return Comparison(False, False, reason)
    strict = gold_count == pred_count
    return Comparison(True, strict, "")
