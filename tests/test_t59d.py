"""T59d: the fourth frozen held-out sets (Olist, vnstore) are well formed and repeat no old question."""
from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

import duckdb
import pytest

from viqa.bench.cases import load_cases

ROOT = Path(__file__).resolve().parents[1]
RETAIL = ROOT / "bench" / "retail"
VNSTORE = ROOT / "bench" / "vnstore"
OLIST_DB = Path(os.environ.get("VIQA_OLIST_DB", ROOT.parent / "data" / "olist.duckdb"))
VNSTORE_DB = Path(os.environ.get("VIQA_VNSTORE_DB", ROOT.parent / "data" / "vnstore.duckdb"))

RETAIL_EXISTING = ("cases.yaml", "cases.sample.yaml", "cases_dev2.yaml", "cases_holdout.yaml", "cases_holdout2.yaml")
VNSTORE_EXISTING = ("cases.yaml", "cases_dev.yaml")


def _distribution(cases):
    return dict(Counter(case.group for case in cases))


def _norm(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _existing(folder: Path, names) -> set[str]:
    found: set[str] = set()
    for name in names:
        found |= {_norm(case.question) for case in load_cases(folder / name)}
    return found


def test_olist_holdout4_shape():
    raw = (RETAIL / "cases_holdout4.yaml").read_text(encoding="utf-8")
    assert "CHỈ xem số tổng" in raw.splitlines()[0]
    cases = load_cases(RETAIL / "cases_holdout4.yaml")
    assert len(cases) == 30
    assert [case.id for case in cases] == [f"h4_{n:02d}" for n in range(1, 31)]
    assert _distribution(cases) == {"single_table": 5, "multi_table": 9, "time_window": 7,
                                    "aggregate_rank": 7, "out_of_scope": 2}
    assert all(case.split == "test" and case.source.startswith("holdout-2111:") for case in cases)
    for case in cases:
        assert (case.gold_sql is None) == (case.group == "out_of_scope")


def test_olist_holdout4_questions_do_not_repeat_existing_ones():
    holdout = load_cases(RETAIL / "cases_holdout4.yaml")
    existing = _existing(RETAIL, RETAIL_EXISTING)
    assert len({_norm(case.question) for case in holdout}) == len(holdout)
    assert not [case.id for case in holdout if _norm(case.question) in existing]


def test_vnstore_holdout4_shape():
    raw = (VNSTORE / "cases_holdout4.yaml").read_text(encoding="utf-8")
    assert "vòng 4" in raw.splitlines()[0] and "CHỈ xem số tổng" in raw.splitlines()[0]
    cases = load_cases(VNSTORE / "cases_holdout4.yaml")
    assert len(cases) == 15
    assert [case.id for case in cases] == [f"v4_{n:02d}" for n in range(1, 16)]
    assert _distribution(cases) == {"single_table": 3, "multi_table": 5, "time_window": 3,
                                    "aggregate_rank": 3, "out_of_scope": 1}
    assert all(case.split == "test" and case.source.startswith("vnstore-2111:") for case in cases)
    for case in cases:
        assert (case.gold_sql is None) == (case.group == "out_of_scope")


def test_vnstore_holdout4_questions_do_not_repeat_existing_ones():
    holdout = load_cases(VNSTORE / "cases_holdout4.yaml")
    existing = _existing(VNSTORE, VNSTORE_EXISTING)
    assert len({_norm(case.question) for case in holdout}) == len(holdout)
    assert not [case.id for case in holdout if _norm(case.question) in existing]


def _run_gold(db: Path, path: Path) -> None:
    con = duckdb.connect(str(db), read_only=True)
    try:
        for case in load_cases(path):
            if case.gold_sql is None:
                continue
            rows = con.execute(case.gold_sql).fetchall()
            assert rows, case.id
            assert all(value is not None for row in rows for value in row), case.id
    finally:
        con.close()


@pytest.mark.skipif(not OLIST_DB.is_file(), reason="chưa có data/olist.duckdb")
def test_olist_holdout4_gold_sql_runs_without_empty_or_null():
    _run_gold(OLIST_DB, RETAIL / "cases_holdout4.yaml")


@pytest.mark.skipif(not VNSTORE_DB.is_file(), reason="chưa có data/vnstore.duckdb")
def test_vnstore_holdout4_gold_sql_runs_without_empty_or_null():
    _run_gold(VNSTORE_DB, VNSTORE / "cases_holdout4.yaml")
