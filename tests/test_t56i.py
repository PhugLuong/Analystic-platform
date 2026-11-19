"""T56i: no layout talk for kpi, table and no chart; no identifier in the fallback; the aggregate of an alias."""
from __future__ import annotations

import pytest

from viqa.chart_vocab import chart_vocab
from viqa.contracts import AnalysisPlan, ExecutionResult, InsightOutputV2
from viqa.insight import compute_facts, leak_context, leak_reason, write_insight, write_insight_v2
from viqa.insight_fallback import fallback_text, fallback_text_v3
from viqa.insight_v3 import LAYOUT, write_insight_v3
from viqa.knowledge.styles import default_bank
from viqa.llm import FakeLLM
from viqa.metricname import alias_words, is_identifier

BANK = default_bank()
MEANINGS = {"total_cases": "số ca nhiễm", "arithmetic_mean": "nồng độ trung bình", "points": "điểm ghi được"}
ROWS = [["United States", 900.0], ["Brazil", 600.0], ["India", 500.0], ["Chile", 100.0]]


def result(columns: list[tuple[str, str]], rows: list[list[object]]) -> ExecutionResult:
    return ExecutionResult(columns=[name for name, _ in columns], column_types=[dtype for _, dtype in columns],
                           rows=rows, row_count=len(rows))


def out(ket_luan: str, phat_hien: list[str] | None = None, luu_y: str = "", gia_thuyet: str = "") -> InsightOutputV2:
    return InsightOutputV2(ket_luan=ket_luan, phat_hien=phat_hien or [], luu_y=luu_y, gia_thuyet=gia_thuyet,
                           next_questions=["Q1", "Q2", "Q3"])


def grouped(alias: str, sql: str, metrics: list[str] | None = None):
    data = result([("country", "VARCHAR"), (alias, "DOUBLE")], ROWS)
    plan = AnalysisPlan(answer_shape="ranking", metrics=metrics if metrics is not None else [alias])
    return data, compute_facts(data, plan, "Nước nào cao nhất?", sql, MEANINGS)


# ------------------------------------------------------------------------------------ 1. no layout talk

def one_number():
    data = result([("total", "DOUBLE")], [[42.0]])
    return data, compute_facts(data, AnalysisPlan(answer_shape="single_value", metrics=["tổng số đơn"]), "q")


@pytest.mark.parametrize("kind", ["kpi", "table", None])
def test_the_prompt_for_a_plain_kind_asks_for_numbers_not_for_chart_elements(kind) -> None:
    data, facts = one_number()
    spec = None if kind is None else {"chartKind": kind, "channels": {"y": {"field": "total"}}}
    block = chart_vocab(spec, data, facts, {}, BANK.chart_vocabulary).block()
    assert "KHÔNG tả bố cục" in block and "Yếu tố hình" not in block and "Trục và kênh" not in block
    assert "Cụm tả hình" not in block


def test_a_bar_chart_still_asks_for_chart_elements() -> None:
    data = result([("country", "VARCHAR"), ("n", "DOUBLE")], ROWS)
    facts = compute_facts(data, AnalysisPlan(answer_shape="ranking"), "q")
    block = chart_vocab({"chartKind": "barV", "channels": {}}, data, facts, {}, BANK.chart_vocabulary).block()
    assert "Yếu tố hình" in block and "KHÔNG tả bố cục" not in block


@pytest.mark.parametrize("kind", ["kpi", "table"])
def test_layout_sentences_are_dropped_for_kpi_and_table_and_noted(catalog, kind) -> None:
    data, facts = one_number()
    vocab = chart_vocab({"chartKind": kind, "channels": {}}, data, facts, {}, BANK.chart_vocabulary)
    reply = out("Tổng số đơn là 42. Con số hiển thị trong ô chỉ số ở giữa.",
                ["Mốc so sánh nằm cạnh ô chỉ số.", "Giá trị 42 là tổng số đơn."], "Con số nằm ở góc trên bên trái.",
                "Có thể phía dưới ô cho thấy thêm.")
    insight = write_insight_v3(FakeLLM([reply]), "q", facts, catalog.schema_context(), "", None, [], vocab)
    assert insight.parts["ket_luan"] == "Tổng số đơn là 42."
    assert insight.parts["phat_hien"] == ["Giá trị 42 là tổng số đơn."]
    assert insight.parts["luu_y"] == "" and insight.parts["gia_thuyet"] == ""
    assert len(insight.notes) == 4 and all(note.startswith("Bỏ câu tả bố cục") for note in insight.notes)
    assert insight.dropped >= 4


def test_layout_words_are_allowed_where_there_is_a_figure_and_the_filter_has_all_phrases(catalog) -> None:
    data = result([("country", "VARCHAR"), ("n", "DOUBLE")], ROWS)
    facts = compute_facts(data, AnalysisPlan(answer_shape="ranking", metrics=["số ca"]), "q")
    vocab = chart_vocab({"chartKind": "barV", "channels": {}}, data, facts, {}, BANK.chart_vocabulary)
    reply = out("United States dẫn đầu với 900.", ["Cột Brazil nằm cạnh cột India."])
    insight = write_insight_v3(FakeLLM([reply]), "q", facts, catalog.schema_context(), "", None, [], vocab)
    assert insight.parts["phat_hien"] == ["Cột Brazil nằm cạnh cột India."] and not insight.notes
    for phrase in ("ô chỉ số", "nằm cạnh", "mốc so sánh", "hiển thị ở phần", "góc trên", "phía dưới ô"):
        assert LAYOUT.search(f"Câu có {phrase} ở đây.")
    assert not LAYOUT.search("Tổng số đơn là 42.")


def test_the_kpi_fallback_states_the_number_without_layout() -> None:
    data, facts = one_number()
    vocab = chart_vocab({"chartKind": "kpi", "channels": {}}, data, facts, {}, BANK.chart_vocabulary)
    text = fallback_text_v3(facts, facts.shape, vocab, {})["ket_luan"]
    assert "42" in text and not LAYOUT.search(text) and "hình" not in text


# ------------------------------------------------------------------------------------ 2. no identifier

def test_an_alias_is_traced_to_its_source_column_with_the_aggregate_wording() -> None:
    assert alias_words("SELECT c, SUM(total_cases) AS total_cases FROM t GROUP BY 1", "total_cases", MEANINGS
                       ) == "tổng số ca nhiễm"
    assert alias_words("SELECT s, AVG(arithmetic_mean) AS avg_value FROM t GROUP BY 1", "avg_value", MEANINGS
                       ) == "trung bình nồng độ trung bình"
    assert alias_words("SELECT s, COUNT(points) AS n FROM t GROUP BY 1", "n", MEANINGS) == "số điểm ghi được"
    assert alias_words("SELECT s, COUNT(*) AS n FROM t GROUP BY 1", "n", MEANINGS) == "số dòng"
    assert alias_words("SELECT s, points FROM t", "points", MEANINGS) == "điểm ghi được"
    assert alias_words("SELECT s, ROUND(SUM(total_cases), 1) AS x FROM t GROUP BY 1", "x", MEANINGS
                       ) == "tổng số ca nhiễm"


def test_nothing_maps_gives_nothing() -> None:
    assert alias_words("SELECT s, SUM(unknown_col) AS x FROM t GROUP BY 1", "x", MEANINGS) == ""
    assert alias_words("SELECT s, SUM(total_cases) AS x FROM t GROUP BY 1", "y", MEANINGS) == ""
    assert alias_words("not sql at all (", "x", MEANINGS) == "" and alias_words("", "x", MEANINGS) == ""
    assert is_identifier("total_cases") and is_identifier("fp", ["fp"]) and not is_identifier("fp")
    assert not is_identifier("doanh thu", ["doanh"]) and not is_identifier("số ca")


@pytest.mark.parametrize(("alias", "sql", "expected"), [
    ("total_cases", "SELECT country, SUM(total_cases) AS total_cases FROM t GROUP BY 1", "tổng số ca nhiễm"),
    ("fp", "SELECT country, SUM(points) AS fp FROM t GROUP BY 1", "tổng điểm ghi được"),
    ("arithmetic_mean", "SELECT country, AVG(arithmetic_mean) AS arithmetic_mean FROM t GROUP BY 1",
     "trung bình nồng độ trung bình"),
])
def test_the_v3_fallback_wording_of_a_computed_alias(alias, sql, expected) -> None:
    data, facts = grouped(alias, sql)
    parts = fallback_text_v3(facts, facts.shape, chart_vocab(None, data, facts, MEANINGS), MEANINGS)
    text = " ".join([parts["ket_luan"], *parts["phat_hien"]])
    assert expected in text and alias not in text
    assert not leak_reason(text, leak_context(facts, None))


def test_without_a_mapping_the_plan_metric_then_plain_words_are_used() -> None:
    data, facts = grouped("x_total", "SELECT country, SUM(mystery) AS x_total FROM t GROUP BY 1", ["doanh thu"])
    assert "doanh thu" in fallback_text_v3(facts, facts.shape, chart_vocab(None, data, facts, {}), {})["ket_luan"]
    data, facts = grouped("x_total", "SELECT country, SUM(mystery) AS x_total FROM t GROUP BY 1", ["x_total"])
    text = fallback_text_v3(facts, facts.shape, chart_vocab(None, data, facts, {}), {})["ket_luan"]
    assert "x_total" not in text and "x total" not in text
    data, facts = grouped("total", "SELECT country, SUM(mystery) AS total FROM t GROUP BY 1", [])
    assert "total" not in fallback_text_v3(facts, facts.shape, chart_vocab(None, data, facts, {}), {})["ket_luan"]


def test_v0_and_v2_fallbacks_do_not_show_the_identifier_either(catalog) -> None:
    data, facts = grouped("total_cases", "SELECT country, SUM(total_cases) AS total_cases FROM t GROUP BY 1")
    assert "total_cases" not in fallback_text(facts, facts.shape, MEANINGS)["ket_luan"]
    schema = catalog.schema_context()
    for writer in (write_insight, write_insight_v2):
        insight = writer(FakeLLM([]), "Nước nào cao nhất?", facts, schema)
        assert insight.source == "facts" and "total_cases" not in insight.text


def test_a_display_name_that_is_words_is_kept() -> None:
    data, facts = grouped("revenue", "SELECT country, SUM(revenue) AS revenue FROM t GROUP BY 1", ["doanh thu"])
    assert "doanh thu" in fallback_text_v3(facts, facts.shape, chart_vocab(None, data, facts, {}), {})["ket_luan"]


# ------------------------------------------------------------------------------------ 4. a long year series

def years_table(rows_count: int = 38, year_name: str = "year"):
    rows = [[1985 + i, 20.0 + (i if i < 25 else 50 - i) * 1.5] for i in range(rows_count)]
    return result([(year_name, "INTEGER"), ("avg_value", "DOUBLE")], rows), rows


def test_a_year_column_beyond_31_rows_is_the_time_axis_and_gives_trend_facts() -> None:
    data, rows = years_table()
    plan = AnalysisPlan(answer_shape="trend", metrics=["giá trị trung bình"])
    facts = compute_facts(data, plan, "Giá trị trung bình qua các năm")
    assert facts.lines != ["Kết quả có 38 dòng."] and facts.shape == "trend"
    peak = max(rows, key=lambda row: row[1])
    assert str(facts.named["ky_dinh"].value) == f"năm {peak[0]}" and facts.named["gia_tri_dinh"].value == peak[1]
    assert facts.named["ky_dau"].value == "năm 1985" and facts.named["ky_cuoi"].value == "năm 2022"
    parts = fallback_text_v3(facts, "trend", chart_vocab(None, data, facts, {}), {})
    text = " ".join([parts["ket_luan"], *parts["phat_hien"]])
    assert f"năm {peak[0]}" in text and "1985" in text and "2022" in text


def test_a_year_like_metric_is_not_the_axis_without_a_trend_or_a_time_name() -> None:
    data, _ = years_table(rows_count=36, year_name="score")
    facts = compute_facts(data, AnalysisPlan(answer_shape="comparison", metrics=["điểm"]), "q")
    assert facts.lines == ["Kết quả có 36 dòng."]  # no axis claimed: "score" is no time word, the shape no trend
    named = compute_facts(data, AnalysisPlan(answer_shape="comparison"), "q", meanings={"score": "Năm phát hành"})
    assert named.lines != ["Kết quả có 36 dòng."]
    repeated = result([("year", "INTEGER"), ("v", "DOUBLE")], [[2000, 1.5], [2000, 2.5], [2001, 3.5]])
    assert compute_facts(repeated, AnalysisPlan(answer_shape="trend"), "q").lines == ["Kết quả có 3 dòng."]
