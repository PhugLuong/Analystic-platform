import json
import os
from datetime import datetime
from decimal import Decimal

import duckdb
import pytest

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

import litellm  # noqa: E402

from viqa.bench.cases import BenchCase
from viqa.bench.gold import check_gold
from viqa.bench.metrics import diff_runs, render_summary_md, summarize
from viqa.bench.runner import OracleLLM, run_benchmark
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import SQLCandidate, Usage
from viqa.llm import FakeLLM, LLMError
from viqa.pipeline import Pipeline

SETTINGS = Settings(max_repairs=1, row_limit=100, query_timeout_s=5, planner=False)
GOOD_SQL = "SELECT COUNT(*) AS n FROM products"


def case(case_id="q1", sql=GOOD_SQL):
    return BenchCase(id=case_id, question="Có bao nhiêu sản phẩm?", group="single_table", split="dev", gold_sql=sql)


def meta(model="fake"):
    return {"model": model, "cases_sha256": "cases", "prompt_sha256": {"sql.md": "prompt"}, "split": "dev"}


def latest_records(path):
    records = [json.loads(line) for line in (path / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    return {record["id"]: record for record in records}


def test_oracle_has_perfect_in_scope_ea_and_vsr_but_oos_is_wrong(catalog, tmp_path):
    cases = [case(), BenchCase(id="oos", question="Chính sách?", group="out_of_scope", split="dev")]
    summary = run_benchmark(cases, catalog, lambda item: OracleLLM(item), SETTINGS, tmp_path / "run", meta=meta())
    assert summary["overall"]["ea_in_scope"] == 1.0
    assert summary["overall"]["vsr"] == 1.0
    assert latest_records(tmp_path / "run")["oos"]["correct"] is False


@pytest.mark.parametrize(("repaired_sql", "scr_correct"), [(GOOD_SQL, 1.0), ("SELECT 0 AS n", 0.0)])
def test_execution_error_then_repair_metrics(catalog, tmp_path, repaired_sql, scr_correct):
    llm = FakeLLM([SQLCandidate(sql="SELECT nope FROM products"), SQLCandidate(sql=repaired_sql)])
    summary = run_benchmark([case()], catalog, lambda _: llm, SETTINGS, tmp_path / str(scr_correct), meta=meta())
    record = latest_records(tmp_path / str(scr_correct))["q1"]
    assert record["first_error"] and record["executed"]
    assert summary["overall"]["scr"] == 1.0
    assert summary["overall"]["scr_correct"] == scr_correct


def test_safety_rejection_is_not_in_scr_denominator(catalog, tmp_path):
    llm = FakeLLM([SQLCandidate(sql="DELETE FROM products")])
    summary = run_benchmark([case()], catalog, lambda _: llm, SETTINGS, tmp_path / "run", meta=meta())
    record = latest_records(tmp_path / "run")["q1"]
    assert record["first_safety_rejected"] and not record["first_error"]
    assert summary["overall"]["scr"] is None
    assert summary["overall"]["n_safety_rejected"] == 1


class RaisingLLM:
    def __init__(self, errors):
        self.errors = list(errors)

    def complete(self, messages, schema):
        item = self.errors.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item, Usage(calls=1)


def test_provider_errors_retry_exclude_and_zero_token_detection(catalog, tmp_path):
    succeeds = RaisingLLM([TimeoutError("once"), SQLCandidate(sql=GOOD_SQL)])
    run_benchmark(
        [case("retry")], catalog, lambda _: succeeds, SETTINGS, tmp_path / "retry", meta=meta(), provider_retries=1
    )
    assert latest_records(tmp_path / "retry")["retry"]["run_attempt"] == 2
    assert latest_records(tmp_path / "retry")["retry"]["provider_error"] is False

    always = RaisingLLM([TimeoutError("one"), TimeoutError("two")])
    summary = run_benchmark(
        [case("excluded")], catalog, lambda _: always, SETTINGS, tmp_path / "excluded", meta=meta(), provider_retries=1
    )
    assert summary["overall"]["n_excluded_provider"] == 1
    assert summary["overall"]["n"] == 0 and summary["overall"]["ea"] is None

    zero = RaisingLLM([LLMError("bad JSON", usage=Usage(calls=1, input_tokens=10, output_tokens=0))])
    run_benchmark([case("zero")], catalog, lambda _: zero, SETTINGS, tmp_path / "zero", meta=meta(), provider_retries=0)
    assert latest_records(tmp_path / "zero")["zero"]["provider_error"] is True


def test_litellm_rate_limit_error_is_retried_after_configured_wait(catalog, monkeypatch, tmp_path):
    error = litellm.RateLimitError("rate limited", llm_provider="test", model="fake")
    llm = RaisingLLM([error, SQLCandidate(sql=GOOD_SQL)])
    out = tmp_path / "rate-limit"
    sleeps = []
    monkeypatch.setattr("viqa.bench.runner.time.sleep", sleeps.append)

    run_benchmark(
        [case("rate_limit")],
        catalog,
        lambda _: llm,
        SETTINGS,
        out,
        meta=meta(),
        provider_retries=1,
        retry_wait_s=5,
    )

    records = [json.loads(line) for line in (out / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sleeps == [5]
    assert records[0]["provider_error"] is True
    assert records[0]["internal_error"] is False
    assert records[1]["provider_error"] is False
    assert records[1]["correct"] is True


def test_internal_error_counts_as_wrong_without_retry_while_timeout_retries(catalog, tmp_path):
    internal = RaisingLLM([KeyError("bug"), SQLCandidate(sql=GOOD_SQL)])
    summary = run_benchmark(
        [case("internal")],
        catalog,
        lambda _: internal,
        SETTINGS,
        tmp_path / "internal",
        meta=meta(),
        provider_retries=1,
    )
    record = latest_records(tmp_path / "internal")["internal"]
    assert record["internal_error"] is True
    assert record["provider_error"] is False
    assert record["correct"] is False
    assert record["run_attempt"] == 1
    assert summary["overall"]["n_internal_error"] == 1
    assert summary["internal_error_ids"] == ["internal"]
    assert "internal" in render_summary_md(summary)

    timeout = RaisingLLM([TimeoutError("once"), SQLCandidate(sql=GOOD_SQL)])
    run_benchmark(
        [case("timeout")], catalog, lambda _: timeout, SETTINGS, tmp_path / "timeout", meta=meta(), provider_retries=1
    )
    assert latest_records(tmp_path / "timeout")["timeout"]["run_attempt"] == 2


def test_benchmark_artifacts_redact_configured_api_key(catalog, monkeypatch, tmp_path):
    secret = "sk-test-SECRET"
    monkeypatch.setenv("MISTRAL_API_KEY", secret)
    settings = Settings(max_repairs=1, api_key_env="MISTRAL_API_KEY")
    out = tmp_path / "redacted"

    run_benchmark(
        [case("secret")],
        catalog,
        lambda _: RaisingLLM([KeyError(secret)]),
        settings,
        out,
        meta=meta(),
        provider_retries=0,
    )

    for name in ("cases.jsonl", "summary.json", "summary.md"):
        assert secret not in (out / name).read_text(encoding="utf-8")


def test_summary_markdown_lists_internal_error_ids(catalog, tmp_path):
    out = tmp_path / "internal-summary"
    run_benchmark(
        [case("broken_case")],
        catalog,
        lambda _: RaisingLLM([KeyError("bug")]),
        SETTINGS,
        out,
        meta=meta(),
        provider_retries=0,
    )

    markdown = (out / "summary.md").read_text(encoding="utf-8")
    internal_section = markdown.split("## Câu lỗi nội bộ", maxsplit=1)[1].split("## Câu sai", maxsplit=1)[0]
    assert "broken_case" in internal_section


def test_resume_only_runs_missing_or_provider_error_and_checks_meta(catalog, tmp_path):
    cases = [case("a"), case("b"), case("c")]
    clients = {item.id: FakeLLM([SQLCandidate(sql=GOOD_SQL)]) for item in cases}
    out = tmp_path / "run"
    run_benchmark(cases, catalog, lambda item: clients[item.id], SETTINGS, out, meta=meta())
    lines = (out / "cases.jsonl").read_text(encoding="utf-8").splitlines()
    (out / "cases.jsonl").write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    rerun = {item.id: FakeLLM([SQLCandidate(sql=GOOD_SQL)]) for item in cases}
    run_benchmark(cases, catalog, lambda item: rerun[item.id], SETTINGS, out, meta=meta(), resume=True)
    assert [len(rerun[item.id].calls) for item in cases] == [0, 0, 1]
    with pytest.raises(ValueError):
        run_benchmark(cases, catalog, lambda item: rerun[item.id], SETTINGS, out, meta=meta("other"), resume=True)
    with pytest.raises(ValueError):
        run_benchmark(cases, catalog, lambda item: rerun[item.id], SETTINGS, out, meta=meta())


def test_invalid_gold_prevents_llm_calls(catalog, tmp_path):
    llm = FakeLLM([SQLCandidate(sql=GOOD_SQL)])
    with pytest.raises(ValueError):
        run_benchmark(
            [case(sql="SELECT nope FROM products")], catalog, lambda _: llm, SETTINGS, tmp_path / "run", meta=meta()
        )
    assert llm.calls == []


def test_summarize_hand_calculated_and_zero_denominators(tmp_path):
    path = tmp_path / "cases.jsonl"
    base = {
        "split": "dev",
        "group": "g",
        "difficulty": "easy",
        "provider_error": False,
        "first_safety_rejected": False,
        "usage": {"calls": 1, "input_tokens": 10, "output_tokens": 5},
        "latency_ms": 10,
    }
    rows = [
        dict(
            base,
            id="a",
            gold_sql="SELECT 1",
            correct=True,
            correct_strict=True,
            executed=True,
            first_error=True,
            schema_link_error=False,
        ),
        dict(
            base,
            id="b",
            gold_sql="SELECT 1",
            correct=False,
            correct_strict=False,
            executed=True,
            first_error=True,
            schema_link_error=True,
        ),
        dict(
            base,
            id="c",
            gold_sql=None,
            correct=False,
            correct_strict=False,
            executed=False,
            first_error=False,
            schema_link_error=None,
        ),
    ]
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    summary = summarize(path)
    overall = summary["overall"]
    assert overall["ea"] == pytest.approx(1 / 3) and overall["vsr"] == 1.0
    assert overall["scr"] == 1.0 and overall["scr_correct"] == 0.5
    assert overall["schema_link_error_rate"] == 0.5
    assert 0 <= overall["ea_ci95"][0] <= overall["ea_ci95"][1] <= 1
    only_oos = tmp_path / "oos.jsonl"
    only_oos.write_text(json.dumps(rows[2]), encoding="utf-8")
    assert summarize(only_oos)["overall"]["vsr"] is None


def test_scr_only_counts_in_scope_first_errors(tmp_path):
    rows = [
        {
            "id": "oos",
            "group": "out_of_scope",
            "difficulty": "out_of_scope",
            "split": "dev",
            "gold_sql": None,
            "provider_error": False,
            "first_error": True,
            "executed": True,
            "correct": True,
        },
        {
            "id": "in_scope",
            "group": "single_table",
            "difficulty": "easy",
            "split": "dev",
            "gold_sql": "SELECT 1",
            "provider_error": False,
            "first_error": True,
            "executed": False,
            "correct": False,
        },
    ]
    path = tmp_path / "cases.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    overall = summarize(path)["overall"]
    assert overall["n_first_error"] == 1
    assert overall["scr"] == 0.0
    assert overall["scr_correct"] == 0.0


def test_summarize_uses_latest_record_and_wilson_interval_for_seven_of_eight(tmp_path):
    rows = [{"id": "same", "provider_error": True, "correct": False}]
    rows.extend(
        {
            "id": f"q{index}",
            "group": "g",
            "difficulty": "easy",
            "split": "dev",
            "gold_sql": "SELECT 1",
            "provider_error": False,
            "correct": index < 7,
        }
        for index in range(8)
    )
    rows.append(
        {
            "id": "same",
            "group": "g",
            "difficulty": "easy",
            "split": "dev",
            "gold_sql": "SELECT 1",
            "provider_error": False,
            "correct": True,
        }
    )
    path = tmp_path / "cases.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    summary = summarize(path)
    assert "same" not in summary["excluded_provider_ids"]

    seven_of_eight = tmp_path / "seven.jsonl"
    seven_of_eight.write_text("\n".join(json.dumps(row) for row in rows[1:9]), encoding="utf-8")
    assert summarize(seven_of_eight)["overall"]["ea_ci95"] == pytest.approx([0.5291, 0.9776], abs=1e-3)


def test_check_gold_reports_nondeterministic_results(monkeypatch, catalog):
    from viqa.contracts import ExecutionResult

    results = [
        ExecutionResult(columns=["n"], rows=[[1]], row_count=1),
        ExecutionResult(columns=["n"], rows=[[2]], row_count=1),
    ]
    monkeypatch.setattr("viqa.bench.gold.execute", lambda *args: results.pop(0))
    assert "không tất định" in check_gold([case()], catalog, SETTINGS)[0]


def test_matching_result_is_wrong_when_plan_says_out_of_scope(catalog, tmp_path):
    from viqa.contracts import AnalysisPlan, Answer, ExecutionResult

    class OutOfScopePipeline:
        def __init__(self, *args, **kwargs):
            pass

        def run(self, question):
            return Answer(
                question=question,
                plan=AnalysisPlan(in_scope=False),
                sql=GOOD_SQL,
                result=ExecutionResult(columns=["n"], rows=[[3]], row_count=1),
            )

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr("viqa.bench.runner.Pipeline", OutOfScopePipeline)
        run_benchmark([case()], catalog, lambda _: FakeLLM([]), SETTINGS, tmp_path / "run", meta=meta())
    assert latest_records(tmp_path / "run")["q1"]["correct"] is False


def test_diff_runs_counts_four_cells(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    left = [("both", True), ("neither", False), ("only_a", True), ("only_b", False)]
    right = [("both", True), ("neither", False), ("only_a", False), ("only_b", True)]
    for folder, rows in [(a, left), (b, right)]:
        (folder / "cases.jsonl").write_text(
            "\n".join(json.dumps({"id": i, "correct": c, "provider_error": False}) for i, c in rows), encoding="utf-8"
        )
    diff = diff_runs(a, b)
    assert [diff[key] for key in ("both_correct", "both_wrong", "only_a", "only_b")] == [1, 1, 1, 1]


def test_pipeline_run_preserves_python_types_while_stream_payload_stays_json(tmp_path):
    database = tmp_path / "typed.duckdb"
    connection = duckdb.connect(str(database))
    connection.execute("CREATE TABLE typed(amount DECIMAL(10,2), happened_at TIMESTAMP)")
    connection.execute("INSERT INTO typed VALUES (12.30, TIMESTAMP '2018-01-01 00:00:00')")
    connection.close()
    catalog = Catalog(database)
    sql = "SELECT amount, happened_at FROM typed"
    try:
        answer = Pipeline(catalog, FakeLLM([SQLCandidate(sql=sql)]), SETTINGS).run("q")
        assert answer.result is not None
        assert isinstance(answer.result.rows[0][0], Decimal)
        assert isinstance(answer.result.rows[0][1], datetime)

        events = list(Pipeline(catalog, FakeLLM([SQLCandidate(sql=sql)]), SETTINGS).stream("q"))
        done = next(event for event in events if event.type == "done")
        json.dumps(done.payload)
        assert done.payload["answer"]["result"]["rows"] == [["12.30", "2018-01-01T00:00:00"]]
    finally:
        catalog.close()
