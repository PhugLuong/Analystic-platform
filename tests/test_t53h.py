"""T53h: the fresh insight measure set (15 cases, not used to tune the prompt)."""
from __future__ import annotations

import importlib.util
import os
import re
import unicodedata
from collections import Counter
from pathlib import Path

import pytest
import yaml

from viqa.bench.insight_eval import load_insight_cases

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "bench" / "insight_holdout" / "cases.yaml"
OLIST_DB = Path(os.environ.get("VIQA_OLIST_DB", ROOT.parent / "data" / "olist.duckdb"))
VNSTORE_DB = Path(os.environ.get("VIQA_VNSTORE_DB", ROOT.parent / "data" / "vnstore.duckdb"))
needs_data = pytest.mark.skipif(not (OLIST_DB.is_file() and VNSTORE_DB.is_file()), reason="databases not found")

# Only the open question sets; the sealed ones are never read.
OTHER_SETS = ("insight/cases.yaml", "retail/cases.yaml", "retail/cases_dev2.yaml", "vnstore/cases_dev.yaml")


def _build_module():
    spec = importlib.util.spec_from_file_location("holdout_build", ROOT / "bench" / "insight_holdout" / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _words(text: str) -> set[str]:
    text = unicodedata.normalize("NFC", text).lower()
    return set(re.findall(r"\w+", text))


@pytest.fixture(scope="module")
def cases():
    return load_insight_cases(CASES)


@pytest.fixture(scope="module")
def raw():
    return yaml.safe_load(CASES.read_text(encoding="utf-8"))["cases"]


def test_fifteen_cases_with_the_wanted_distribution(cases):
    assert [case.id for case in cases] == [f"h{i:02d}" for i in range(1, 16)]
    assert Counter(case.shape for case in cases) == {"single_value": 2, "ranking": 3, "list": 3, "trend": 3,
                                                     "comparison": 2, "other": 2}
    assert Counter(case.workspace for case in cases) == {"olist": 7, "vnstore": 8}
    for case in cases:
        assert case.result.rows and case.sql.strip() and case.metric_vi


def test_hard_situations_are_covered(raw):
    tags = Counter(tag for item in raw for tag in item.get("tags", []))
    assert tags["partial_last_period"] >= 1
    assert tags["lowest"] >= 1
    assert tags["percent_over_time"] >= 1
    assert tags["non_additive"] >= 2
    assert tags["two_period"] >= 1
    assert tags["which_list"] >= 1
    by_id = {item["id"]: item for item in raw}
    for item in raw:
        if "partial_last_period" in item["tags"] or "percent_over_time" in item["tags"]:
            assert item["shape"] == "trend"
        if "two_period" in item["tags"]:
            assert item["shape"] == "comparison"
    # the claims behind the tags hold in the question text
    assert any(re.search(r"thấp nhất|ít nhất", by_id[i]["question"]) for i in by_id if "lowest" in by_id[i]["tags"])
    assert any(re.search(r"những .* nào", by_id[i]["question"].lower())
               for i in by_id if "which_list" in by_id[i]["tags"])
    assert any("phần trăm" in by_id[i]["question"] for i in by_id if "percent_over_time" in by_id[i]["tags"])


def test_partial_last_period_is_thin_in_the_stored_result(cases):
    case = next(item for item in cases if item.id == "h09")
    assert case.result.rows[-1][0] == "2018-10"
    assert case.result.rows[-1][1] < 0.25 * max(row[1] for row in case.result.rows)


def test_cases_file_matches_the_build_script(raw):
    assert raw == _build_module().CASES


def test_questions_are_not_the_same_idea_as_any_open_set(cases):
    others: list[tuple[str, str]] = []
    for name in OTHER_SETS:
        data = yaml.safe_load((ROOT / "bench" / name).read_text(encoding="utf-8"))
        others += [(name, item["question"]) for item in data["cases"]]
    assert len(others) > 100
    own = [case.question for case in cases]
    assert len({_words(q) and " ".join(sorted(_words(q))) for q in own}) == len(own)
    for question in own:
        mine = _words(question)
        for name, other in others:
            theirs = _words(other)
            jaccard = len(mine & theirs) / len(mine | theirs)
            assert jaccard < 0.6, (question, name, other, jaccard)
            assert " ".join(question.lower().split()) != " ".join(other.lower().split())


def test_questions_are_not_repeated_inside_the_set(cases):
    for i, first in enumerate(cases):
        for second in cases[i + 1:]:
            a, b = _words(first.question), _words(second.question)
            assert len(a & b) / len(a | b) < 0.6, (first.id, second.id)


def test_sealed_sets_are_not_read():
    for name in OTHER_SETS:
        assert not re.search(r"holdout|regional_sales|retail_world", name)
    assert not re.search(r"holdout|regional_sales|retail_world",
                         (ROOT / "bench" / "insight_holdout" / "build.py").read_text(encoding="utf-8").replace(
                             "bench/insight_holdout", ""))


@needs_data
def test_every_sql_runs_and_matches_the_stored_result(cases):
    build = _build_module()
    for case in cases:
        again = build.run_case({"workspace": case.workspace, "sql": case.sql}, str(OLIST_DB), str(VNSTORE_DB))
        stored = {"columns": case.result.columns, "column_types": case.result.column_types, "rows": case.result.rows}
        assert again == stored, case.id
