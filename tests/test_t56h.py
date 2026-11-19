"""T56h: numeric item labels, the graceful list, the fallback reason, the anchor rate without table and kpi."""
from __future__ import annotations

import pytest

from viqa.bench.insight_eval import anchor_metrics
from viqa.chart import recommend_chart
from viqa.chart_vocab import chart_vocab
from viqa.config import Settings
from viqa.contracts import AnalysisPlan, ExecutionResult, InsightOutputV2, SQLCandidate
from viqa.insight import compute_facts, fallback_reason, numbers_supported, write_insight, write_insight_v2
from viqa.insight_fallback import fallback_text_v3
from viqa.insight_v3 import ANCHORLESS, write_insight_v3
from viqa.knowledge.styles import default_bank
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline

BANK = default_bank()
RANKING_SQL = ("SELECT p.product_name, COUNT(*) AS so_lan FROM order_products op "
               "JOIN products p ON p.product_id = op.product_id GROUP BY 1 ORDER BY 2 DESC")


def result(columns: list[tuple[str, str]], rows: list[list[object]]) -> ExecutionResult:
    return ExecutionResult(columns=[name for name, _ in columns], column_types=[dtype for _, dtype in columns],
                           rows=rows, row_count=len(rows))


def hours(dimension: str = "giờ"):
    rows = [[hour, 12.0 - abs(hour - 5) * 0.2] for hour in range(24)]
    data = result([("order_hour", "BIGINT"), ("avg_value", "DOUBLE")], rows)
    plan = AnalysisPlan(answer_shape="trend", metrics=["giá trị trung bình"],
                        dimensions=[dimension] if dimension else [])
    return data, plan, compute_facts(data, plan, "Giá trị trung bình theo giờ")


def out(ket_luan: str, phat_hien: list[str] | None = None) -> InsightOutputV2:
    return InsightOutputV2(ket_luan=ket_luan, phat_hien=phat_hien or [], luu_y="", gia_thuyet="",
                           next_questions=["Q1", "Q2", "Q3"])


# ------------------------------------------------------------------------------------ 1. numeric item labels

def test_numeric_labels_are_written_with_the_dimension_name_and_their_numbers_are_allowed() -> None:
    _, _, facts = hours()
    assert facts.label_prefix == "giờ" and "giờ 5" in facts.values and "5" not in facts.values
    assert numbers_supported("Giờ 17 có giá trị thấp hơn giờ 5.", facts, "Giá trị trung bình theo giờ")
    assert not numbers_supported("Giờ 77 có giá trị cao.", facts, "Giá trị trung bình theo giờ")


def test_the_fallback_and_the_vocabulary_never_show_a_bare_numeric_label() -> None:
    data, _, facts = hours()
    spec = recommend_chart(data, AnalysisPlan(answer_shape="trend"), "theo giờ")
    vocab = chart_vocab(spec, data, facts, {}, BANK.chart_vocabulary)
    parts = fallback_text_v3(facts, facts.shape, vocab, {})
    text = " ".join([parts["ket_luan"], *parts["phat_hien"]])
    assert "giờ 0" in text and "giờ 23" in text and "đỉnh ở giờ 5" in text
    assert "(0)" not in text and "(23)" not in text and "ở 5" not in text
    assert any(item.startswith("đỉnh: giờ 5") for item in vocab.highlights)


def test_years_and_unnamed_codes_keep_their_own_reading() -> None:
    years = result([("year", "BIGINT"), ("revenue", "DOUBLE")], [[2015, 10.0], [2016, 12.0], [2017, 11.0]])
    facts = compute_facts(years, AnalysisPlan(answer_shape="trend", metrics=["doanh thu"]), "doanh thu theo năm")
    assert facts.label_prefix == "" and "2016" in facts.values
    codes = result([("code", "BIGINT"), ("n", "DOUBLE")], [[1, 5.0], [2, 9.0], [3, 7.0]])
    plain = compute_facts(codes, AnalysisPlan(answer_shape="comparison"), "q")
    assert plain.label_prefix == "" and "2" in plain.values  # no name to put before it
    meant = compute_facts(codes, AnalysisPlan(answer_shape="comparison"), "q", meanings={"code": "Loại cơ sở"})
    assert meant.label_prefix == "loại cơ sở" and "loại cơ sở 2" in meant.values


# ------------------------------------------------------------------------------------ 2. graceful list

def ranked():
    data = result([("category", "VARCHAR"), ("revenue", "DOUBLE")],
                  [["Alpha", 90.0], ["Beta", 70.0], ["Gamma", 50.0], ["Delta", 10.0]])
    question = "3 danh mục nào có doanh thu cao nhất?"
    return compute_facts(data, AnalysisPlan(answer_shape="ranking", metrics=["doanh thu"]), question), question


def test_a_list_that_stays_short_after_the_retry_keeps_the_model_text_and_gets_the_full_list(catalog) -> None:
    facts, question = ranked()
    short = out("Alpha dẫn đầu về doanh thu với 90.", ["Cột Beta thấp hơn cột Alpha."])
    llm = FakeLLM([short, short])
    insight = write_insight_v3(llm, question, facts, catalog.schema_context())
    assert insight.source == "llm_list" and len(llm.calls) == 2 and insight.fallback_reason == ""
    assert insight.parts["ket_luan"].startswith("Gồm 4 mục theo thứ tự: Alpha (90), Beta (70), Gamma (50), Delta (10).")
    assert insight.parts["ket_luan"].endswith("Alpha dẫn đầu về doanh thu với 90.")
    assert insight.parts["phat_hien"] == ["Cột Beta thấp hơn cột Alpha."]


def test_a_full_list_after_the_retry_is_not_prefixed_and_other_problems_still_fall_back(catalog) -> None:
    facts, question = ranked()
    full = out("Alpha (90), Beta (70) và Gamma (50) dẫn đầu.")
    insight = write_insight_v3(FakeLLM([out("Alpha dẫn đầu."), full]), question, facts, catalog.schema_context())
    assert insight.source == "llm_retry" and insight.parts["ket_luan"] == full.ket_luan
    wrong = out("Alpha dẫn đầu với 12.345.")
    bad = write_insight_v3(FakeLLM([wrong, wrong]), question, facts, catalog.schema_context())
    assert bad.source == "facts" and bad.fallback_reason == "number_mismatch"


# ------------------------------------------------------------------------------------ 3. fallback reason

def test_the_reason_is_recorded_when_the_text_comes_from_the_facts(catalog) -> None:
    facts, question = ranked()
    schema = catalog.schema_context()
    assert write_insight_v3(FakeLLM([]), question, facts, schema).fallback_reason == "llm_error"
    assert write_insight_v2(FakeLLM([]), question, facts, schema).fallback_reason == "llm_error"
    wrong = out("Alpha dẫn đầu với 12.345.")
    assert write_insight_v2(FakeLLM([wrong, wrong]), question, facts, schema).fallback_reason == "number_mismatch"
    placeholder = out("Alpha dẫn đầu với {giá trị}.")
    assert write_insight_v3(FakeLLM([placeholder, placeholder]), question, facts, schema
                            ).fallback_reason == "placeholder"
    assert write_insight(FakeLLM([]), question, facts, schema).fallback_reason == "llm_error"


def test_a_good_answer_has_no_reason_and_the_codes_map_the_messages(catalog) -> None:
    facts, question = ranked()
    good = out("Alpha (90), Beta (70) và Gamma (50) dẫn đầu.")
    assert write_insight_v3(FakeLLM([good]), question, facts, catalog.schema_context()).fallback_reason == ""
    assert fallback_reason("Kết luận tả sai biểu đồ: chỉ nói") == "wrong_anchor"
    assert fallback_reason("Kết luận có tên cột thô abc.") == "raw_name"
    assert fallback_reason("Kết luận viết một số đếm như phần trăm.") == "pct_on_count"
    assert fallback_reason("Câu hỏi cần 3 mục nhưng kết luận nêu thiếu.") == "list_incomplete"
    assert fallback_reason("Kết luận đang trống.") == "empty" and fallback_reason("lạ") == "other"


def test_the_answer_carries_the_reason_through_the_pipeline(catalog) -> None:
    settings = Settings(planner=False, knowledge=False, insight=True, insight_style=3)
    failing = Pipeline(catalog, FakeLLM([SQLCandidate(sql=RANKING_SQL)]), settings)  # the insight call has no script
    events = list(failing.stream("Sản phẩm nào được đặt nhiều nhất?"))
    insight = next(event for event in events if event.type == "insight").payload
    assert insight["source"] == "facts"
    answer = events[-1].payload if events[-1].type == "done" else None
    if answer is not None and "insight_fallback_reason" in answer:
        assert answer["insight_fallback_reason"] == "llm_error"
    good = Pipeline(catalog, FakeLLM([SQLCandidate(sql=RANKING_SQL), out("Banana dẫn đầu.")]), settings)
    events = list(good.stream("Sản phẩm nào được đặt nhiều nhất?"))
    assert next(event for event in events if event.type == "insight").payload["source"] in {"llm", "llm_retry",
                                                                                             "llm_list", "facts"}


# ------------------------------------------------------------------------------------ 4. anchor rate

def test_kpi_and_table_and_no_chart_are_outside_the_anchor_denominator(catalog) -> None:
    data = result([("category", "VARCHAR"), ("revenue", "DOUBLE")], [["Alpha", 90.0], ["Beta", 70.0], ["Gamma", 50.0]])
    facts = compute_facts(data, AnalysisPlan(answer_shape="comparison", metrics=["doanh thu"]), "q")
    reply = out("Alpha dẫn đầu về doanh thu với 90.", ["Beta thấp hơn Alpha."])
    for kind, expected in (("kpi", 0), ("table", 0), (None, 0), ("barV", 1)):
        spec = None if kind is None else {"chartKind": kind, "channels": {}}
        vocab = chart_vocab(spec, data, facts, {}, BANK.chart_vocabulary)
        insight = write_insight_v3(FakeLLM([reply]), "q", facts, catalog.schema_context(), "", None, [], vocab)
        assert insight.anchor["kept"] == 1 and insight.anchor["eligible"] == expected
        assert insight.anchor["anchored"] == 0 and bool(insight.notes) == bool(expected)


def test_anchor_rate_uses_the_eligible_findings_and_old_records_still_count() -> None:
    new = [{"insight_anchor": {"written": 3, "kept": 3, "eligible": 2, "anchored": 1, "wrong": 0}},
           {"insight_anchor": {"written": 2, "kept": 2, "eligible": 0, "anchored": 0, "wrong": 0}}]
    assert anchor_metrics(new)["anchor_rate"] == 0.5
    old = [{"insight_anchor": {"written": 4, "kept": 4, "anchored": 2, "wrong": 1}}]
    assert anchor_metrics(old) == {"anchor_rate": 0.5, "wrong_anchor_rate": 0.25}
    assert anchor_metrics([{"insight_anchor": {"eligible": 0, "kept": 2}}])["anchor_rate"] is None


@pytest.mark.parametrize("kind", ["kpi", "table"])
def test_the_anchor_free_kinds_are_named_in_one_place(kind: str) -> None:
    assert kind in ANCHORLESS and "barV" not in ANCHORLESS
