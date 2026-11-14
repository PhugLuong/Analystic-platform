"""T30: the frozen held-out sets (BIRD regional_sales, Olist holdout) are well formed and repeat no old question."""
from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

import duckdb
import pytest
import yaml

from viqa.bench.cases import load_cases
from viqa.datasets import bird

ROOT = Path(__file__).resolve().parents[1]
RETAIL = ROOT / "bench" / "retail"
BIRD_CASES = ROOT / "bench" / "bird" / "regional_sales" / "cases.yaml"
BIRD_DIR = Path(os.environ.get("VIQA_BIRD_DIR", ROOT.parent / "data" / "bird"))
OLIST_DB = Path(os.environ.get("VIQA_OLIST_DB", ROOT.parent / "data" / "olist.duckdb"))


def _distribution(cases):
    return dict(Counter(case.group for case in cases))


def test_regional_sales_cases_shape():
    cases = load_cases(BIRD_CASES)
    assert len(cases) == 30
    assert [case.id for case in cases] == [f"rs{n:02d}" for n in range(1, 31)]
    assert all(case.split == "test" and case.gold_sql for case in cases)
    assert _distribution(cases) == {"multi_table": 12, "aggregate_rank": 8, "time_window": 6, "single_table": 4}
    sources = [case.source for case in cases]
    assert sum(source.startswith("bird-train/regional_sales/") for source in sources) == 24
    assert sources.count("bird-pattern") == 6
    assert len({case.question.lower() for case in cases}) == 30


def test_regional_sales_manifest_is_unedited_inference():
    path = ROOT / "bench" / "bird" / "regional_sales" / "manifest.yaml"
    manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert manifest["conventions_vi"] == []
    assert "regional_sales" in bird.SOURCE_SHA256 and len(bird.SOURCE_SHA256["regional_sales"]) == 64


def test_holdout_cases_shape():
    raw = (RETAIL / "cases_holdout.yaml").read_text(encoding="utf-8")
    assert "CHỈ xem số tổng" in raw.splitlines()[0]
    cases = load_cases(RETAIL / "cases_holdout.yaml")
    assert len(cases) == 40
    assert [case.id for case in cases] == [f"ho{n:02d}" for n in range(1, 41)]
    assert len({case.id for case in cases}) == 40
    assert _distribution(cases) == {"single_table": 8, "multi_table": 12, "time_window": 8,
                                    "aggregate_rank": 8, "out_of_scope": 4}
    assert all(case.split == "test" and case.source.startswith("holdout-1411:") for case in cases)
    for case in cases:
        assert (case.gold_sql is None) == (case.group == "out_of_scope")


def test_holdout_questions_do_not_repeat_existing_ones():
    holdout = load_cases(RETAIL / "cases_holdout.yaml")
    existing = {case.question.strip().lower() for case in load_cases(RETAIL / "cases.yaml")}
    existing |= {case.question.strip().lower() for case in load_cases(RETAIL / "cases.sample.yaml")}
    assert len({case.question.strip().lower() for case in holdout}) == len(holdout)
    assert not [case.id for case in holdout if case.question.strip().lower() in existing]


@pytest.mark.skipif(not (BIRD_DIR / "regional_sales.duckdb").is_file(), reason="chưa dựng regional_sales.duckdb")
def test_regional_sales_gold_sql_runs():
    con = duckdb.connect(str(BIRD_DIR / "regional_sales.duckdb"), read_only=True)
    try:
        for case in load_cases(BIRD_CASES):
            rows = con.execute(case.gold_sql).fetchall()
            assert rows, case.id
            assert not all(value is None for value in rows[0]), case.id
    finally:
        con.close()


@pytest.mark.skipif(not OLIST_DB.is_file(), reason="chưa có data/olist.duckdb")
def test_holdout_gold_sql_runs_without_empty_or_null():
    con = duckdb.connect(str(OLIST_DB), read_only=True)
    try:
        for case in load_cases(RETAIL / "cases_holdout.yaml"):
            if case.gold_sql is None:
                continue
            rows = con.execute(case.gold_sql).fetchall()
            assert rows, case.id
            assert all(value is not None for row in rows for value in row), case.id
    finally:
        con.close()
