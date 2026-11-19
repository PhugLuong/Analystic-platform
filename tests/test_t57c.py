"""T57c: an item name the result does not have, a finding that repeats the conclusion, a listing with its % unit."""
from __future__ import annotations

from viqa.chart_vocab import chart_vocab
from viqa.contracts import AnalysisPlan, ColumnInfo, ExecutionResult, InsightOutputV2, SchemaContext, TableInfo
from viqa.insight import compute_facts, drop_repeated_findings, leak_context, sentence_problem, write_insight_v2
from viqa.insight_fallback import _listing
from viqa.insight_v3 import write_insight_v3
from viqa.llm import FakeLLM


def result(columns: list[tuple[str, str]], rows: list[list[object]]) -> ExecutionResult:
    return ExecutionResult(columns=[name for name, _ in columns], column_types=[dtype for _, dtype in columns],
                           rows=rows, row_count=len(rows))


def out(ket_luan: str, phat_hien: list[str] | None = None) -> InsightOutputV2:
    return InsightOutputV2(ket_luan=ket_luan, phat_hien=phat_hien or [], luu_y="", gia_thuyet="",
                           next_questions=["Q1", "Q2", "Q3"])


SCHEMA = SchemaContext(tables=[TableInfo(name="plans", columns=[
    ColumnInfo(name="plan_type", dtype="VARCHAR", samples=["monthly_subscription", "annual_subscription"]),
    ColumnInfo(name="region", dtype="VARCHAR", samples=["Hanoi", "Saigon"]),
    ColumnInfo(name="requests", dtype="BIGINT")])])
SQL = "SELECT plan_type, COUNT(*) AS requests FROM plans GROUP BY plan_type"


def plan_facts(question: str = "Số yêu cầu theo gói?", rows: list[list[object]] | None = None, sql: str = SQL):
    data = result([("plan_type", "VARCHAR"), ("requests", "BIGINT")], rows or [["monthly_subscription", 79]])
    return compute_facts(data, AnalysisPlan(answer_shape="ranking", metrics=["số yêu cầu"]), question, sql)


def kpi_vocab(facts, data=None):
    return chart_vocab({"chartKind": "kpi", "channels": {}}, data, facts, {})


def problem(text: str, question: str = "Số yêu cầu theo gói?", facts=None, schema=SCHEMA) -> str:
    facts = facts or plan_facts(question)
    return sentence_problem(text, facts, question, leak_context(facts, schema, question))


# ------------------------------------------------------------------------ A. item name not in the result

def test_invented_code_name_is_dropped():
    assert "không có trong kết quả" in problem("Gói annual_subscription có 79 yêu cầu.")


def test_name_of_the_result_is_kept():
    assert problem("Gói monthly_subscription có 79 yêu cầu.") == ""


def test_name_in_the_question_is_kept():
    question = "Gói annual_subscription có bao nhiêu yêu cầu?"
    assert problem("Gói annual_subscription có 79 yêu cầu.", question) == ""


def test_catalog_sample_that_is_no_code_is_dropped():
    schema = SchemaContext(tables=[TableInfo(name="plans", columns=[
        ColumnInfo(name="city", dtype="VARCHAR", samples=["Hanoi", "Saigon"]),
        ColumnInfo(name="plan_type", dtype="VARCHAR", samples=["monthly_subscription"])])])
    assert "không có trong kết quả" in problem("Saigon có 79 yêu cầu.", schema=schema)
    assert problem("Có 79 yêu cầu trong gói này.", schema=schema) == ""  # no known name written


def test_foreign_name_without_a_result_number_is_kept():
    assert problem("Gói annual_subscription là gói dài hạn.") == ""


def test_only_the_tables_of_the_sql_count():
    schema = SchemaContext(tables=[
        TableInfo(name="plans", columns=[
            ColumnInfo(name="plan_type", dtype="VARCHAR", samples=["monthly_subscription"])]),
        TableInfo(name="cities", columns=[ColumnInfo(name="city", dtype="VARCHAR", samples=["Saigon"])])])
    facts = plan_facts(rows=[["monthly_subscription", 79], ["quarterly_plan", 40]])
    assert problem("Saigon có 79 yêu cầu.", facts=facts, schema=schema) == ""
    assert "không có trong kết quả" in problem("Gói annual_subscription có 79 yêu cầu.", facts=facts, schema=schema)


def test_conclusion_with_foreign_name_is_asked_again_in_v2_and_v3():
    facts = plan_facts()
    bad = out("Gói annual_subscription có 79 yêu cầu.")
    good = out("Gói monthly_subscription có 79 yêu cầu.")
    for writer in (write_insight_v2, write_insight_v3):
        llm = FakeLLM([bad, good])
        insight = writer(llm, "Số yêu cầu theo gói?", facts, SCHEMA)
        assert insight.source == "llm_retry" and "monthly_subscription" in insight.text
        assert "annual_subscription" not in insight.text
        assert "không có trong kết quả" in llm.calls[1][-1]["content"]


def test_finding_with_foreign_name_is_dropped_in_v3():
    facts = plan_facts()
    reply = out("Gói monthly_subscription có 79 yêu cầu.", ["Gói annual_subscription có 79 yêu cầu."])
    insight = write_insight_v3(FakeLLM([reply]), "Số yêu cầu theo gói?", facts, SCHEMA, "", None, [],
                               kpi_vocab(facts))
    assert insight.source == "llm" and insight.parts["phat_hien"] == [] and insight.dropped == 1


# ------------------------------------------------------------------------ B. finding repeats the conclusion

CONCLUSION = "Tổng điện năng tiêu thụ của tất cả các phiên sạc là 13.101,42 kWh."


def test_repeat_of_the_conclusion_is_dropped():
    parts = {"ket_luan": CONCLUSION, "phat_hien": ["Tổng điện năng tiêu thụ là 13.101,42 kWh."], "luu_y": "",
             "gia_thuyet": ""}
    kept, notes = drop_repeated_findings(parts)
    assert kept["phat_hien"] == [] and notes and "trùng kết luận" in notes[0]


def test_same_number_other_idea_is_kept():
    other = "Mỗi phiên sạc dùng trung bình ít điện hơn mức 13.101,42 kWh của cả kỳ."
    kept, notes = drop_repeated_findings({"ket_luan": CONCLUSION, "phat_hien": [other], "luu_y": "", "gia_thuyet": ""})
    assert kept["phat_hien"] == [other] and notes == []


def test_repeat_of_an_earlier_finding_is_dropped():
    first = "Tháng 5 đạt doanh thu cao nhất là 1.200 đồng."
    parts = {"ket_luan": "Doanh thu ổn định.", "phat_hien": [first, "Doanh thu cao nhất đạt 1.200 đồng ở tháng 5."],
             "luu_y": "", "gia_thuyet": ""}
    kept, _ = drop_repeated_findings(parts)
    assert kept["phat_hien"] == [first]


def test_kpi_repeat_goes_through_v3_and_is_noted():
    data = result([("energy", "DOUBLE")], [[13101.42]])
    facts = compute_facts(data, AnalysisPlan(answer_shape="single_value", metrics=["tổng điện năng tiêu thụ"]), "q")
    reply = out(CONCLUSION, ["Tổng điện năng tiêu thụ là 13.101,42 kWh."])
    insight = write_insight_v3(FakeLLM([reply]), "q", facts, SCHEMA, "", None, [], kpi_vocab(facts))
    assert insight.source == "llm" and insight.parts["phat_hien"] == []
    assert any("trùng kết luận" in note for note in insight.notes)


# ------------------------------------------------------------------------ C. listing keeps its unit

def listing_facts(metric: str, rows: list[list[object]], metric_vi: str):
    data = result([("gender", "VARCHAR"), (metric, "DOUBLE")], rows)
    facts = compute_facts(data, AnalysisPlan(answer_shape="ranking", metrics=[metric_vi]), "Những giới tính nào?")
    return facts


def test_listing_of_rates_has_percent():
    facts = listing_facts("ty_le_nghi", [["female", 63.2], ["male", 64.29]], "tỷ lệ nghỉ việc")
    assert facts.ask_list and not facts.raw_values  # a rate written as a percent already
    text = _listing(facts)
    assert "female (63,2%)" in text and "male (64,29%)" in text


def test_listing_of_rates_on_the_zero_one_scale_has_percent():
    facts = listing_facts("ty_le_nghi", [["female", 0.632], ["male", 0.5]], "tỷ lệ nghỉ việc")
    assert "female (63,2%)" in _listing(facts)


def test_listing_of_counts_has_no_percent():
    facts = listing_facts("so_nhan_vien", [["female", 632.0], ["male", 429.0]], "số nhân viên")
    text = _listing(facts)
    assert "female (632)" in text and "%" not in text
