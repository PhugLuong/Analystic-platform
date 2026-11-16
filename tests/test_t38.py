"""T38: the second Olist development set (cases_dev2.yaml) is well formed and repeats no question of any other set."""
from __future__ import annotations

import os
import re
from collections import Counter
from pathlib import Path

import duckdb
import pytest
import yaml

from viqa.bench.cases import load_cases

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "bench"
DEV2 = BENCH / "retail" / "cases_dev2.yaml"
OLIST_DB = Path(os.environ.get("VIQA_OLIST_DB", ROOT.parent / "data" / "olist.duckdb"))


def _norm(question: str) -> str:
    return question.strip().lower()


def _other_questions() -> set[str]:
    """Normalised `question` of every other case file under bench/; nothing else of those files is read."""
    found: set[str] = set()
    for path in BENCH.rglob("*.yaml"):
        if path.resolve() == DEV2.resolve():
            continue
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict) or not isinstance(document.get("cases"), list):
            continue
        for item in document["cases"]:
            if isinstance(item, dict) and isinstance(item.get("question"), str):
                found.add(_norm(item["question"]))
    return found


def test_dev2_shape():
    raw = DEV2.read_text(encoding="utf-8")
    assert raw.splitlines()[0] == (
        "# Bộ phát triển Olist 2 (T38) — được xem từng câu để chẩn đoán; không dùng làm số liệu báo cáo."
    )
    cases = load_cases(DEV2)
    assert [case.id for case in cases] == [f"d2_{n:02d}" for n in range(1, 31)]
    assert len({case.id for case in cases}) == 30
    assert dict(Counter(case.group for case in cases)) == {
        "out_of_scope": 10, "multi_table": 6, "single_table": 4, "aggregate_rank": 8, "time_window": 2}
    assert all(case.split == "dev" for case in cases)
    assert all(re.fullmatch(r"olist-dev2-1611:[^\s:]+", case.source) for case in cases)
    for case in cases:
        assert (case.gold_sql is None) == (case.group == "out_of_scope"), case.id


def test_dev2_out_of_scope_forms_two_each():
    forms = Counter()
    for case in load_cases(DEV2):
        if case.group != "out_of_scope":
            continue
        match = re.match(r"dạng ([1-5]): \S", case.notes)
        assert match, f"{case.id}: notes phải bắt đầu bằng 'dạng N: <dữ liệu còn thiếu>'"
        forms[match.group(1)] += 1
    assert forms == {"1": 2, "2": 2, "3": 2, "4": 2, "5": 2}


def test_dev2_lookalike_cases_explain_themselves():
    lookalikes = [case for case in load_cases(DEV2) if case.group in ("multi_table", "single_table")]
    assert len(lookalikes) == 10
    for case in lookalikes:
        assert re.match(r"giống ngoài phạm vi: \S", case.notes), case.id


def test_dev2_rank_lists_are_ordered():
    for case in load_cases(DEV2):
        if case.group != "aggregate_rank":
            continue
        limit = re.search(r"LIMIT (\d+)", case.gold_sql or "")
        assert limit, case.id
        assert case.ordered == (int(limit.group(1)) > 1), case.id


def test_dev2_questions_do_not_repeat_other_sets():
    cases = load_cases(DEV2)
    own = [_norm(case.question) for case in cases]
    assert len(set(own)) == len(own)
    others = _other_questions()
    assert len(others) > 200  # the other sets were really found
    assert not [case.id for case in cases if _norm(case.question) in others]


@pytest.mark.skipif(not OLIST_DB.is_file(), reason="chưa có data/olist.duckdb")
def test_dev2_gold_sql_runs_without_empty_or_null():
    con = duckdb.connect(str(OLIST_DB), read_only=True)
    try:
        for case in load_cases(DEV2):
            if case.gold_sql is None:
                continue
            rows = con.execute(case.gold_sql).fetchall()
            assert rows, case.id
            assert all(value is not None for row in rows for value in row), case.id
    finally:
        con.close()
