from datetime import date, datetime
from decimal import Decimal

import pytest

from viqa.bench.compare import compare_results, normalize_value
from viqa.contracts import ExecutionResult


def result(columns, rows, *, truncated=False, error=None):
    return ExecutionResult(columns=columns, rows=rows, row_count=len(rows), truncated=truncated, error=error)


def test_compare_ignores_column_names_order_and_allows_extra_prediction_columns():
    gold = result(["a", "b"], [[1, "x"], [2, "y"]])
    pred = result(["renamed_b", "extra", "renamed_a"], [["x", 9, 1], ["y", 8, 2]])
    comparison = compare_results(gold, pred, ordered=False)
    assert comparison.match is True
    assert comparison.strict_match is False


@pytest.mark.parametrize(
    ("pred", "reason_part"),
    [
        (result([], [[], []]), "cột"),
        (result(["a"], [[1]]), "dòng"),
        (result(["a"], [[1], [3]]), "khớp"),
        (result(["a"], [[1]]), "dòng"),
    ],
)
def test_compare_rejects_missing_columns_rows_and_values(pred, reason_part):
    gold = result(["a"], [[1], [1]])
    comparison = compare_results(gold, pred, ordered=False)
    assert comparison.match is False
    assert reason_part in comparison.reason


def test_compare_ordered_and_unordered_rows():
    gold = result(["a"], [[1], [2]])
    pred = result(["x"], [[2], [1]])
    assert compare_results(gold, pred, ordered=False).match
    assert not compare_results(gold, pred, ordered=True).match


def test_compare_counts_duplicate_rows_in_multiset():
    gold = result(["a"], [[1], [1], [2]])
    pred = result(["x"], [[1], [2], [2]])
    assert not compare_results(gold, pred, ordered=False).match


def test_value_normalization_contract():
    assert normalize_value(Decimal("137.04")) == normalize_value(137.0415857)
    assert normalize_value(5) == normalize_value(5.0)
    assert normalize_value(datetime(2018, 1, 1)) == normalize_value(date(2018, 1, 1))
    assert normalize_value(" SP ") == normalize_value("SP")
    assert normalize_value("sp") != normalize_value("SP")
    assert normalize_value(None) is None
    assert normalize_value(None) != normalize_value(0)


def test_compare_backtracks_ambiguous_column_mapping():
    gold = result(["a", "b"], [[1, 1], [2, 2]])
    pred = result(["x", "y", "z"], [[1, 2, 1], [2, 1, 2]])
    assert compare_results(gold, pred, ordered=False).match


def test_compare_rejects_truncated_or_error_prediction():
    gold = result(["a"], [[1]])
    assert not compare_results(gold, result(["a"], [[1]], truncated=True), False).match
    assert not compare_results(gold, result([], [], error="boom"), False).match
