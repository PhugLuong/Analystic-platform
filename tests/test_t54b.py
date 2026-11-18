"""T54b: the expert-answer set on outside datasets and the full-pipeline insight run (fake LLM only)."""
from __future__ import annotations

import dataclasses
import json
import os
import re
from pathlib import Path

import duckdb
import pytest

from viqa.bench import ext_eval
from viqa.bench.__main__ import _parser
from viqa.bench.compare import compare_results
from viqa.bench.ext_eval import (
    WORKSPACE_FILES,
    ExtCase,
    build_ext_blind,
    load_ext_cases,
    numbers_vs_gold,
    open_catalogs,
    record_done,
    run_e2e,
)
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import ExecutionResult, InsightOutput, InsightOutputV2, SQLCandidate, Usage
from viqa.executor import execute

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "bench" / "ext"
CASES = EXT / "cases.yaml"


def _data_root() -> Path:
    candidates = [Path(os.environ["VIQA_EXT_BENCH"])] if os.environ.get("VIQA_EXT_BENCH") else []
    candidates.append(ROOT.parent / "data" / "ext_bench")
    if os.environ.get("VIQA_VNSTORE_DB"):
        candidates.append(Path(os.environ["VIQA_VNSTORE_DB"]).parent / "ext_bench")
    return next((path for path in candidates if (path / "db").is_dir() and (path / "gold").is_dir()), candidates[0])


DATA = _data_root()
needs_data = pytest.mark.skipif(not (DATA / "db").is_dir() or not (DATA / "gold").is_dir(),
                                reason="ext_bench databases not found")
VIETNAMESE = re.compile("[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]", re.IGNORECASE)


# ---- 1. the databases and the gold SQL ----------------------------------------------------------------------------

@needs_data
def test_every_workspace_opens_and_every_column_has_a_meaning():
    cases = load_ext_cases(CASES)
    catalogs = open_catalogs(cases, DATA / "db", EXT)
    try:
        assert sorted(catalogs) == sorted(WORKSPACE_FILES)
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
    catalogs = open_catalogs(cases, DATA / "db", EXT)
    try:
        for case in cases:
            stored = json.loads((DATA / "gold" / f"{case.id}.json").read_text(encoding="utf-8"))
            expected = ExecutionResult(columns=stored["columns"], column_types=["x"] * len(stored["columns"]),
                                       rows=stored["rows"], row_count=len(stored["rows"]))
            result = execute(catalogs[case.workspace], case.gold_sql, 1000, 20)
            assert result.error is None, f"{case.id}: {result.error}"
            assert compare_results(expected, result, False).match, case.id
    finally:
        for catalog in catalogs.values():
            catalog.close()


# ---- 2. the cases file ---------------------------------------------------------------------------------------------

def test_cases_file_has_33_complete_vietnamese_items():
    cases = load_ext_cases(CASES)
    assert [case.id for case in cases] == [f"e{number:02d}" for number in range(1, 34)]
    for case in cases:
        assert VIETNAMESE.search(case.question) and case.question != case.question_en, case.id
        assert case.workspace in WORKSPACE_FILES and ".csv" not in case.gold_sql, case.id
        assert (EXT / "manifests" / f"{case.workspace}.yaml").is_file()
        assert (EXT / "catalog" / f"{case.workspace}.csv").is_file()
    assert {case.workspace for case in cases} == set(WORKSPACE_FILES)
    e04 = next(case for case in cases if case.id == "e04")
    assert '"Processed"' in e04.question and "Processed" in e04.question_en


def test_a_case_missing_a_field_is_refused(tmp_path):
    path = tmp_path / "cases.yaml"
    path.write_text("cases:\n- {id: x1, workspace: ext_flag43, shape: list, question: 'Câu?'}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="thiếu trường"):
        load_ext_cases(path)


# ---- 3. insight-e2e with a fake LLM --------------------------------------------------------------------------------

class ScriptedLLM:
    """Answers by schema: the SQL of the question, one insight text per kind of insight. Counts the calls."""

    def __init__(self, sql_by_question: dict[str, str]):
        self.sql_by_question = sql_by_question
        self.calls: list[str] = []

    def complete(self, messages, schema):
        self.calls.append(schema.__name__)
        if schema is SQLCandidate:
            text = " ".join(message["content"] for message in messages)
            sql = next((sql for question, sql in self.sql_by_question.items() if question in text),
                       "SELECT * FROM bang_khong_co")
            return SQLCandidate(sql=sql), Usage(calls=1, input_tokens=100, output_tokens=20)
        if schema is InsightOutputV2:
            return InsightOutputV2(ket_luan="Kinh doanh dẫn đầu với 300.", phat_hien=["Nhân sự đứng thứ hai với 100."],
                                   luu_y="", gia_thuyet="", next_questions=["Q1", "Q2", "Q3"]), Usage(
                calls=1, input_tokens=50, output_tokens=30)
        if schema is InsightOutput:
            return InsightOutput(insight="Kinh doanh dẫn đầu với 300.", next_questions=["Q1", "Q2"]), Usage(
                calls=1, input_tokens=40, output_tokens=10)
        raise AssertionError(schema)


def _case(case_id: str, question: str, sql: str) -> ExtCase:
    return ExtCase(id=case_id, workspace="ext_flag43", shape="ranking", question=question,
                   question_en="en " + question, reference_en="ref", goal_en="goal", gold_sql=sql,
                   reference_check="match", domain="other", source="test")


@pytest.fixture()
def tiny(tmp_path):
    path = tmp_path / "tiny.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE chi (phong_ban VARCHAR, so_tien BIGINT)")
    con.execute("INSERT INTO chi VALUES ('Kinh doanh', 300), ('Kinh doanh', 0), ('Nhân sự', 100), ('Tài chính', 50)")
    con.close()
    gold = "SELECT phong_ban, SUM(so_tien) AS tong FROM chi GROUP BY 1 ORDER BY 2 DESC"
    cases = [_case("t1", "Tổng chi theo phòng ban Alpha?", gold), _case("t2", "Tổng chi theo phòng ban Beta?", gold)]
    llm = ScriptedLLM({"Alpha": gold, "Beta": gold})
    settings = Settings(planner=False, knowledge=False, insight=True, clarify=False, max_repairs=1)
    catalog = Catalog(path)
    yield cases, llm, settings, {"ext_flag43": catalog}
    catalog.close()


def test_insight_e2e_writes_every_record_resumes_and_makes_the_sql_once(tiny, tmp_path):
    cases, llm, settings, catalogs = tiny
    out = tmp_path / "run"
    metrics = run_e2e(cases, ["V0", "V2"], llm, settings, catalogs, out, model="fake")
    assert llm.calls.count("SQLCandidate") == 2  # one SQL per case, shared by both variants
    assert llm.calls.count("InsightOutput") == 2 and llm.calls.count("InsightOutputV2") == 2
    records = [json.loads(line) for line in (out / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [record["id"] for record in records] == ["t1", "t2"]
    for record in records:
        assert record["sql"].startswith("SELECT") and record["error"] is None and record["row_count"] == 3
        assert record["sql_match"] is True and len(record["result_head"]) == 3
        assert set(record["variants"]) == {"V0", "V2"}
        v2 = record["variants"]["V2"]
        assert v2["insight_parts"]["ket_luan"].startswith("Kinh doanh") and v2["next_questions"] == ["Q1", "Q2", "Q3"]
        assert {"insight", "insight_source", "insight_dropped", "usage"} <= set(v2)
        assert record["tokens"]["total"] == 120 + record["tokens"]["V0"] + record["tokens"]["V2"]
    assert metrics["sql_match_rate"] == 1.0 and metrics["exec_error_rate"] == 0.0
    assert metrics["variants"]["V2"]["fallback_rate"] == 0.0
    assert json.loads((out / "metrics.json").read_text(encoding="utf-8")) == metrics
    before = len(llm.calls)
    run_e2e(cases, ["V0", "V2"], llm, settings, catalogs, out, model="fake", resume=True)
    assert len(llm.calls) == before  # nothing is asked again
    assert len((out / "cases.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_resume_redoes_only_what_is_missing_and_one_bad_case_does_not_stop_the_run(tiny, tmp_path):
    cases, llm, settings, catalogs = tiny
    bad = dataclasses.replace(cases[1], id="t3", question="Câu hỏng Gamma?")
    out = tmp_path / "run"
    run_e2e([*cases[:1], bad], ["V0"], llm, settings, catalogs, out, model="fake")  # Gamma gets a missing table
    first = {json.loads(line)["id"]: json.loads(line) for line in (out / "cases.jsonl").read_text("utf-8").splitlines()}
    assert first["t1"]["error"] is None and first["t3"]["sql_match"] is False and first["t3"]["variants"] == {}
    assert first["t3"]["exec_failed"] is True and first["t3"]["error"] and first["t3"]["row_count"] == 0
    calls = len(llm.calls)
    run_e2e([*cases[:1], bad], ["V0", "V2"], llm, settings, catalogs, out, model="fake", resume=True)
    added = llm.calls[calls:]
    assert added.count("SQLCandidate") == 1 and "InsightOutputV2" in added  # t1 lacks V2; t3 failed for real: kept
    assert record_done({"error": "boom", "variants": {}}, ["V0"]) is False
    assert record_done({"error": "boom", "exec_failed": True, "variants": {}}, ["V0"]) is True


# ---- 4. numbers against the gold result ----------------------------------------------------------------------------

GOLD = ExecutionResult(columns=["phong_ban", "tong"], column_types=["VARCHAR", "DOUBLE"],
                       rows=[["Kinh doanh", 300.0], ["Nhân sự", 100.0], ["Tài chính", 50.0]], row_count=3)
CASE = _case("n1", "Tổng chi theo phòng ban?", "SELECT 1")


def test_numbers_vs_gold_counts_matches_mismatches_and_skips_years():
    assert numbers_vs_gold("Kinh doanh dẫn đầu với 300, Nhân sự có 100.", GOLD, CASE) == (2, 2)
    assert numbers_vs_gold("Kinh doanh dẫn đầu với 420 và Nhân sự có 100.", GOLD, CASE) == (1, 2)
    assert numbers_vs_gold("Năm 2024, Kinh doanh có 300 (tháng 10/2024, top 3).", GOLD, CASE) == (1, 1)
    # rounding: 66,7% is two thirds of 450 written to one decimal; 290 is neither a value nor within 0,5%
    assert numbers_vs_gold("Kinh doanh chiếm 66,7% tổng.", GOLD, CASE) == (1, 1)
    assert numbers_vs_gold("Kinh doanh có 290.", GOLD, CASE) == (0, 1)
    assert numbers_vs_gold("Kinh doanh có 300,4.", GOLD, CASE) == (1, 1)  # within 0,5%
    assert numbers_vs_gold("Không có số nào.", GOLD, CASE) == (0, 0)


# ---- 5. the blind sheet --------------------------------------------------------------------------------------------

def _run_dir(tmp_path, ids):
    run = tmp_path / "run"
    run.mkdir()
    lines = []
    for case_id in ids:
        record = {"id": case_id, "model": "fake", "question": f"Câu {case_id}?", "question_en": "q",
                  "reference_en": "r",
                  "reference_check": "match", "sql_match": True,
                  "gold_result": {"columns": ["a"], "rows": [[1]], "row_count": 1},
                  "variants": {name: {"insight": f"{name} {case_id}", "next_questions": [f"{name} tiếp"],
                                      "insight_parts": None} for name in ("V0", "V2")}}
        lines.append(json.dumps(record, ensure_ascii=False))
    (run / "cases.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (run / "meta.json").write_text(json.dumps({"model": "fake", "variants": ["V0", "V2"]}), encoding="utf-8")
    return run


def test_ext_blind_writes_the_sheet_and_the_key_in_a_seeded_order(tmp_path):
    ids = [f"e{number:02d}" for number in range(1, 21)]
    run = _run_dir(tmp_path, ids)
    key = build_ext_blind(run, tmp_path / "a", seed=54)
    again = build_ext_blind(run, tmp_path / "b", seed=54)
    other = build_ext_blind(run, tmp_path / "c", seed=7)
    assert key["labels"] == again["labels"] and key["labels"] != other["labels"]
    assert json.loads((tmp_path / "a" / "key.json").read_text(encoding="utf-8"))["labels"] == key["labels"]
    sheet = [json.loads(line) for line in (tmp_path / "a" / "blind.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [item["id"] for item in sheet] == ids
    for item in sheet:
        assert {"id", "question", "question_en", "reference_en", "gold_result", "reference_check",
                "system_sql_match", "A", "B"} <= set(item)
        assert item["A"]["insight"] == f"{key['labels'][item['id']]['A']} {item['id']}"
        assert item["B"]["next_questions"] == [f"{key['labels'][item['id']]['B']} tiếp"]
    assert {label["A"] for label in key["labels"].values()} == {"V0", "V2"}  # both orders occur


def test_commands_are_registered():
    parser = _parser()
    args = parser.parse_args(["insight-e2e", "--cases", "x.yaml", "--model", "m", "--variants", "V0,V2", "--out", "o",
                              "--resume", "--ids", "e01,e02"])
    assert args.command == "insight-e2e" and args.resume and args.ids == "e01,e02"
    assert parser.parse_args(["ext-blind", "--run", "r", "--out", "o", "--seed", "54"]).seed == 54
    assert parser.parse_args(["ext-build"]).command == "ext-build"
    assert ext_eval.DEFAULT_CASES == "bench/ext/cases.yaml"
