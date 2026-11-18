"""T55c: the new held-out set (30 questions from DACO test_h, checked against the experts' answers), fake LLM only."""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path

import pytest
import yaml

from viqa.bench import ext_eval
from viqa.bench.__main__ import _parser
from viqa.bench.compare import compare_results
from viqa.bench.ext_eval import (
    build_workspace,
    load_ext_cases,
    load_sources,
    open_catalogs,
    run_e2e,
)
from viqa.config import Settings
from viqa.contracts import ExecutionResult, InsightOutput, InsightOutputV2, SQLCandidate, Usage
from viqa.executor import execute
from viqa.resultshape import requested_count

ROOT = Path(__file__).resolve().parents[1]
HOLDOUT = ROOT / "bench" / "ext_holdout"
CASES = HOLDOUT / "cases.yaml"
T54_CASES = ROOT / "bench" / "ext" / "cases.yaml"


def _data_root() -> Path:
    candidates = [Path(os.environ["VIQA_EXT_BENCH2"])] if os.environ.get("VIQA_EXT_BENCH2") else []
    candidates.append(ROOT.parent / "data" / "ext_bench2")
    if os.environ.get("VIQA_VNSTORE_DB"):
        candidates.append(Path(os.environ["VIQA_VNSTORE_DB"]).parent / "ext_bench2")
    return next((path for path in candidates if (path / "db").is_dir() and (path / "gold").is_dir()), candidates[0])


DATA = _data_root()
needs_data = pytest.mark.skipif(not (DATA / "db").is_dir() or not (DATA / "gold").is_dir(),
                                reason="ext_bench2 databases not found")
VIETNAMESE = re.compile("[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]", re.IGNORECASE)


def _raw_cases(path: Path) -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]


# ---- 1. the cases file and its distribution ------------------------------------------------------------------------

def test_cases_file_loads_30_items_with_the_required_distribution():
    cases = load_ext_cases(CASES)
    raw = _raw_cases(CASES)
    assert [case.id for case in cases] == [f"h{number:02d}" for number in range(1, 31)]
    for case in cases:
        assert VIETNAMESE.search(case.question) and case.question != case.question_en, case.id
        assert ".csv" not in case.gold_sql and case.reference_check in {"match", "mismatch", "not_numeric"}, case.id
        assert case.source == "DACO/test_h" and case.goal_en and case.reference_en, case.id
        assert (HOLDOUT / "manifests" / f"{case.workspace}.yaml").is_file()
        assert (HOLDOUT / "catalog" / f"{case.workspace}.csv").is_file()
    shapes = Counter(case.shape for case in cases)
    assert shapes["ranking"] >= 8 and shapes["comparison"] >= 5 and shapes["trend"] >= 3
    assert shapes["single_value"] >= 3 and shapes["list"] >= 2
    assert sum(case.domain == "retail" for case in cases) >= 18  # at least 60%
    per_dataset = Counter(item["dataset"] for item in raw)
    assert max(per_dataset.values()) <= 5 and len(per_dataset) >= 8
    mismatches = [case for case in raw if case["reference_check"] == "mismatch"]
    assert mismatches and all(case["reference_check_note"] for case in mismatches)


def test_at_least_70_percent_of_the_items_use_datasets_that_t54_did_not_use():
    old = {item["dataset"] for item in _raw_cases(T54_CASES)}
    new_items = [item for item in _raw_cases(CASES) if item["dataset"] not in old]
    assert len(new_items) / 30 >= 0.7
    assert {item["workspace"] for item in new_items} >= {"ext_uber", "ext_evcharge", "ext_youtube", "ext_glassdoor"}


def test_sources_cover_every_workspace_and_the_manifests_exist():
    sources = load_sources(HOLDOUT / "sources.yaml")
    assert {case.workspace for case in load_ext_cases(CASES)} == set(sources)
    for workspace, files in sources.items():
        assert files and all(name.endswith(".csv") for name in files), workspace


# ---- 2. no overlap with the 33 T54 questions ------------------------------------------------------------------------

def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def test_no_question_repeats_a_t54_question_by_word_overlap():
    old = [(item["id"], _words(item["question_en"])) for item in _raw_cases(T54_CASES)]
    assert len(old) == 33
    worst = (0.0, "", "")
    for item in _raw_cases(CASES):
        mine = _words(item["question_en"])
        for old_id, theirs in old:
            score = len(mine & theirs) / len(mine | theirs)
            worst = max(worst, (score, item["id"], old_id))
    assert worst[0] < 0.6, worst


def test_a_question_that_names_a_number_has_a_gold_sql_with_that_limit():
    for item in _raw_cases(CASES):
        count = requested_count(item["question"])
        if count is not None:
            assert re.search(rf"limit {count}\b", item["gold_sql"].lower()), (item["id"], count)
    assert requested_count("Năm ngành nào có nhiều công ty nhất trong dữ liệu?") == 5


# ---- 3. databases and gold ---------------------------------------------------------------------------------------

@needs_data
def test_every_workspace_opens_and_every_column_has_a_meaning():
    cases = load_ext_cases(CASES)
    catalogs = open_catalogs(cases, DATA / "db", HOLDOUT)
    try:
        assert sorted(catalogs) == sorted(load_sources(HOLDOUT / "sources.yaml"))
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
    catalogs = open_catalogs(cases, DATA / "db", HOLDOUT)
    try:
        for case in cases:
            stored = json.loads((DATA / "gold" / f"{case.id}.json").read_text(encoding="utf-8"))
            assert stored["gold_sql"] == case.gold_sql, case.id
            expected = ExecutionResult(columns=stored["columns"], column_types=["x"] * len(stored["columns"]),
                                       rows=stored["rows"], row_count=len(stored["rows"]))
            result = execute(catalogs[case.workspace], case.gold_sql, 1000, 20)
            assert result.error is None, f"{case.id}: {result.error}"
            assert result.row_count >= 1 and compare_results(expected, result, False).match, case.id
    finally:
        for catalog in catalogs.values():
            catalog.close()


# ---- 4. a bench outside bench/ext: sources, loader, insight-e2e with a fake LLM ------------------------------------

def test_build_workspace_reads_the_sources_of_another_bench(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "sales.csv").write_text("city,amount\nHanoi,10\nHue,20\n", encoding="utf-8")
    (tmp_path / "sources.yaml").write_text("ext_tiny:\n- sales.csv\n", encoding="utf-8")
    sources = load_sources(tmp_path / "sources.yaml")
    summary = build_workspace("ext_tiny", raw, tmp_path / "db", tmp_path / "ext", sources)
    assert summary["tables"] == ["sales"]
    assert (tmp_path / "db" / "ext_tiny.duckdb").is_file()
    assert (tmp_path / "ext" / "manifests" / "ext_tiny.yaml").is_file()
    with pytest.raises(KeyError):
        build_workspace("ext_tiny", raw, tmp_path / "db", tmp_path / "ext")  # not one of the T54 workspaces


def test_loader_takes_a_new_workspace_only_when_its_manifest_is_beside_the_cases(tmp_path):
    item = {"id": "x1", "workspace": "ext_tiny", "shape": "list", "question": "Câu?", "question_en": "q",
            "reference_en": "r", "goal_en": "g", "gold_sql": "select 1", "reference_check": "match",
            "domain": "other", "source": "t"}
    path = tmp_path / "cases.yaml"
    path.write_text(yaml.safe_dump({"cases": [item]}, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError, match="workspace không hợp lệ"):
        load_ext_cases(path)
    (tmp_path / "manifests").mkdir()
    (tmp_path / "manifests" / "ext_tiny.yaml").write_text("dataset: {}\n", encoding="utf-8")
    assert [case.id for case in load_ext_cases(path)] == ["x1"]


def test_ext_build_accepts_a_sources_file():
    args = _parser().parse_args(["ext-build", "--sources", "bench/ext_holdout/sources.yaml", "--ext-dir",
                                 "bench/ext_holdout", "--db-dir", "d"])
    assert args.sources.endswith("sources.yaml") and args.ext_dir == "bench/ext_holdout"
    assert ext_eval.load_sources  # exported for the command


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
            return InsightOutputV2(ket_luan="Giá cước trung bình khoảng 11,35.", phat_hien=["Trung vị là 8,5."],
                                   luu_y="", gia_thuyet="", next_questions=["Q1", "Q2", "Q3"]), Usage(
                calls=1, input_tokens=50, output_tokens=30)
        if schema is InsightOutput:
            return InsightOutput(insight="Giá cước trung bình khoảng 11,35.", next_questions=["Q1", "Q2"]), Usage(
                calls=1, input_tokens=40, output_tokens=10)
        raise AssertionError(schema)


@needs_data
def test_insight_e2e_runs_on_two_items_of_the_new_bench(tmp_path):
    cases = [case for case in load_ext_cases(CASES) if case.id in {"h05", "h20"}]
    assert {case.workspace for case in cases} == {"ext_uber", "ext_glassdoor"}
    llm = ScriptedLLM({case.question: case.gold_sql for case in cases})
    settings = Settings(planner=False, knowledge=False, insight=True, clarify=False, max_repairs=1)
    catalogs = open_catalogs(cases, DATA / "db", HOLDOUT)
    out = tmp_path / "run"
    try:
        metrics = run_e2e(cases, ["V0", "V2"], llm, settings, catalogs, out, model="fake")
    finally:
        for catalog in catalogs.values():
            catalog.close()
    assert llm.calls.count("SQLCandidate") == 2
    records = [json.loads(line) for line in (out / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [record["id"] for record in records] == ["h05", "h20"]
    for record in records:
        assert record["error"] is None and record["sql_match"] is True and set(record["variants"]) == {"V0", "V2"}
    assert metrics["sql_match_rate"] == 1.0 and metrics["exec_error_rate"] == 0.0
