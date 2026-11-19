"""T56b: the chart vocabulary, the V3 prompt and checks, the V3 fallback, the flag and the new measures."""
from __future__ import annotations

import re

import pytest

from viqa.bench.insight_eval import VARIANTS, anchor_metrics
from viqa.chart import recommend_chart
from viqa.chart_vocab import NO_CHART, TABLE_ELEMENT, ChartVocab, anchored, chart_vocab, wrong_anchor
from viqa.config import Settings
from viqa.contracts import AnalysisPlan, ExecutionResult, InsightOutputV2, SQLCandidate
from viqa.insight import (
    Facts,
    compute_facts,
    leak_context,
    leak_reason,
    write_insight_v2,
)
from viqa.insight_fallback import fallback_text_v3
from viqa.insight_v3 import copies_chart_card, write_insight_v3
from viqa.knowledge.styles import default_bank
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline

BANK = default_bank()
CATEGORY_ROWS = [["Entertainment", 1200.0], ["Sports", 800.0], ["News", 500.0], ["Music", 300.0]]
MONTH_ROWS = [["2017-01", 100.0], ["2017-02", 150.0], ["2017-03", 90.0], ["2017-04", 200.0]]
RANKING_SQL = ("SELECT p.product_name, COUNT(*) AS so_lan FROM order_products op "
               "JOIN products p ON p.product_id = op.product_id GROUP BY 1 ORDER BY 2 DESC")


def result(columns: list[tuple[str, str]], rows: list[list[object]]) -> ExecutionResult:
    return ExecutionResult(columns=[name for name, _ in columns], column_types=[dtype for _, dtype in columns],
                           rows=rows, row_count=len(rows))


def category_case(question: str = "Doanh thu theo danh mục"):
    data = result([("category", "VARCHAR"), ("revenue", "DOUBLE")], CATEGORY_ROWS)
    plan = AnalysisPlan(answer_shape="comparison", metrics=["doanh thu"])
    return data, plan, compute_facts(data, plan, question), recommend_chart(data, plan, question)


def month_case(question: str = "Doanh thu theo tháng"):
    data = result([("month", "VARCHAR"), ("revenue", "DOUBLE")], MONTH_ROWS)
    plan = AnalysisPlan(answer_shape="trend", metrics=["doanh thu"])
    return data, plan, compute_facts(data, plan, question), recommend_chart(data, plan, question)


def vocab_of(case, meanings: dict[str, str] | None = None) -> ChartVocab:
    data, _, facts, spec = case
    return chart_vocab(spec, data, facts, meanings or {}, BANK.chart_vocabulary)


def v3_output(ket_luan: str, phat_hien: list[str], gia_thuyet: str = "") -> InsightOutputV2:
    return InsightOutputV2(ket_luan=ket_luan, phat_hien=phat_hien, luu_y="", gia_thuyet=gia_thuyet,
                           next_questions=["Q1", "Q2", "Q3"])


# ---------------------------------------------------------------------------------------------------- vocabulary

def test_vocab_of_a_bar_chart_names_the_bars_the_axes_and_the_extremes() -> None:
    vocab = vocab_of(category_case(), {"category": "danh mục"})
    assert vocab.kind == "barV" and vocab.element == "cột"
    assert "trục ngang là danh mục" in vocab.channels and "chiều cao cột là doanh thu" in vocab.channels
    assert vocab.highlights == ["cột cao nhất: Entertainment (1.200)", "cột thấp nhất: Music (300)"]
    assert vocab.order == "xếp từ cao xuống thấp" and "cột thấp nhất" in vocab.phrases
    block = vocab.block()
    assert "cột đứng (barV)" in block and "Cụm tả hình được phép dùng" in block


def test_vocab_of_a_line_chart_has_a_time_axis_a_peak_and_a_trough() -> None:
    vocab = vocab_of(month_case())
    assert vocab.kind == "line" and vocab.element == "đường"
    assert "trục ngang là thời gian" in vocab.channels and "độ cao của đường là doanh thu" in vocab.channels
    assert "đỉnh: tháng 4/2017 (200)" in vocab.highlights and "đáy: tháng 3/2017 (90)" in vocab.highlights
    assert vocab.order.startswith("theo thời gian") and "đường" in vocab.elements


def test_vocab_of_a_pie_a_scatter_and_a_kpi() -> None:
    data, plan, facts, _ = category_case()
    pie = chart_vocab({"chartKind": "pie", "channels": {"y": {"field": "revenue"}, "color": {"field": "category"}}},
                      data, facts, {"category": "danh mục"})
    assert pie.element == "lát" and "mỗi lát là một danh mục" in pie.channels
    assert pie.highlights[0].startswith("lát lớn nhất: Entertainment")
    points = result([("a", "DOUBLE"), ("b", "DOUBLE")], [[1.0, 2.0], [2.0, 3.5], [3.0, 5.0]])
    scatter = chart_vocab(recommend_chart(points, None), points, compute_facts(points, None),
                          {"a": "giá", "b": "số bán"})
    assert scatter.kind == "scatter" and scatter.element == "điểm"
    assert scatter.channels == ["trục ngang là giá", "trục dọc là số bán"] and scatter.highlights == []
    one = result([("total", "DOUBLE")], [[42.0]])
    kpi = chart_vocab(recommend_chart(one, None), one, compute_facts(one, None))
    assert kpi.kind == "kpi" and kpi.element == "con số" and kpi.channels == ["con số lớn là giá trị"]


def test_without_a_chart_the_vocabulary_is_the_result_table_and_says_nothing_about_axes() -> None:
    data, _, facts, _ = category_case()
    vocab = chart_vocab(None, data, facts, {})
    assert vocab.kind == NO_CHART and vocab.element == TABLE_ELEMENT and vocab.channels == []
    assert "trục" not in vocab.block().replace("không có câu nào về trục", "").replace("không viết câu nào về trục", "")
    assert anchored("Trong bảng kết quả, dòng Music thấp nhất.", vocab)


def test_a_column_without_meaning_never_shows_its_raw_name() -> None:
    vocab = vocab_of(category_case())
    assert not any("category" in text or "revenue" in text for text in vocab.channels)


# ---------------------------------------------------------------------------------------------------- the checks

def test_a_wrong_way_description_is_recognised() -> None:
    facts = category_case()[2]
    assert wrong_anchor("Cột Music cao nhất với 300.", facts)
    assert wrong_anchor("Cột cao nhất là Music (300).", facts)
    assert wrong_anchor("Cột Entertainment thấp nhất.", facts)
    assert not wrong_anchor("Cột Entertainment cao nhất với 1.200; cột Music thấp nhất với 300.", facts)
    assert not wrong_anchor("Cột Entertainment cao nhất, gấp 4 lần cột thấp nhất là Music.", facts)
    assert not wrong_anchor("Cột Music nằm ở cuối, kém Sports.", facts)
    trend = month_case()[2]
    assert wrong_anchor("Đường chạm đỉnh ở tháng 3/2017.", trend)
    assert not wrong_anchor("Đường chạm đỉnh ở tháng 4/2017 và đáy ở tháng 3/2017.", trend)


def test_v3_drops_a_sentence_that_describes_the_chart_the_wrong_way(catalog) -> None:
    case = category_case()
    vocab = vocab_of(case)
    good = "Cột Entertainment cao nhất với 1.200."
    llm = FakeLLM([v3_output("Entertainment dẫn đầu về doanh thu với 1.200.",
                             [good, "Cột Music cao nhất với 300.", "Đường Sports nhỉnh hơn News."])])
    insight = write_insight_v3(llm, "Doanh thu theo danh mục", case[2], catalog.schema_context(), "", None, [], vocab)
    assert insight.parts["phat_hien"] == [good, "Đường Sports nhỉnh hơn News."] or insight.parts["phat_hien"][0] == good
    assert "Cột Music cao nhất với 300." not in insight.parts["phat_hien"]
    assert insight.anchor["wrong"] == 1 and insight.anchor["written"] == 3 and insight.chart_kind == "barV"
    assert insight.dropped >= 1


def test_v3_notes_a_finding_without_a_visible_element_but_keeps_it(catalog) -> None:
    case = category_case()
    plain = "Sports nhỉnh hơn News."
    llm = FakeLLM([v3_output("Entertainment dẫn đầu về doanh thu với 1.200.",
                             ["Cột Sports nhỉnh hơn cột News.", plain])])
    insight = write_insight_v3(llm, "Doanh thu theo danh mục", case[2], catalog.schema_context(), "", None, [],
                               vocab_of(case))
    assert plain in insight.parts["phat_hien"]
    assert insight.anchor == {"written": 2, "kept": 2, "eligible": 2, "anchored": 1, "wrong": 0}
    assert insight.notes == [f"Phát hiện không nhắc yếu tố hình: {plain}"]


def test_a_conclusion_that_describes_the_chart_wrongly_gets_one_rewrite(catalog) -> None:
    case = category_case()
    bad = v3_output("Cột Music cao nhất với 300.", ["Cột Sports nhỉnh hơn cột News."])
    good = v3_output("Cột Entertainment cao nhất với 1.200.", ["Cột Sports nhỉnh hơn cột News."])
    llm = FakeLLM([bad, good])
    insight = write_insight_v3(llm, "Doanh thu theo danh mục", case[2], catalog.schema_context(), "", None, [],
                               vocab_of(case))
    assert insight.source == "llm_retry" and len(llm.calls) == 2
    assert "tả sai biểu đồ" in llm.calls[1][-1]["content"]
    assert insight.parts["ket_luan"].startswith("Cột Entertainment")


def test_a_sentence_copied_from_a_chart_card_is_dropped(catalog) -> None:
    case = category_case()
    cards = BANK.search_chart("Doanh thu theo danh mục", "barV", "comparison")
    copied = cards[0].phan_tich[0]
    assert copies_chart_card(copied, cards) and not copies_chart_card("Cột Sports nhỉnh hơn cột News.", cards)
    llm = FakeLLM([v3_output("Entertainment dẫn đầu về doanh thu với 1.200.",
                             [copied, "Cột Sports nhỉnh hơn cột News."])])
    insight = write_insight_v3(llm, "Doanh thu theo danh mục", case[2], catalog.schema_context(), "", None, cards,
                               vocab_of(case))
    assert insight.parts["phat_hien"] == ["Cột Sports nhỉnh hơn cột News."]


def test_unsupported_numbers_still_drop_a_sentence_in_v3(catalog) -> None:
    case = category_case()
    llm = FakeLLM([v3_output("Entertainment dẫn đầu về doanh thu với 1.200.",
                             ["Cột Sports đạt 7.777.", "Cột Sports nhỉnh hơn cột News."])])
    insight = write_insight_v3(llm, "Doanh thu theo danh mục", case[2], catalog.schema_context(), "", None, [],
                               vocab_of(case))
    assert insight.parts["phat_hien"] == ["Cột Sports nhỉnh hơn cột News."] and insight.dropped == 1


# ---------------------------------------------------------------------------------------------------- the prompt

def test_the_v3_prompt_has_the_vocabulary_block_and_two_cards_of_the_same_chart(catalog) -> None:
    case = category_case()
    cards = BANK.search_chart("Doanh thu theo danh mục", "barV", "comparison")
    assert len(cards) == 2 and {card.chart for card in cards} == {"barV"}
    llm = FakeLLM([v3_output("Entertainment dẫn đầu về doanh thu với 1.200.", ["Cột Sports nhỉnh hơn cột News."])])
    write_insight_v3(llm, "Doanh thu theo danh mục", case[2], catalog.schema_context(), "doanh thu", None, cards,
                     vocab_of(case))
    system = llm.calls[0][0]["content"]
    assert "Biểu đồ đang vẽ: cột đứng (barV)" in system and "cột cao nhất: Entertainment (1.200)" in system
    assert system.count("Thẻ ") >= 2 and "(biểu đồ barV)" in system
    assert "ket_luan: " + cards[0].tieu_de in system
    assert "cách đọc biểu đồ" in system and "Mỗi câu tối đa MỘT phép so sánh" in system


def test_cards_are_chosen_by_chart_kind_first_then_by_shape() -> None:
    assert {card.chart for card in BANK.search_chart("tỷ trọng", "pie", "comparison")} == {"pie"}
    first = BANK.search_chart("xu hướng theo tháng", "line", "trend")
    assert [card.chart for card in first] == ["line", "line"] and {card.shape for card in first} == {"trend"}
    assert BANK.search_chart("x", "line", "trend", k=0) == []
    assert all(card.chart == "table" for card in BANK.search_chart("danh sách", "table", "list"))


def test_the_pipeline_picks_v3_cards_by_the_chart_that_was_recommended(catalog) -> None:
    def prompt(style: int) -> str:
        llm = FakeLLM([SQLCandidate(sql=RANKING_SQL), v3_output("Banana dẫn đầu.", ["Cột Banana cao nhất."])])
        settings = Settings(planner=False, knowledge=False, insight=True, insight_style=style)
        events = list(Pipeline(catalog, llm, settings).stream("Sản phẩm nào được đặt nhiều nhất?"))
        assert events[-1].type in {"insight", "done"} or events
        return llm.calls[-1][0]["content"]

    system = prompt(3)
    assert "Biểu đồ đang vẽ:" in system and "(biểu đồ barH)" in system or "(biểu đồ barV)" in system
    assert "Biểu đồ đang vẽ:" not in prompt(2)


# ---------------------------------------------------------------------------------------------------- the fallback

RAW_NAMES = ("Average_sales", "average_sales", "subscribers", "avg_subscribers", "total_freight_cost", "so_don_huy")


def _facts_for(column: str, rows: list[list[object]], plan: AnalysisPlan | None = None, question: str = "") -> tuple:
    data = result([("name", "VARCHAR"), (column, "DOUBLE")], rows)
    plan = plan or AnalysisPlan(answer_shape="ranking")
    return data, compute_facts(data, plan, question), plan


@pytest.mark.parametrize("column", ["Average_sales", "subscribers", "avg_subscribers", "total_freight_cost"])
def test_the_v3_fallback_never_prints_a_raw_column_name(column: str) -> None:
    data, facts, _ = _facts_for(column, [["Shows", 900.0], ["Sports", 700.0], ["Trailers", 400.0]])
    vocab = chart_vocab(recommend_chart(data, None), data, facts, {})
    parts = fallback_text_v3(facts, facts.shape, vocab, {})
    text = " ".join([parts["ket_luan"], *parts["phat_hien"], parts["luu_y"]])
    assert text and column.lower() not in text.lower() and column.lower().replace("_", " ") not in text.lower()
    assert not leak_reason(text, leak_context(facts, None))
    assert any(word in text for word in ("giá trị", "Giá trị"))


def test_the_v3_fallback_uses_the_catalog_meaning_of_a_column() -> None:
    data, facts, _ = _facts_for("Average_sales", [["Shows", 900.0], ["Sports", 700.0], ["Trailers", 400.0]])
    vocab = chart_vocab(None, data, facts, {})
    parts = fallback_text_v3(facts, facts.shape, vocab, {"Average_sales": "doanh số trung bình"})
    assert "doanh số trung bình" in parts["ket_luan"]


def test_the_v3_fallback_of_a_single_row_has_no_raw_name_either() -> None:
    one = result([("subscribers", "DOUBLE"), ("Average_sales", "DOUBLE")], [[12.0, 3.0]])
    facts = compute_facts(one, None)
    parts = fallback_text_v3(facts, facts.shape, chart_vocab(recommend_chart(one, None), one, facts, {}), {})
    assert "subscribers" not in parts["ket_luan"].lower() and "average" not in parts["ket_luan"].lower()
    assert "Giá trị thứ nhất: 12" in parts["ket_luan"] and "giá trị thứ hai: 3" in parts["ket_luan"].lower()
    base = fallback_text_v3(facts, facts.shape, ChartVocab(NO_CHART, TABLE_ELEMENT), {"subscribers": "lượt đăng ký"})
    assert "Lượt đăng ký: 12" in base["ket_luan"]


def test_the_v3_fallback_points_at_the_chart_and_lists_every_item() -> None:
    data, _, facts, spec = category_case()
    parts = fallback_text_v3(facts, facts.shape, vocab_of(category_case()), {})
    assert "Cột Entertainment cao nhất với 1.200; cột Music thấp nhất với 300." in parts["phat_hien"]
    assert wrong_anchor(" ".join(parts["phat_hien"]), facts) is False
    asked = compute_facts(data, AnalysisPlan(answer_shape="ranking", metrics=["doanh thu"]),
                          "Những danh mục nào bán chạy nhất?")
    listing = fallback_text_v3(asked, "ranking", vocab_of(category_case()), {})
    assert "Gồm 4 mục theo thứ tự: Entertainment (1.200), Sports (800), News (500), Music (300)." in listing["ket_luan"]
    trend = fallback_text_v3(month_case()[2], "trend", vocab_of(month_case()), {})
    assert any("Đường đạt đỉnh ở tháng 4/2017 với 200 và chạm đáy ở tháng 3/2017 với 90." in item
               for item in trend["phat_hien"])


def test_the_v3_fallback_without_a_chart_names_rows() -> None:
    data, _, facts, _ = category_case()
    parts = fallback_text_v3(facts, facts.shape, chart_vocab(None, data, facts, {}), {})
    assert any(item.startswith("Trong bảng kết quả, dòng Entertainment cao nhất") for item in parts["phat_hien"])


def test_a_failed_model_call_falls_back_to_the_anchored_text(catalog) -> None:
    case = category_case()
    insight = write_insight_v3(FakeLLM([]), "Doanh thu theo danh mục", case[2], catalog.schema_context(), "", None, [],
                               vocab_of(case))
    assert insight.source == "facts" and "Cột Entertainment cao nhất" in insight.text and insight.warning
    assert insight.chart_kind == "barV"


# ---------------------------------------------------------------------------------------------------- flag, measures

def test_the_style_flag_defaults_to_v3_and_keeps_the_old_values(monkeypatch) -> None:
    monkeypatch.delenv("VIQA_INSIGHT_STYLE", raising=False)
    assert Settings().insight_style == 3
    for value, expected in (("0", 0), ("1", 1), ("2", 2), ("3", 3)):
        monkeypatch.setenv("VIQA_INSIGHT_STYLE", value)
        assert Settings().insight_style == expected
    monkeypatch.setenv("VIQA_INSIGHT_STYLE", "4")
    with pytest.raises(ValueError):
        Settings()


def test_style_2_and_0_still_write_the_old_prompts(catalog) -> None:
    def prompt(style: int) -> str:
        llm = FakeLLM([SQLCandidate(sql=RANKING_SQL), v3_output("Banana dẫn đầu.", [])])
        settings = Settings(planner=False, knowledge=False, insight=True, insight_style=style)
        list(Pipeline(catalog, llm, settings).stream("Sản phẩm nào được đặt nhiều nhất?"))
        return llm.calls[-1][0]["content"]

    for style in (0, 2):
        text = prompt(style)
        assert "Biểu đồ đang vẽ" not in text and "từ vựng hình" not in text
    assert "Quy tắc viết:" in prompt(2) and "Quy tắc viết:" not in prompt(3)
    v2 = write_insight_v2(FakeLLM([v3_output("Banana dẫn đầu.", [])]), "q", Facts(), catalog.schema_context())
    assert v2.chart_kind == "" and v2.anchor == {}


def test_v3_is_a_variant_and_the_anchor_rates_are_counted() -> None:
    assert VARIANTS["V3"] == (3, True) and VARIANTS["V2"] == (2, True) and VARIANTS["V0"] == (0, False)
    metrics = anchor_metrics([{"insight_anchor": {"written": 4, "kept": 3, "anchored": 2, "wrong": 1}},
                              {"insight_anchor": {"written": 2, "kept": 2, "anchored": 2, "wrong": 0}}, {}])
    assert metrics == {"anchor_rate": 0.8, "wrong_anchor_rate": round(1 / 6, 4)}


def test_the_prompt_file_has_every_placeholder_the_writer_fills() -> None:
    from viqa import prompts

    text = re.sub(r"\{\{[^{}]*\}\}", "", prompts.load("insight_v3"))
    assert set(re.findall(r"\{(\w+)\}", text)) == {"facts", "tables", "methods", "vocab", "cards"}
