"""T56c: the reading-comprehension questions (T54, T55c and the new set) and the second held-out set (25 DACO test_h
questions on data with a time column or text labels). Fake LLM only."""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path

import pytest
import yaml

from viqa.bench.compare import compare_results
from viqa.bench.ext_eval import load_ext_cases, load_sources, open_catalogs, run_e2e
from viqa.config import Settings
from viqa.contracts import ExecutionResult, InsightOutput, InsightOutputV2, SQLCandidate, Usage
from viqa.executor import execute
from viqa.resultshape import requested_count

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "bench"
SETS = {
    "ext": (BENCH / "ext", "ext_bench"),
    "ext_holdout": (BENCH / "ext_holdout", "ext_bench2"),
    "ext_holdout2": (BENCH / "ext_holdout2", "ext_bench3"),
}
HOLDOUT2 = SETS["ext_holdout2"][0]
CASES = HOLDOUT2 / "cases.yaml"
VIETNAMESE = re.compile("[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]", re.IGNORECASE)
QUESTIONS = ("q_main", "q_detail", "q_compare")


def _data_dir(name: str) -> Path | None:
    candidates = []
    if os.environ.get("VIQA_EXT_DB_DIR"):
        candidates.append(Path(os.environ["VIQA_EXT_DB_DIR"]).parent.parent / name)
    candidates.append(ROOT.parent / "data" / name)
    if os.environ.get("VIQA_VNSTORE_DB"):
        candidates.append(Path(os.environ["VIQA_VNSTORE_DB"]).parent / name)
    return next((path for path in candidates if (path / "db").is_dir() and (path / "gold").is_dir()), None)


def _raw_cases(path: Path) -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]


def _comprehension(directory: Path) -> list[dict]:
    return yaml.safe_load((directory / "comprehension.yaml").read_text(encoding="utf-8"))["items"]


DATA3 = _data_dir("ext_bench3")
needs_data = pytest.mark.skipif(DATA3 is None, reason="ext_bench3 databases not found")


# ---- 1. comprehension questions ---------------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(SETS))
def test_comprehension_has_every_id_and_three_questions(name):
    directory = SETS[name][0]
    items = _comprehension(directory)
    case_ids = [case["id"] for case in _raw_cases(directory / "cases.yaml")]
    assert [item["id"] for item in items] == case_ids
    assert len(case_ids) == {"ext": 33, "ext_holdout": 30, "ext_holdout2": 25}[name]
    for item in items:
        for key in QUESTIONS:
            entry = item[key]
            assert entry["q"].strip().endswith("?") or entry["q"].strip().endswith("."), (item["id"], key)
            assert VIETNAMESE.search(entry["q"]) and entry["a"].strip(), (item["id"], key)
        detail = item["q_detail"]
        assert isinstance(detail["number"], int | float) and 0 <= detail["tolerance"] <= 0.05, item["id"]
        assert len({item[key]["q"] for key in QUESTIONS}) == 3, item["id"]


def _numbers(cell) -> list[float]:
    if isinstance(cell, bool):
        return []
    if isinstance(cell, int | float):
        return [float(cell)]
    if isinstance(cell, str):
        return [float(text) for text in re.findall(r"-?\d+(?:\.\d+)?", cell.replace(",", ""))]
    return []


@pytest.mark.parametrize("name", sorted(SETS))
def test_detail_number_is_a_value_of_the_gold_result(name):
    directory, data_name = SETS[name]
    data = _data_dir(data_name)
    if data is None:
        pytest.skip(f"{data_name} gold not found")
    for item in _comprehension(directory):
        gold = json.loads((data / "gold" / f"{item['id']}.json").read_text(encoding="utf-8"))
        values = [value for row in gold["rows"] for cell in row for value in _numbers(cell)]
        wanted = float(item["q_detail"]["number"])
        tolerance = float(item["q_detail"]["tolerance"])
        assert any(abs(value - wanted) <= max(tolerance * abs(value), 1e-9) for value in values), (
            item["id"], wanted, values[:6])


# ---- 2. the second held-out set ------------------------------------------------------------------------------------

def test_cases_file_loads_25_items_with_the_required_distribution():
    cases = load_ext_cases(CASES)
    raw = _raw_cases(CASES)
    assert [case.id for case in cases] == [f"j{number:02d}" for number in range(1, 26)]
    for case in cases:
        assert VIETNAMESE.search(case.question) and case.question != case.question_en, case.id
        assert ".csv" not in case.gold_sql and case.reference_check in {"match", "mismatch", "not_numeric"}, case.id
        assert case.source == "DACO/test_h" and case.goal_en and case.reference_en, case.id
        assert (HOLDOUT2 / "manifests" / f"{case.workspace}.yaml").is_file()
        assert (HOLDOUT2 / "catalog" / f"{case.workspace}.csv").is_file()
    shapes = Counter(case.shape for case in cases)
    assert shapes["ranking"] >= 7 and shapes["comparison"] >= 5 and shapes["trend"] >= 3
    assert shapes["single_value"] >= 3 and shapes["list"] >= 2
    per_dataset = Counter(item["dataset"] for item in raw)
    assert max(per_dataset.values()) <= 5 and len(per_dataset) >= 7
    mismatches = [item for item in raw if item["reference_check"] == "mismatch"]
    assert mismatches and all(item["reference_check_note"] for item in mismatches)


def test_the_set_has_a_time_axis_and_labels_for_the_line_and_bar_charts():
    raw = _raw_cases(CASES)
    trends = [item for item in raw if item["shape"] == "trend"]
    assert len(trends) >= 4
    workspaces = {item["workspace"] for item in trends}
    assert len(workspaces) >= 3  # the line chart is exercised on more than one dataset
    ranking_like = [item for item in raw if item["shape"] in {"ranking", "comparison", "list"}]
    assert len(ranking_like) >= 15  # the bar chart: text labels, not codes


def test_the_set_uses_findings_and_datasets_that_t54_and_t55c_did_not_use():
    def used(path: Path) -> set[str]:
        return {item["reference_en"] for item in _raw_cases(path)}

    old = used(BENCH / "ext" / "cases.yaml") | used(BENCH / "ext_holdout" / "cases.yaml")
    assert all(item["reference_en"] not in old for item in _raw_cases(CASES))
    old_datasets = {item["dataset"] for name in ("ext", "ext_holdout")
                    for item in _raw_cases(SETS[name][0] / "cases.yaml")}
    assert not ({item["dataset"] for item in _raw_cases(CASES)} & old_datasets)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def test_no_question_repeats_a_t54_or_t55c_question_by_word_overlap():
    old = [(item["id"], _words(item["question_en"])) for name in ("ext", "ext_holdout")
           for item in _raw_cases(SETS[name][0] / "cases.yaml")]
    assert len(old) == 63
    worst = (0.0, "", "")
    for item in _raw_cases(CASES):
        mine = _words(item["question_en"])
        for old_id, theirs in old:
            worst = max(worst, (len(mine & theirs) / len(mine | theirs), item["id"], old_id))
    assert worst[0] < 0.6, worst


def test_a_question_that_names_a_number_has_a_gold_sql_with_that_limit():
    for item in _raw_cases(CASES):
        count = requested_count(item["question"])
        if count is not None:
            assert re.search(rf"limit {count}\b", item["gold_sql"].lower()), (item["id"], count)
    named = [item for item in _raw_cases(CASES) if requested_count(item["question"]) is not None]
    assert len(named) >= 8


def test_sources_cover_every_workspace_and_the_manifests_exist():
    sources = load_sources(HOLDOUT2 / "sources.yaml")
    assert {case.workspace for case in load_ext_cases(CASES)} == set(sources)
    for workspace, files in sources.items():
        assert files and all(name.endswith(".csv") for name in files), workspace


# ---- 3. databases and gold ---------------------------------------------------------------------------------------

@needs_data
def test_every_workspace_opens_and_every_column_has_a_meaning():
    cases = load_ext_cases(CASES)
    catalogs = open_catalogs(cases, DATA3 / "db", HOLDOUT2)
    try:
        assert sorted(catalogs) == sorted(load_sources(HOLDOUT2 / "sources.yaml"))
        for workspace, catalog in catalogs.items():
            schema = catalog.schema_context()
            assert schema.tables, workspace
            for table in schema.tables:
                assert table.description_vi and not table.description_vi.startswith("Dữ liệu tải lên"), table.name
                for column in table.columns:
                    assert column.description_vi and not column.description_vi.startswith("Cột "), (
                        f"{table.name}.{column.name}")
    finally:
        for catalog in catalogs.values():
            catalog.close()


@needs_data
def test_every_gold_sql_gives_the_stored_gold_result():
    cases = load_ext_cases(CASES)
    catalogs = open_catalogs(cases, DATA3 / "db", HOLDOUT2)
    try:
        for case in cases:
            stored = json.loads((DATA3 / "gold" / f"{case.id}.json").read_text(encoding="utf-8"))
            assert stored["gold_sql"] == case.gold_sql, case.id
            expected = ExecutionResult(columns=stored["columns"], column_types=["x"] * len(stored["columns"]),
                                       rows=stored["rows"], row_count=len(stored["rows"]))
            result = execute(catalogs[case.workspace], case.gold_sql, 1000, 20)
            assert result.error is None, f"{case.id}: {result.error}"
            assert result.row_count >= 1 and compare_results(expected, result, False).match, case.id
    finally:
        for catalog in catalogs.values():
            catalog.close()


@needs_data
def test_trend_questions_return_a_time_ordered_series():
    cases = [case for case in load_ext_cases(CASES) if case.shape == "trend"]
    catalogs = open_catalogs(cases, DATA3 / "db", HOLDOUT2)
    try:
        for case in cases:
            stored = json.loads((DATA3 / "gold" / f"{case.id}.json").read_text(encoding="utf-8"))
            labels = [row[0] for row in stored["rows"]]
            assert len(labels) >= 6 and labels == sorted(labels), case.id
    finally:
        for catalog in catalogs.values():
            catalog.close()


# ---- 4. insight-e2e with a fake LLM -----------------------------------------------------------------------------

class ScriptedLLM:
    def __init__(self, sql_by_question: dict[str, str]):
        self.sql_by_question = sql_by_question
        self.calls: list[str] = []

    def complete(self, messages, schema):
        self.calls.append(schema.__name__)
        if schema is SQLCandidate:
            text = " ".join(message["content"] for message in messages)
            sql = next((sql for question, sql in self.sql_by_question.items() if question in text), "SELECT 1")
            return SQLCandidate(sql=sql), Usage(calls=1, input_tokens=100, output_tokens=20)
        if schema is InsightOutputV2:
            return InsightOutputV2(ket_luan="Giá đóng cửa trung bình khoảng 118,57.", phat_hien=["Cao nhất 140,28."],
                                   luu_y="", gia_thuyet="", next_questions=["Q1", "Q2", "Q3"]), Usage(
                calls=1, input_tokens=50, output_tokens=30)
        if schema is InsightOutput:
            return InsightOutput(insight="Giá đóng cửa trung bình khoảng 118,57.", next_questions=["Q1", "Q2"]), Usage(
                calls=1, input_tokens=40, output_tokens=10)
        raise AssertionError(schema)


@needs_data
def test_insight_e2e_runs_on_two_items_of_the_new_set(tmp_path):
    cases = [case for case in load_ext_cases(CASES) if case.id in {"j15", "j21"}]
    assert {case.workspace for case in cases} == {"ext_ibm", "ext_pokemon"}
    llm = ScriptedLLM({case.question: case.gold_sql for case in cases})
    settings = Settings(planner=False, knowledge=False, insight=True, clarify=False, max_repairs=1)
    catalogs = open_catalogs(cases, DATA3 / "db", HOLDOUT2)
    out = tmp_path / "run"
    try:
        metrics = run_e2e(cases, ["V0", "V2"], llm, settings, catalogs, out, model="fake")
    finally:
        for catalog in catalogs.values():
            catalog.close()
    assert llm.calls.count("SQLCandidate") == 2
    records = [json.loads(line) for line in (out / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [record["id"] for record in records] == ["j15", "j21"]
    for record in records:
        assert record["error"] is None and record["sql_match"] is True and set(record["variants"]) == {"V0", "V2"}
    assert metrics["sql_match_rate"] == 1.0 and metrics["exec_error_rate"] == 0.0
