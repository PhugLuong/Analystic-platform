import json
import os
from datetime import date, datetime

import pytest

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

from viqa.bench.__main__ import main
from viqa.bench.cases import BenchCase
from viqa.bench.compare import compare_results
from viqa.bench.metrics import render_summary_md, summarize
from viqa.bench.runner import OracleLLM, run_benchmark
from viqa.config import Settings
from viqa.contracts import ExecutionResult

SETTINGS = Settings(max_repairs=1, row_limit=1000, query_timeout_s=5, planner=False)


def result(columns, rows):
    return ExecutionResult(columns=columns, rows=[list(row) for row in rows], row_count=len(rows))


def compare(gold_rows, pred_rows, ordered=False, gold_cols=None, pred_cols=None):
    gold = result(gold_cols or [f"g{i}" for i in range(len(gold_rows[0]))], gold_rows)
    pred = result(pred_cols or [f"p{i}" for i in range(len(pred_rows[0]))], pred_rows)
    return compare_results(gold, pred, ordered)


# 1. months, equivalent
def test_month_number_vs_month_start_datetime():
    comparison = compare([(12,)], [(datetime(2024, 12, 1), 172233700)], gold_cols=["thang"])
    assert comparison.equiv_match and not comparison.match
    assert comparison.reason == "tương đương: tháng"


def test_month_number_needs_a_date_part_name():
    assert not compare([(5,)], [(date(2018, 5, 1), 4.1)], gold_cols=["diem_danh_gia"]).equiv_match
    assert not compare([(12,)], [(date(2024, 12, 1), 57)], gold_cols=["so_don"]).equiv_match
    assert compare([(12,)], [(date(2024, 12, 1), 57)], gold_cols=["Tháng"]).equiv_match
    assert compare([(12,)], [(date(2024, 12, 1), 57)], gold_cols=["month(order_date)"]).equiv_match
    assert compare([(2017,)], [(date(2017, 1, 1),)], gold_cols=["nam"]).equiv_match
    assert not compare([(2017,)], [(date(2017, 1, 1),)], gold_cols=["so_luong"]).equiv_match


def test_month_label_vs_date():
    assert compare([("2017-11",)], [(date(2017, 11, 1), 7544)]).equiv_match


# 2. months, wrong
def test_wrong_month_does_not_match():
    assert not compare([(12,)], [(datetime(2024, 11, 1),)], gold_cols=["thang"]).equiv_match


def test_month_numbers_of_several_years_are_not_equivalent():
    comparison = compare([(12,), (12,)], [(date(2023, 12, 1),), (date(2024, 12, 1),)], gold_cols=["thang"])
    assert not comparison.equiv_match


def test_month_label_of_several_years_still_matches_labels():
    assert compare([("2023-12",), ("2024-12",)], [(date(2023, 12, 1),), (date(2024, 12, 1),)]).equiv_match


def test_non_month_start_date_is_not_a_month():
    assert not compare([(12,)], [(date(2024, 12, 15),)], gold_cols=["thang"]).equiv_match


# 3. years
def test_year_vs_year_start_date():
    assert compare([(2017,)], [(date(2017, 1, 1),)], gold_cols=["year"]).equiv_match
    assert not compare([(2017,)], [(date(2017, 6, 1),)], gold_cols=["year"]).equiv_match


# 4. transposition
GOLD_ROW = [(5002516.28, 3560716.51)]
PRED_ROWS = [("Cuối tuần", 5002516.28), ("Ngày thường", 3560716.51)]


def test_one_row_transposed_to_label_value_rows():
    comparison = compare(GOLD_ROW, PRED_ROWS)
    assert comparison.equiv_match and not comparison.match
    assert comparison.reason == "tương đương: chuyển vị"


def test_transposed_wrong_number_or_ordered_does_not_apply():
    assert not compare(GOLD_ROW, [("Cuối tuần", 5002516.28), ("Ngày thường", 1.0)]).equiv_match
    assert not compare(GOLD_ROW, PRED_ROWS, ordered=True).equiv_match


def test_reverse_transposition():
    gold = [(5002516.28,), (3560716.51,)]
    assert compare(gold, GOLD_ROW).equiv_match
    assert not compare(gold, GOLD_ROW, ordered=True).equiv_match
    assert not compare(gold, [(5002516.28, 1.0)]).equiv_match


def test_transposition_needs_numeric_gold():
    assert not compare([("a", 1.0)], [("x", 1.0), ("y", 2.0)]).equiv_match


# 5. match and strict_match unchanged
def test_match_implies_equiv_and_strict_unchanged():
    exact = compare([(1, "x"), (2, "y")], [(1, "x"), (2, "y")])
    assert (exact.match, exact.strict_match, exact.equiv_match) == (True, True, True)
    extra = compare([(1,), (2,)], [(1, "x"), (2, "y")])
    assert (extra.match, extra.strict_match, extra.equiv_match) == (True, False, True)
    wrong = compare([(1,)], [(2,)])
    assert (wrong.match, wrong.strict_match, wrong.equiv_match) == (False, False, False)
    assert wrong.reason


def test_error_paths_keep_reasons():
    gold = result(["a"], [[1]])
    assert compare_results(gold, None, False).equiv_match is False
    assert compare_results(gold, ExecutionResult(error="boom"), False).equiv_match is False
    assert compare_results(gold, result([], [[]]), False).reason == "Dự đoán thiếu cột"


# 6. runner
def test_runner_stores_values_and_equiv(catalog, tmp_path):
    cases = [BenchCase(id="q1", question="Bao nhiêu sản phẩm?", group="single_table", split="dev",
                       gold_sql="SELECT COUNT(*) AS n FROM products")]
    run_benchmark(cases, catalog, lambda item: OracleLLM(item), SETTINGS, tmp_path / "run",
                  meta={"model": "fake", "cases_sha256": "c", "prompt_sha256": {}, "split": "dev"})
    record = json.loads((tmp_path / "run" / "cases.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert record["correct_equiv"] is True
    assert record["gold_values"] == record["pred_values"] and len(record["gold_values"]) == 1
    assert record["gold_columns_out"] == ["n"] and record["pred_columns_out"] == ["n"]
    assert record["values_truncated"] is False


def test_runner_truncates_stored_values_to_200_rows(catalog, tmp_path):
    sql = (
        "SELECT a.product_id AS x, b.product_id AS y, c.product_id AS z, d.product_id AS w, "
        "e.product_id AS v, f.product_id AS u FROM products a, products b, products c, products d, "
        "products e, products f"
    )
    cases = [BenchCase(id="big", question="Liệt kê?", group="single_table", split="dev", gold_sql=sql)]
    run_benchmark(cases, catalog, lambda item: OracleLLM(item), SETTINGS, tmp_path / "run",
                  meta={"model": "fake", "cases_sha256": "c", "prompt_sha256": {}, "split": "dev"})
    record = json.loads((tmp_path / "run" / "cases.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert len(record["gold_values"]) == 200 and len(record["pred_values"]) == 200
    assert record["values_truncated"] is True
    assert record["correct"] is True


# 7. rescore
CASES_YAML = """version: 1
cases:
- id: month
  question: Tháng nào bán nhiều nhất?
  group: single_table
  split: dev
  gold_sql: SELECT 12 AS m
- id: nokeep
  question: Câu cũ?
  group: single_table
  split: dev
  gold_sql: SELECT 1
- id: cut
  question: Câu cắt?
  group: single_table
  split: dev
  gold_sql: SELECT 1
"""


def _record(case_id, **extra):
    base = {
        "id": case_id, "split": "dev", "group": "single_table", "difficulty": "easy", "ordered": False,
        "gold_sql": "SELECT 1", "executed": True, "in_scope_pred": True, "correct": False,
        "correct_strict": False, "compare_reason": "Không có phép ghép cột khớp",
    }
    base.update(extra)
    return base


def _write_run(path):
    path.mkdir()
    records = [
        _record("month", gold_values=[[12.0]], gold_columns_out=["thang"],
                pred_values=[["2024-12-01", 5.0]], pred_columns_out=["d", "v"]),
        _record("nokeep"),
        _record("cut", gold_values=[[1.0]], pred_values=[[1.0]], gold_columns_out=["a"], pred_columns_out=["a"],
                values_truncated=True),
    ]
    (path / "cases.jsonl").write_text("".join(json.dumps(item) + "\n" for item in records), encoding="utf-8")


def test_rescore_updates_records_with_values_and_keeps_others(tmp_path, capsys):
    run = tmp_path / "run"
    _write_run(run)
    cases = tmp_path / "cases.yaml"
    cases.write_text(CASES_YAML, encoding="utf-8")
    original = (run / "cases.jsonl").read_text(encoding="utf-8")
    assert main(["rescore", "--run", str(run), "--cases", str(cases)]) == 0
    assert "bỏ qua 2" in capsys.readouterr().out
    assert (run / "cases.jsonl.bak").read_text(encoding="utf-8") == original
    records = {json.loads(line)["id"]: json.loads(line)
               for line in (run / "cases.jsonl").read_text(encoding="utf-8").splitlines()}
    assert records["month"]["correct_equiv"] is True and records["month"]["correct"] is False
    assert records["month"]["compare_reason"] == "tương đương: tháng"
    assert records["nokeep"] == _record("nokeep")
    assert "correct_equiv" not in records["nokeep"]
    assert records["cut"] == _record("cut", gold_values=[[1.0]], pred_values=[[1.0]], gold_columns_out=["a"],
                                     pred_columns_out=["a"], values_truncated=True)
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    assert summary["overall"]["ea_equiv"] == pytest.approx(1 / 3)
    assert "EA tương đương" in (run / "summary.md").read_text(encoding="utf-8")


# 8. summarize on old records
def test_summarize_old_records_without_correct_equiv(tmp_path):
    run = tmp_path / "old"
    run.mkdir()
    records = [_record("a", correct=True, correct_strict=True), _record("b"), _record("c", correct=True)]
    (run / "cases.jsonl").write_text("".join(json.dumps(item) + "\n" for item in records), encoding="utf-8")
    summary = summarize(run)
    assert summary["overall"]["ea_equiv"] == summary["overall"]["ea"] == pytest.approx(2 / 3)
    assert all(bucket["ea_equiv"] == bucket["ea"] for bucket in summary["by_group"].values())
    assert "EA tương đương" in render_summary_md(summary)
