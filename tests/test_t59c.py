from __future__ import annotations

from pathlib import Path

from viqa.bench.compare import compare_results
from viqa.contracts import ColumnInfo, ExecutionResult, SchemaContext, TableInfo
from viqa.planner import planner_prompt

NEW_LINE = (
    '  Nếu câu hỏi tự định nghĩa chỉ số (trong ngoặc, hoặc sau "là", "tức là", "tính bằng", "được tính là") '
    'và các thành phần của định nghĩa có cột tương ứng trong lược đồ, thì dùng định nghĩa đó và không chọn '
    '"out_of_scope", kể cả khi tên chỉ số (ví dụ lợi nhuận) không có cột riêng.'
)
ANCHOR = "Đối chiếu từng chỉ số với các cột trong lược đồ trước khi kết luận."


def result(columns, rows):
    return ExecutionResult(columns=columns, rows=[list(row) for row in rows], row_count=len(rows))


def test_planner_md_has_definition_line_right_after_anchor():
    import viqa

    text = (Path(viqa.__file__).parent / "prompts" / "planner.md").read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines.count(NEW_LINE) == 1
    index = lines.index(NEW_LINE)
    assert lines[index - 1].lstrip().startswith(ANCHOR)


def test_rendered_planner_prompt_contains_line():
    schema = SchemaContext(tables=[TableInfo(name="t", columns=[ColumnInfo(name="a", dtype="INTEGER")])])
    assert NEW_LINE.strip() in planner_prompt(schema)


GOLD_ROWS = [(2016.0, 329.0), (2017.0, 45101.0)]
PRED_ROWS = [("2016", 329.0), ("2017", 45101.0)]


def test_text_year_matches_numeric_year_as_equivalent_only():
    cmp = compare_results(result(["nam", "so_don"], GOLD_ROWS), result(["year", "order_count"], PRED_ROWS), False)
    assert cmp.match is False and cmp.strict_match is False and cmp.equiv_match is True
    assert cmp.reason == "tương đương: tháng"


def test_text_number_not_matched_when_gold_name_is_not_date_part():
    cmp = compare_results(result(["ma_vung", "so_don"], GOLD_ROWS), result(["year", "order_count"], PRED_ROWS), False)
    assert cmp.equiv_match is False


def test_zip_like_text_not_matched_to_number_column():
    cmp = compare_results(result(["ma"], [(1310.0,)]), result(["ma"], [("01310",)]), False)
    assert cmp.equiv_match is False


def test_existing_month_year_and_transpose_cases_still_pass():
    cmp = compare_results(result(["thang"], [(1.0,), (2.0,)]), result(["m"], [("2017-01-01",), ("2017-02-01",)]), False)
    assert cmp.equiv_match is True and cmp.match is False
    cmp = compare_results(result(["nam"], [(2017.0,)]), result(["y"], [("2017-01-01",)]), False)
    assert cmp.equiv_match is True
    cmp = compare_results(result(["a", "b"], [(1.0, 2.0)]), result(["v"], [(1.0,), (2.0,)]), False)
    assert cmp.equiv_match is True and cmp.reason == "tương đương: chuyển vị"
