from viqa.bench.compare import compare_results
from viqa.contracts import ExecutionResult

GOLD_COLS = ["first_name", "last_name"]
GOLD = [("Anne", "Dodsworth"), ("Bob", "Lee")]


def result(columns, rows):
    return ExecutionResult(columns=columns, rows=[list(row) for row in rows], row_count=len(rows))


def compare(gold_cols, gold_rows, pred_cols, pred_rows, ordered=False):
    return compare_results(result(gold_cols, gold_rows), result(pred_cols, pred_rows), ordered)


def test_joined_full_name_is_equivalent():
    comparison = compare(GOLD_COLS, GOLD, ["ho_ten"], [("Anne Dodsworth",), ("Bob Lee",)])
    assert comparison.equiv_match and not comparison.match and not comparison.strict_match
    assert comparison.reason == "tương đương: ghép họ tên"


def test_joined_full_name_reversed_order_is_equivalent():
    comparison = compare(GOLD_COLS, GOLD, ["ho_ten"], [("Dodsworth Anne",), ("Bob Lee",)])
    assert comparison.equiv_match and not comparison.match
    assert comparison.reason == "tương đương: ghép họ tên"


def test_one_wrong_name_fails():
    comparison = compare(GOLD_COLS, GOLD, ["ho_ten"], [("Anne Dodsworth",), ("Bob Smith",)])
    assert not comparison.equiv_match


def test_join_without_space_fails():
    comparison = compare(GOLD_COLS, GOLD, ["ho_ten"], [("AnneDodsworth",), ("Bob Lee",)])
    assert not comparison.equiv_match


def test_three_gold_columns_with_number():
    cols = ["first_name", "last_name", "so_don"]
    gold = [("Anne", "Dodsworth", 5), ("Bob", "Lee", 3)]
    good = compare(cols, gold, ["ten", "n"], [("Anne Dodsworth", 5), ("Bob Lee", 3)])
    bad = compare(cols, gold, ["ten", "n"], [("Anne Dodsworth", 5), ("Bob Lee", 4)])
    assert good.equiv_match and not good.match
    assert not bad.equiv_match


def test_ordered_rows_must_keep_order():
    assert compare(GOLD_COLS, GOLD, ["ho_ten"], [("Anne Dodsworth",), ("Bob Lee",)], ordered=True).equiv_match
    assert not compare(GOLD_COLS, GOLD, ["ho_ten"], [("Bob Lee",), ("Anne Dodsworth",)], ordered=True).equiv_match


def test_plain_match_unchanged():
    comparison = compare(GOLD_COLS, GOLD, GOLD_COLS, GOLD)
    assert comparison.match and comparison.strict_match and comparison.reason == ""
