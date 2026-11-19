"""T57a: answer_match (rules 1-8 of planning/tasks/T57a.md), the `answer:` blocks and `ext-rescore`."""
from __future__ import annotations

import json
import os
import random
from pathlib import Path

import duckdb
import pytest
import yaml

from viqa.bench.__main__ import _parser
from viqa.bench.answer_match import AnswerSpec, answer_match
from viqa.bench.compare import compare_results
from viqa.bench.ext_eval import ExtCase, last_clean_records, load_ext_cases, rescore_run
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import ExecutionResult


def res(columns, rows, **extra):
    return ExecutionResult(columns=columns, rows=[list(row) for row in rows], row_count=len(rows), **extra)


def match(gold, pred, **spec):
    return answer_match(gold, pred, AnswerSpec.from_dict(spec))


# ---------------------------------------------------------------------------------------------------------------
# Rule 1: precision follows the gold

def test_rule1_rounding_to_the_gold_precision():
    gold = res(["k", "v"], [("a", 4554.0), ("b", 10.0)])
    assert match(gold, res(["k", "v"], [("a", 4554.07), ("b", 10.2)])).match
    assert "làm tròn" in match(gold, res(["k", "v"], [("a", 4554.07), ("b", 10.2)])).reason
    assert not match(gold, res(["k", "v"], [("a", 4554.6), ("b", 10.0)])).match  # d = 0: off by 0.6
    two = res(["v"], [(7.01,)])
    assert match(two, res(["v"], [(7.014,)])).match
    assert not match(two, res(["v"], [(7.02,)])).match
    three = res(["v"], [(0.917,)])
    assert match(three, res(["v"], [(0.9168,)])).match
    assert not match(three, res(["v"], [(0.93,)])).match


# Rule 2: percent scale (one direction only)

def test_rule2_percent_scale():
    gold = res(["g", "pct"], [("x", 63.86), ("y", 36.14)])
    assert match(gold, res(["g", "p"], [("x", 0.6386), ("y", 0.3614)])).match
    assert "thang %" in match(gold, res(["g", "p"], [("x", 0.6386), ("y", 0.3614)])).reason
    assert not match(gold, res(["g", "p"], [("x", 0.7), ("y", 0.3)])).match
    assert not match(gold, res(["g", "p"], [("x", 6386.0), ("y", 3614.0)])).match
    ratio = res(["g", "r"], [("x", 0.6386), ("y", 0.3614)])  # gold in [0, 1] never meets a prediction in 0-100
    assert not match(ratio, res(["g", "p"], [("x", 63.86), ("y", 36.14)])).match


def test_rule2_difference_is_not_a_percentage():
    gold = res(["name", "growth_pct"], [("a", 25.0), ("b", 10.0)])
    assert not match(gold, res(["name", "diff"], [("a", 50.0), ("b", 20.0)])).match


# Rule 3: context columns

def test_rule3_context_column_may_be_missing_but_required_ones_may_not():
    gold = res(["product", "n", "pct"], [("p1", 6500, 63.86), ("p2", 3679, 36.14)])
    pred = res(["product", "pct"], [("p1", 63.86), ("p2", 36.14)])
    assert match(gold, pred, context_columns=["n"]).match
    assert "cột phụ" in match(gold, pred, context_columns=["n"]).reason
    assert not match(gold, pred).match  # n is required without the annotation
    assert not match(gold, res(["product", "n"], [("p1", 6500), ("p2", 3679)]), context_columns=["n"]).match
    wider = res(["product", "extra", "n", "pct"], [("p1", "z", 6500, 63.86), ("p2", "z", 3679, 36.14)])
    assert match(gold, wider).match  # extra prediction columns are fine


def test_rule3_ranking_without_the_indicator_column_is_wrong():
    gold = res(["restaurant", "yoy"], [("a", 50.5), ("b", 40.1), ("c", 30.0)])
    assert not match(gold, res(["restaurant"], [("a",), ("b",), ("c",)])).match
    assert match(gold, res(["restaurant", "g"], [("c", 30.0), ("a", 50.5), ("b", 40.1)])).match


def test_either_group_is_enough():
    gold = res(["g", "n", "pct"], [("m", 60, 60.0), ("f", 40, 40.0)])
    spec = {"context_columns": ["pct"], "either": [["n"], ["pct"]]}
    assert match(gold, res(["g", "n"], [("m", 60), ("f", 40)]), **spec).match
    assert match(gold, res(["g", "p"], [("m", 60.0), ("f", 40.0)]), **spec).match
    assert not match(gold, res(["g"], [("m",), ("f",)]), **spec).match


# Rule 4: labels

def test_rule4_label_translation_is_one_to_one_and_consistent():
    gold = res(["product", "pct"], [("prd_1", 60.0), ("prd_2", 40.0)])
    pred = res(["plan", "pct"], [("annual_subscription", 60.0), ("monthly", 40.0)])
    assert match(gold, pred).match and "nhãn" in match(gold, pred).reason
    flag = res(["is_referral", "rate"], [(0, 10.0), (1, 30.0)])
    assert match(flag, res(["is_referral", "rate"], [("Không", 10.0), ("Có", 30.0)])).match
    assert not match(flag, res(["is_referral", "rate"], [("Không", 10.0), ("Không", 30.0)])).match
    same_value = res(["k", "v"], [("prd_1", 5.0), ("prd_2", 5.0), ("prd_3", 5.0)])
    assert not match(same_value, res(["k", "v"], [("a", 5.0), ("a", 5.0), ("b", 5.0)])).match


def test_rule4_swapped_names_that_already_exist_do_not_count():
    gold = res(["dept", "total"], [("A", 100.0), ("B", 200.0)])
    assert not match(gold, res(["dept", "total"], [("B", 100.0), ("A", 200.0)])).match


def test_rule4_weekday_number_is_not_a_weekday_name():
    names = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    gold = res(["weekday", "avg"], [(name, 10.0 + i) for i, name in enumerate(names)])
    numbers = res(["weekday", "avg"], [(i, 10.0 + i) for i in range(7)])
    digits = res(["weekday", "avg"], [(str(i), 10.0 + i) for i in range(7)])
    assert not match(gold, numbers).match
    assert not match(gold, digits).match  # digit-only text is a number column too
    assert match(gold, res(["weekday", "avg"], [(name, 10.0 + i) for i, name in enumerate(names)])).match


def test_rule4_date_readings():
    gold = res(["month", "n"], [("2014-01", 5), ("2014-02", 6)])
    stamp = res(["month", "n"], [("2014-01-01 00:00:00", 5), ("2014-02-01 00:00:00", 6)])
    assert match(gold, stamp).match and "tháng" in match(gold, stamp).reason
    assert match(stamp, gold).match
    years = res(["year", "n"], [(2014, 5), (2015, 6)])
    assert match(years, res(["year", "n"], [("2014-01-01", 5), ("2015-01-01", 6)])).match
    assert not match(years, res(["year", "n"], [("2014-03-01", 5), ("2015-03-01", 6)])).match


# Rule 5: horizontal layouts

def test_rule5a_one_row_of_k_numbers():
    gold = res(["variable", "corr"], [("a", 0.9), ("b", 0.5), ("c", -0.2)])
    assert match(gold, res(["a", "b", "c"], [(0.5, -0.2, 0.9)])).match
    assert match(gold, res(["a", "b", "c"], [(0.5, -0.2, 0.9)])).reason == "ngang"
    assert not match(gold, res(["a", "b", "c"], [(0.5, -0.2, 0.7)])).match
    assert not match(gold, res(["a", "b"], [(0.5, 0.9)])).match  # fewer than k numbers
    assert not match(gold, res(["a", "b", "c"], [(0.9, 0.9, 0.9)])).match  # k different columns


def test_rule5b_pivot_by_a_small_label_column():
    gold = res(["gender", "product", "pct"], [("F", "year", 30.0), ("F", "month", 70.0),
                                              ("M", "year", 45.0), ("M", "month", 55.0)])
    wide = res(["gender", "year", "month"], [("F", 30.0, 70.0), ("M", 45.0, 55.0)])
    assert match(gold, wide).match and "ngang" in match(gold, wide).reason
    assert not match(gold, res(["gender", "year", "month"], [("F", 30.0, 70.0), ("M", 45.0, 99.0)])).match
    assert match(gold, gold).match


# Rule 6: rows

GOLD5 = res(["g", "v"], [("a", 50.0), ("b", 40.0), ("c", 30.0), ("d", 20.0), ("e", 10.0)])


def test_rule6_exact_is_a_set():
    assert match(GOLD5, res(["g", "v"], list(reversed(GOLD5.rows)))).match
    assert not match(GOLD5, res(["g", "v"], GOLD5.rows[:4])).match
    assert not match(GOLD5, res(["g", "v"], [*GOLD5.rows, ["f", 5.0]])).match


def test_rule6_top_is_an_ordered_prefix():
    assert match(GOLD5, res(["g", "v"], GOLD5.rows[:1]), rows="top").match
    assert "dòng đầu" in match(GOLD5, res(["g", "v"], GOLD5.rows[:1]), rows="top").reason
    assert match(GOLD5, res(["g", "v"], GOLD5.rows[:2]), rows="top").match
    assert not match(GOLD5, res(["g", "v"], [GOLD5.rows[1]]), rows="top").match  # first row wrong
    assert not match(GOLD5, res(["g", "v"], [GOLD5.rows[1], GOLD5.rows[0]]), rows="top").match  # wrong order
    assert not match(GOLD5, res(["g", "v"], [*GOLD5.rows, ["f", 5.0]]), rows="top").match  # longer than the gold
    assert match(GOLD5, res(["g", "v"], list(reversed(GOLD5.rows))), rows="top").match  # the whole set is exact


def test_rule6_prefix_needs_a_list_and_allows_longer():
    assert match(GOLD5, res(["g", "v"], GOLD5.rows[:3]), rows="prefix").match
    assert match(GOLD5, res(["g", "v"], [*GOLD5.rows, ["f", 5.0]]), rows="prefix").match
    assert not match(GOLD5, res(["g", "v"], GOLD5.rows[:1]), rows="prefix").match  # only 1 row for a 5-row gold
    assert not match(GOLD5, res(["g", "v"], [GOLD5.rows[0], ["z", 1.0], GOLD5.rows[2]]), rows="prefix").match
    assert match(res(["g", "v"], [("a", 1.0)]), res(["g", "v"], [("a", 1.0)]), rows="prefix").match


def test_rule6_ends_first_and_last():
    gold = res(["cat", "avg"], [("hi", 9.0), ("mid", 5.0), ("lo", 1.0)])
    assert match(gold, res(["cat", "avg"], [("lo", 1.0), ("hi", 9.0)]), rows="ends").match
    assert match(gold, gold, rows="ends").match
    assert not match(gold, res(["cat", "avg"], [("hi", 9.0)]), rows="ends").match
    assert not match(gold, res(["cat", "avg"], [("hi", 9.0), ("mid", 5.0)]), rows="ends").match
    assert not match(gold, res(["cat", "avg"], [("hi", 9.0), ("lo", 1.0), ("zz", 0.5)]), rows="ends").match
    assert match(gold, res(["hi", "lo"], [(9.0, 1.0)]), rows="ends").match  # one horizontal row
    assert not match(gold, res(["hi", "lo"], [(9.0, 2.0)]), rows="ends").match


# Rule 7

def test_rule7_bad_predictions_never_match():
    gold = res(["v"], [(1,)])
    assert not answer_match(gold, None).match
    assert not answer_match(gold, ExecutionResult(error="boom")).match
    assert not answer_match(gold, res(["v"], [])).match
    assert not answer_match(gold, res(["v"], [(1,)], truncated=True)).match


# Rule 8: monotone

def _synthetic_pairs(seed: int = 7):
    rng = random.Random(seed)
    labels = ["alpha", "beta", "gamma", "delta", "eps", "zeta"]
    for _ in range(600):
        n = rng.randint(1, 6)
        rows = [(labels[i], round(rng.uniform(0, 1000), rng.choice([0, 1, 2, 3])), rng.randint(1, 50))
                for i in range(n)]
        gold = res(["lab", "val", "cnt"], rows)
        pred_rows = [list(row) for row in rows]
        for row in pred_rows:
            row[1] += rng.choice([0, 0, 0.001, 0.004, 0.2, 5])
        rng.shuffle(pred_rows)
        shape = rng.choice(["same", "extra", "swap", "less", "months"])
        columns = ["lab", "val", "cnt"]
        if shape == "extra":
            pred_rows = [[*row, 1] for row in pred_rows]
            columns = [*columns, "x"]
        elif shape == "swap":
            pred_rows = [[row[2], row[0], row[1]] for row in pred_rows]
            columns = ["cnt", "lab", "val"]
        elif shape == "less":
            pred_rows = [row[:2] for row in pred_rows]
            columns = columns[:2]
        elif shape == "months":
            gold = res(["m", "val"], [(f"2014-0{i + 1}-01", row[1]) for i, row in enumerate(rows)])
            pred_rows = [[f"2014-0{i + 1}-01 00:00:00", row[1]] for i, row in enumerate(rows)]
            columns = ["m", "val"]
        if rng.random() < 0.2:
            pred_rows = pred_rows[:-1]
        yield gold, res(columns, pred_rows)


def test_rule8_monotone_over_compare_results():
    matched = 0
    for gold, pred in _synthetic_pairs():
        if compare_results(gold, pred, False).match:
            matched += 1
            assert answer_match(gold, pred, AnswerSpec()).match, (gold.rows, pred.rows)
    assert matched > 50


# ---------------------------------------------------------------------------------------------------------------
# The `answer:` blocks

CASE_FILES = ("bench/ext/cases.yaml", "bench/ext_holdout/cases.yaml", "bench/ext_holdout2/cases.yaml")
DATA_ROOT = Path(os.environ.get("VIQA_EXT_DATA", "../data"))
GOLD_DIRS = ("ext_bench", "ext_bench2", "ext_bench3")
ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("path", CASE_FILES)
def test_every_case_has_a_valid_answer_block(path):
    raw = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))["cases"]
    cases = load_ext_cases(ROOT / path)
    assert len(cases) == len(raw)
    for item, case in zip(raw, cases, strict=True):
        block = item["answer"]
        assert isinstance(block["context_columns"], list) and block["rows"] in {"exact", "top", "prefix", "ends"}
        assert case.answer.rows == block["rows"]
        assert list(case.answer.context_columns) == block["context_columns"]


@pytest.mark.skipif(not (DATA_ROOT / "ext_bench" / "gold").is_dir(), reason="gold files not present")
@pytest.mark.parametrize(("path", "gold_dir"), list(zip(CASE_FILES, GOLD_DIRS, strict=True)))
def test_answer_columns_exist_in_the_gold(path, gold_dir):
    for item in yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))["cases"]:
        gold_file = DATA_ROOT / gold_dir / "gold" / f"{item['id']}.json"
        columns = json.loads(gold_file.read_text(encoding="utf-8"))["columns"]
        block = item["answer"]
        names = [*block["context_columns"], *(name for group in block.get("either", []) for name in group)]
        assert set(names) <= set(columns), item["id"]
        assert len(set(columns) - set(block["context_columns"])) >= 1


# ---------------------------------------------------------------------------------------------------------------
# ext-rescore

def _tiny_catalog(tmp_path):
    path = tmp_path / "tiny.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE chi (phong_ban VARCHAR, so_tien DOUBLE)")
    con.execute("INSERT INTO chi VALUES ('A', 100.04), ('A', 50.0), ('B', 70.0), ('C', 10.0)")
    con.close()
    return Catalog(path)


def _case(case_id, gold_sql, **answer):
    return ExtCase(id=case_id, workspace="ws", shape="ranking", question="?", question_en="?", reference_en="r",
                   goal_en="g", gold_sql=gold_sql, reference_check="match", domain="other", source="s",
                   answer=AnswerSpec.from_dict(answer))


def test_ext_rescore_reads_the_last_clean_record_and_writes_rates(tmp_path):
    catalog = _tiny_catalog(tmp_path)
    try:
        gold_sql = "SELECT phong_ban, ROUND(SUM(so_tien), 0) AS tong FROM chi GROUP BY 1 ORDER BY 2 DESC"
        cases = [_case("t1", gold_sql), _case("t2", gold_sql, rows="top"), _case("t3", gold_sql)]
        lines = [
            {"id": "t1", "sql": "SELECT 1 FROM nowhere", "error": "boom", "sql_match": False},
            {"id": "t1", "sql": "SELECT phong_ban, SUM(so_tien) AS s FROM chi GROUP BY 1", "error": None,
             "sql_match": False},
            {"id": "t2", "sql": "SELECT phong_ban, SUM(so_tien) FROM chi GROUP BY 1 ORDER BY 2 DESC LIMIT 1",
             "error": None, "sql_match": False},
            {"id": "t3", "sql": "SELECT * FROM missing_table", "error": "bad", "sql_match": False},
        ]
        run = tmp_path / "cases.jsonl"
        run.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
        assert last_clean_records(run)["t1"]["error"] is None
        summary = rescore_run(run, cases, {"ws": catalog}, Settings(), tmp_path / "out")
        rows = {json.loads(line)["id"]: json.loads(line) for line in
                (tmp_path / "out" / "rescore.jsonl").read_text(encoding="utf-8").splitlines()}
        assert rows["t1"]["answer_match"] is True and rows["t1"]["sql_match"] is False  # 150.04 vs 150 (d = 0)
        assert rows["t2"]["answer_match"] is True and "dòng đầu" in rows["t2"]["answer_reason"]
        assert rows["t3"]["answer_match"] is False
        assert summary["answer_match_rate"] == round(2 / 3, 4) and summary["sql_match_rate"] == 0.0
        assert json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))["n"] == 3
    finally:
        catalog.close()


def test_ext_rescore_is_a_registered_command():
    args = _parser().parse_args(["ext-rescore", "--run", "a.jsonl", "--cases", "c.yaml", "--db-dir", "d", "--out", "o"])
    assert args.command == "ext-rescore" and args.run == "a.jsonl"
