"""T17b: recommended chart, insight with checked numbers, next questions, server-side chart encoding."""
from __future__ import annotations

import json

import pytest

from viqa.chart import recommend_chart
from viqa.config import Settings
from viqa.contracts import AnalysisPlan, ExecutionResult, InsightOutput, SQLCandidate
from viqa.insight import compute_facts, numbers_supported, parse_numbers, write_insight
from viqa.llm import FakeLLM, LLMError
from viqa.pipeline import Pipeline

RANKING_SQL = ("SELECT p.product_name, COUNT(*) AS so_lan FROM order_products op "
               "JOIN products p ON p.product_id = op.product_id GROUP BY 1 ORDER BY 2 DESC")


def result(columns: list[tuple[str, str]], rows: list[list[object]]) -> ExecutionResult:
    return ExecutionResult(columns=[name for name, _ in columns], column_types=[dtype for _, dtype in columns],
                           rows=rows, row_count=len(rows))


def plan(shape: str = "other", intent: str = "") -> AnalysisPlan:
    return AnalysisPlan(answer_shape=shape, intent=intent)  # type: ignore[arg-type]


CATEGORY = [("danh_muc", "VARCHAR"), ("doanh_thu", "DOUBLE")]


@pytest.mark.parametrize(("data", "the_plan", "question", "kind", "channels"), [
    (result([("n", "BIGINT")], [[42]]), plan("single_value"), "", "kpi", {"y": "n"}),
    (result([("ngay", "DATE"), ("so_don", "BIGINT")], [["2018-01-01", 3], ["2018-02-01", 5]]), plan(), "",
     "line", {"x": "ngay", "y": "so_don"}),
    (result([("thang", "VARCHAR"), ("so_don", "BIGINT")], [["2017-01", 3], ["2017-02", 5]]), plan("list"), "",
     "line", {"x": "thang", "y": "so_don"}),
    (result([("thang", "VARCHAR"), ("kenh", "VARCHAR"), ("so_don", "BIGINT")],
            [["2017-01", "web", 3], ["2017-01", "app", 1], ["2017-02", "web", 5]]), plan("trend"), "",
     "line", {"x": "thang", "y": "so_don", "color": "kenh"}),
    (result([("vung", "VARCHAR"), ("kenh", "VARCHAR"), ("so_don", "BIGINT")],
            [["Bắc", "web", 3], ["Bắc", "app", 1], ["Nam", "web", 5]]), plan("comparison"), "",
     "groupedBar", {"x": "vung", "y": "so_don", "color": "kenh"}),
    (result(CATEGORY, [["A", 5.0], ["B", 3.0], ["C", 2.0]]), plan(), "Tỷ trọng doanh thu theo danh mục", "pie",
     {"y": "doanh_thu", "color": "danh_muc"}),
    (result(CATEGORY, [["A", 5.0], ["B", 3.0]]), plan("ranking"), "", "barH", {"x": "doanh_thu", "y": "danh_muc"}),
    (result(CATEGORY, [[f"M{i}", float(i)] for i in range(12)]), plan("list"), "", "barH",
     {"x": "doanh_thu", "y": "danh_muc"}),
    (result(CATEGORY, [["A", 5.0], ["B", 3.0]]), plan("comparison"), "", "barV", {"x": "danh_muc", "y": "doanh_thu"}),
    (result([("gia", "DOUBLE"), ("phi", "DOUBLE")], [[1.0, 2.0], [3.0, 4.0]]), plan(), "", "scatter",
     {"x": "gia", "y": "phi"}),
])
def test_recommended_chart_follows_shape_and_column_kinds(data, the_plan, question, kind, channels):
    spec = recommend_chart(data, the_plan, question, ordered=True)
    assert spec is not None and spec["chartKind"] == kind and spec["ordered"] is True and spec["reason"]
    assert {key: value["field"] for key, value in spec["channels"].items()} == channels
    assert all(value["aggregate"] == "none" for value in spec["channels"].values())


def test_no_chart_without_a_number_or_rows():
    assert recommend_chart(result([("a", "VARCHAR"), ("b", "VARCHAR")], [["x", "y"], ["z", "w"]]), plan()) is None
    assert recommend_chart(result(CATEGORY, []), plan()) is None


def test_facts_for_a_ranking_include_total_and_shares():
    data = result(CATEGORY, [["A", 6000.0], ["B", 2500.5], ["C", 1000.0], ["D", 499.5]])
    lines = compute_facts(data, plan("ranking")).lines
    assert lines[:7] == [  # T53a appends the keyed facts after these
        "Kết quả có 4 dòng.",
        "Giá trị từng mục: A = 6.000; B = 2.500,5; C = 1.000; D = 499,5.",
        "Cao nhất: A với doanh_thu = 6.000.",
        "Thấp nhất: D với doanh_thu = 499,5.",
        "Tổng doanh_thu: 10.000.",
        "A chiếm 60,0% tổng.",
        "3 mục cao nhất chiếm 95,0% tổng.",
    ]


def test_facts_never_sum_an_average_or_a_rate():
    data = result([("danh_muc", "VARCHAR"), ("gia_tb", "DOUBLE")], [["A", 10.0], ["B", 30.0]])
    lines = compute_facts(data, plan("list")).lines
    assert not any("Tổng" in line or "chiếm" in line for line in lines)
    rate = result([("danh_muc", "VARCHAR"), ("ty_le_tre", "DOUBLE")], [["A", 10.0], ["B", 30.0]])
    assert not any("chiếm" in line for line in compute_facts(rate, plan("list")).lines)


def test_facts_for_a_trend_state_the_change():
    rows = [["2017-01", 800], ["2017-02", 1200], ["2017-03", 1000]]
    data = result([("thang", "VARCHAR"), ("so_don", "BIGINT")], rows)
    lines = compute_facts(data, plan("trend")).lines
    assert "so_don từ 800 (2017-01) đến 1.000 (2017-03), tăng 200 (25,0%)." in lines
    assert "Cao nhất ở 2017-02 với 1.200; thấp nhất ở 2017-01 với 800." in lines
    assert not any("chiếm" in line for line in lines)  # a month's share of the total is not a trend fact


def test_single_row_facts_list_each_number():
    data = result([("tong", "DOUBLE"), ("so_don", "BIGINT"), ("ten", "VARCHAR")], [[1234.5, 7, "x"]])
    lines = compute_facts(data, plan("single_value")).lines
    assert lines == ["ten: x.", "tong: 1.234,5.", "so_don: 7."]  # T61: the label leads


def test_numbers_are_read_in_vietnamese_and_plain_styles():
    assert parse_numbers("1.234,5 và 12,5% và 1.000 và 3.75 và 2017-03") == [1234.5, 12.5, 1000.0, 3.75, 2017.0, 3.0]


def test_only_numbers_from_the_facts_or_the_question_are_supported():
    data = result(CATEGORY, [["A", 6000.0], ["B", 4000.0]])
    facts = compute_facts(data, plan("ranking"))
    assert numbers_supported("A dẫn đầu với 6.000, chiếm 60,0% tổng 10.000.", facts, "")
    assert numbers_supported("Năm 2018, A dẫn đầu.", facts, "Doanh thu năm 2018")
    assert not numbers_supported("A dẫn đầu với 6.500.", facts, "")
    assert not numbers_supported("A tăng 15% so với năm trước.", facts, "")


def test_a_real_number_on_the_wrong_item_is_rejected():
    # Seen on Olist with Mistral (T17b): the top category's revenue was repeated for the next categories.
    data = result(CATEGORY, [["bed_bath_table", 490596.92], ["health_beauty", 461236.4], ["sports", 391786.29]])
    facts = compute_facts(data, plan("ranking"))
    assert numbers_supported("bed_bath_table (490.596,92) dẫn đầu, sau là health_beauty (461.236,4).", facts, "")
    assert not numbers_supported("bed_bath_table (490.596,92), health_beauty (490.596,92).", facts, "")
    assert not numbers_supported("health_beauty: 391.786,29.", facts, "")
    assert numbers_supported("bed_bath_table chiếm 36,5% tổng.", facts, "")


def test_write_insight_keeps_checked_text_and_falls_back_to_facts(catalog):
    schema = catalog.schema_context()
    facts = compute_facts(result(CATEGORY, [["A", 6000.0], ["B", 4000.0]]), plan("ranking"))
    good = InsightOutput(insight="A dẫn đầu với 6.000, chiếm 60,0% tổng.",
                         next_questions=[" Q1 ", "", "Q2", "Q3", "Q4"])
    written = write_insight(FakeLLM([good]), "Doanh thu theo danh mục", facts, schema)
    assert (written.text, written.source, written.next_questions) == (good.insight, "llm", ["Q1", "Q2", "Q3"])
    invented = InsightOutput(insight="A dẫn đầu với 7.000.", next_questions=["Q1"])
    fallback = write_insight(FakeLLM([invented]), "Doanh thu theo danh mục", facts, schema)
    assert fallback.source == "facts" and fallback.text == (  # T53a: the fallback is prose from the keyed facts
        "A dẫn đầu với 6.000, chiếm 60,0% trong tổng 10.000. A gấp 1,5 lần B (4.000).")
    assert fallback.next_questions == ["Q1"]
    failed = write_insight(FakeLLM([]), "q", facts, schema)
    assert failed.source == "facts" and failed.warning and failed.next_questions == []
    prompt = FakeLLM([good])
    write_insight(prompt, "Doanh thu theo danh mục", facts, schema)
    assert "1. Kết quả có 2 dòng." in prompt.calls[0][0]["content"] and "- products" in prompt.calls[0][0]["content"]


def test_pipeline_streams_facts_and_insight_and_sets_the_chart(catalog):
    insight = InsightOutput(insight="Banana dẫn đầu với 3 lần, chiếm 60,0% tổng.", next_questions=["Q1"])
    llm = FakeLLM([SQLCandidate(sql=RANKING_SQL), insight])
    settings = Settings(planner=False, knowledge=False, insight=True)
    events = list(Pipeline(catalog, llm, settings).stream("Sản phẩm nào được đặt nhiều nhất?"))
    assert [event.type for event in events] == ["schema", "sql", "result", "stats", "insight", "done"]
    answer = events[-1].payload["answer"]
    assert answer["insight"] == insight.insight and answer["insight_source"] == "llm"
    assert answer["next_questions"] == ["Q1"] and answer["facts"][0] == "Kết quả có 3 dòng."
    assert answer["chart_spec"]["chartKind"] == "barV" and answer["usage"]["calls"] == 2


def test_insight_failure_never_fails_the_answer(catalog):
    class FailingInsight(FakeLLM):
        def complete(self, messages, schema):
            if schema is InsightOutput:
                raise LLMError("hết thời gian")
            return super().complete(messages, schema)

    settings = Settings(planner=False, knowledge=False, insight=True)
    answer = Pipeline(catalog, FailingInsight([SQLCandidate(sql=RANKING_SQL)]), settings).run("q")
    assert answer.error is None and answer.result is not None and answer.insight_source == "facts"
    assert answer.insight.startswith("Banana dẫn đầu với 3, chiếm")
    assert any("nhận xét" in item for item in answer.warnings)


def test_insight_off_adds_no_call_but_keeps_the_chart(catalog):
    llm = FakeLLM([SQLCandidate(sql=RANKING_SQL)])
    answer = Pipeline(catalog, llm, Settings(planner=False, knowledge=False, insight=False)).run("q")
    assert len(llm.calls) == 1 and answer.insight == "" and answer.facts == []
    assert answer.chart_spec is not None


def test_api_streams_insight_and_saves_the_chart_encoding(catalog, monkeypatch, tmp_path):
    from tests.test_api_app import create_session, events, make_client

    def factory(_):
        return FakeLLM([SQLCandidate(sql=RANKING_SQL), InsightOutput(insight="", next_questions=["Q1", "Q2"])])

    settings = Settings(row_limit=100, max_repairs=1, planner=False, knowledge=False, insight=True)
    with make_client(catalog, monkeypatch, tmp_path, factory, settings=settings) as client:
        sid = create_session(client)
        stream = events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Sản phẩm đặt nhiều nhất"}))
        names = [name for name, _ in stream]
        assert names == ["schema", "sql", "result", "stats", "insight", "answer", "end"]
        assert stream[4][1] == {"text": stream[-2][1]["insight"], "source": "facts", "next_questions": ["Q1", "Q2"],
                            "parts": stream[-2][1]["insight_parts"], "dropped": 0}
        record = stream[-2][1]
        assert record["chart_spec"]["chartKind"] == "barV" and record["encoding"] is None
        rid = record["id"]
        encoding = {"chartKind": "barV", "channels": {"x": {"field": "product_name", "aggregate": "none"}}}
        saved = client.put(f"/api/sessions/{sid}/results/{rid}/encoding", json={"encoding": encoding})
        assert saved.status_code == 200 and saved.json() == {"id": rid, "encoding": encoding}
        assert client.get(f"/api/sessions/{sid}/results/{rid}").json()["encoding"] == encoding
        assert client.get(f"/api/sessions/{sid}/results").json()[0]["encoding"] == encoding
        missing = client.put(f"/api/sessions/{sid}/results/kq_99/encoding", json={"encoding": encoding})
        assert missing.status_code == 404
        huge = {"chartKind": "barV", "note": "x" * 5000}
        assert client.put(f"/api/sessions/{sid}/results/{rid}/encoding", json={"encoding": huge}).status_code == 422


def test_benchmark_always_turns_the_insight_off(monkeypatch, retail_db):
    import viqa.bench.__main__ as cli

    seen = {}

    def capture(cases, catalog, factory, settings, out_dir, **kwargs):
        seen["insight"] = settings.insight
        raise RuntimeError("stop")

    monkeypatch.setenv("VIQA_INSIGHT", "1")
    monkeypatch.setattr(cli, "run_benchmark", capture)
    assert cli.main(["run", "--llm", "oracle", "--db", retail_db, "--limit", "1", "--knowledge", "off"]) == 1
    assert seen == {"insight": False}


def test_record_json_is_small_enough_for_the_page_encoding_limit():
    assert len(json.dumps({"chartKind": "barH", "channels": {}})) < 4096
