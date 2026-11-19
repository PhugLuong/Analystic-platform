"""T57e: the third held-out set (25 InsightBench questions on flags not used in T54), its `answer:` blocks and the
reading-comprehension questions. Fake LLM only; the database tests are skipped when `data/ext_bench4` is missing."""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path

import pytest
import yaml

from viqa.bench.answer_match import AnswerSpec, answer_match
from viqa.bench.ext_eval import load_ext_cases, load_sources, open_catalogs, run_e2e
from viqa.config import Settings
from viqa.contracts import ExecutionResult, InsightOutput, InsightOutputV2, SQLCandidate, Usage
from viqa.executor import execute
from viqa.resultshape import requested_count

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "bench"
HOLDOUT3 = BENCH / "ext_holdout3"
CASES = HOLDOUT3 / "cases.yaml"
OLD_SETS = [BENCH / "ext", BENCH / "ext_holdout", BENCH / "ext_holdout2"]
VIETNAMESE = re.compile("[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]", re.IGNORECASE)
QUESTIONS = ("q_main", "q_detail", "q_compare")
T54_FLAGS = {1, 4, 28, 43}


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


DATA4 = _data_dir("ext_bench4")
needs_data = pytest.mark.skipif(DATA4 is None, reason="ext_bench4 databases not found")


def _stored(case_id: str) -> dict:
    return json.loads((DATA4 / "gold" / f"{case_id}.json").read_text(encoding="utf-8"))


# ---- 1. the cases file -------------------------------------------------------------------------------------------

def test_cases_file_loads_25_items_with_the_required_distribution():
    cases = load_ext_cases(CASES)
    raw = _raw_cases(CASES)
    assert [case.id for case in cases] == [f"k{number:02d}" for number in range(1, 26)]
    for case in cases:
        assert VIETNAMESE.search(case.question) and case.question != case.question_en, case.id
        assert ".csv" not in case.gold_sql and case.reference_check in {"match", "mismatch", "not_numeric"}, case.id
        assert case.source == "InsightBench" and case.goal_en and case.reference_en, case.id
        assert (HOLDOUT3 / "manifests" / f"{case.workspace}.yaml").is_file()
        assert (HOLDOUT3 / "catalog" / f"{case.workspace}.csv").is_file()
    shapes = Counter(case.shape for case in cases)
    assert shapes["ranking"] >= 7 and shapes["comparison"] >= 5 and shapes["trend"] >= 4
    assert shapes["single_value"] >= 3 and shapes["list"] >= 2
    mismatches = [item for item in raw if item["reference_check"] == "mismatch"]
    assert mismatches and all(item["reference_check_note"] for item in mismatches)
    for item in raw:
        assert item["reference_check_note"] or item["reference_check"] != "mismatch", item["id"]


def test_the_set_uses_flags_and_findings_that_t54_did_not_use():
    raw = _raw_cases(CASES)
    flags = {int(re.search(r"Flag (\d+)", item["dataset"]).group(1)) for item in raw}
    assert not (flags & T54_FLAGS) and len(flags) >= 6
    old = {item["reference_en"] for directory in OLD_SETS for item in _raw_cases(directory / "cases.yaml")}
    assert all(item["reference_en"] not in old for item in raw)
    assert max(Counter(item["workspace"] for item in raw).values()) <= 6


def test_the_set_has_a_time_axis_and_text_labels():
    raw = _raw_cases(CASES)
    trends = [item for item in raw if item["shape"] == "trend"]
    assert len(trends) >= 4 and len({item["workspace"] for item in trends}) >= 3
    assert len([item for item in raw if item["shape"] in {"ranking", "comparison", "list"}]) >= 15


def test_the_set_has_at_least_three_t57b_forms():
    """Question forms T57b fixes: per-item grouping, numbered ranking, first-versus-last change, weekday and months."""
    raw = _raw_cases(CASES)
    grouping = [i["id"] for i in raw if re.search(r"\b(từng|mỗi|giữa các)\b", i["question"], re.IGNORECASE)]
    numbered = [i["id"] for i in raw
                if requested_count(i["question"]) is not None and i["shape"] in {"ranking", "list"}]
    first_last = [i["id"] for i in raw if "cuối" in i["question"] and "đầu" in i["question"]]
    weekday = [i["id"] for i in raw if "trong tuần" in i["question"]]
    months = [i["id"] for i in raw if "theo từng tháng" in i["question"]]
    assert grouping and numbered and first_last and weekday and months
    forms = set(grouping) | set(numbered) | set(first_last) | set(weekday) | set(months)
    assert len(forms) >= 3
    assert {"k15"} <= set(weekday) and {"k16"} <= set(first_last)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def test_no_question_repeats_an_older_question_by_word_overlap():
    old = [(item["id"], _words(item["question_en"]), _vi_words(item["question"]))
           for directory in OLD_SETS for item in _raw_cases(directory / "cases.yaml")]
    assert len(old) == 88
    worst_en = worst_vi = (0.0, "", "")
    for item in _raw_cases(CASES):
        mine, mine_vi = _words(item["question_en"]), _vi_words(item["question"])
        for old_id, theirs, theirs_vi in old:
            worst_en = max(worst_en, (len(mine & theirs) / len(mine | theirs), item["id"], old_id))
            worst_vi = max(worst_vi, (len(mine_vi & theirs_vi) / len(mine_vi | theirs_vi), item["id"], old_id))
    assert worst_en[0] < 0.6 and worst_vi[0] < 0.6, (worst_en, worst_vi)


def _vi_words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def test_a_question_that_names_a_number_has_a_gold_sql_with_that_limit():
    named = 0
    for item in _raw_cases(CASES):
        count = requested_count(item["question"])
        if count is not None:
            named += 1
            assert re.search(rf"limit {count}\b", item["gold_sql"].lower()), (item["id"], count)
    assert named >= 5


def test_sources_cover_every_workspace_and_the_manifests_exist():
    sources = load_sources(HOLDOUT3 / "sources.yaml")
    assert {case.workspace for case in load_ext_cases(CASES)} == set(sources)
    for workspace, files in sources.items():
        assert files and all(name.endswith(".csv") for name in files), workspace


# ---- 2. the `answer:` blocks -----------------------------------------------------------------------------------

def test_every_case_has_a_valid_answer_block():
    raw = _raw_cases(CASES)
    for item, case in zip(raw, load_ext_cases(CASES), strict=True):
        block = item["answer"]
        assert isinstance(block["context_columns"], list) and block["rows"] in {"exact", "top", "prefix", "ends"}
        assert case.answer.rows == block["rows"] and list(case.answer.context_columns) == block["context_columns"]
    rows = Counter(item["answer"]["rows"] for item in raw)
    assert rows["exact"] >= 15 and rows["top"] >= 2 and rows["ends"] >= 1


@needs_data
def test_answer_columns_exist_in_the_gold_and_the_gold_matches_itself():
    for item in _raw_cases(CASES):
        stored = _stored(item["id"])
        block = item["answer"]
        names = [*block["context_columns"], *(name for group in block.get("either", []) for name in group)]
        assert set(names) <= set(stored["columns"]), item["id"]
        assert len(set(stored["columns"]) - set(block["context_columns"])) >= 1, item["id"]
        gold = ExecutionResult(columns=stored["columns"], column_types=["x"] * len(stored["columns"]),
                               rows=stored["rows"], row_count=len(stored["rows"]))
        outcome = answer_match(gold, gold, AnswerSpec.from_dict(block))
        assert outcome.match, (item["id"], outcome.reason)


@needs_data
def test_top_and_ends_blocks_sit_on_sorted_gold_results():
    for item in _raw_cases(CASES):
        mode = item["answer"]["rows"]
        if mode == "exact":
            continue
        stored = _stored(item["id"])
        assert len(stored["rows"]) >= 2, item["id"]
        numbers = [row[-1] for row in stored["rows"]]
        assert numbers == sorted(numbers, reverse=True), item["id"]
        if mode == "top":
            assert numbers[0] > numbers[1], item["id"]  # one clear leader


# ---- 3. databases and gold -------------------------------------------------------------------------------------

@needs_data
def test_every_workspace_opens_and_every_column_has_a_meaning():
    cases = load_ext_cases(CASES)
    catalogs = open_catalogs(cases, DATA4 / "db", HOLDOUT3)
    try:
        assert sorted(catalogs) == sorted(load_sources(HOLDOUT3 / "sources.yaml"))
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
    from viqa.bench.compare import compare_results

    cases = load_ext_cases(CASES)
    catalogs = open_catalogs(cases, DATA4 / "db", HOLDOUT3)
    try:
        for case in cases:
            stored = _stored(case.id)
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
    for case in (case for case in load_ext_cases(CASES) if case.shape == "trend"):
        labels = [row[0] for row in _stored(case.id)["rows"]]
        assert len(labels) >= 4 and labels == sorted(labels), case.id


# ---- 4. comprehension questions --------------------------------------------------------------------------------

def _comprehension() -> list[dict]:
    return yaml.safe_load((HOLDOUT3 / "comprehension.yaml").read_text(encoding="utf-8"))["items"]


def test_comprehension_has_every_id_and_three_questions():
    items = _comprehension()
    assert [item["id"] for item in items] == [case["id"] for case in _raw_cases(CASES)]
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


@needs_data
def test_detail_number_is_a_value_of_the_gold_result():
    for item in _comprehension():
        values = [value for row in _stored(item["id"])["rows"] for cell in row for value in _numbers(cell)]
        wanted = float(item["q_detail"]["number"])
        tolerance = float(item["q_detail"]["tolerance"])
        assert any(abs(value - wanted) <= max(tolerance * abs(value), 1e-9) for value in values), (
            item["id"], wanted, values[:6])


# ---- 5. insight-e2e with a fake LLM ----------------------------------------------------------------------------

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
            return InsightOutputV2(ket_luan="Chi phí trung bình khoảng 3.039,85.", phat_hien=["Cao nhất 11.770."],
                                   luu_y="", gia_thuyet="", next_questions=["Q1", "Q2", "Q3"]), Usage(
                calls=1, input_tokens=50, output_tokens=30)
        if schema is InsightOutput:
            return InsightOutput(insight="Chi phí trung bình khoảng 3.039,85.", next_questions=["Q1", "Q2"]), Usage(
                calls=1, input_tokens=40, output_tokens=10)
        raise AssertionError(schema)


@needs_data
def test_insight_e2e_runs_on_two_items_of_the_new_set(tmp_path):
    cases = [case for case in load_ext_cases(CASES) if case.id in {"k05", "k20"}]
    assert {case.workspace for case in cases} == {"ext_flag16", "ext_flag27"}
    llm = ScriptedLLM({case.question: case.gold_sql for case in cases})
    settings = Settings(planner=False, knowledge=False, insight=True, clarify=False, max_repairs=1)
    catalogs = open_catalogs(cases, DATA4 / "db", HOLDOUT3)
    out = tmp_path / "run"
    try:
        metrics = run_e2e(cases, ["V0", "V2"], llm, settings, catalogs, out, model="fake")
    finally:
        for catalog in catalogs.values():
            catalog.close()
    assert llm.calls.count("SQLCandidate") == 2
    records = [json.loads(line) for line in (out / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [record["id"] for record in records] == ["k05", "k20"]
    for record in records:
        assert record["error"] is None and record["sql_match"] is True and set(record["variants"]) == {"V0", "V2"}
        assert record["answer_match"] is True
    assert metrics["sql_match_rate"] == 1.0 and metrics["exec_error_rate"] == 0.0
