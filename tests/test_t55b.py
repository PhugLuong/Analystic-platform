"""T55b: the right scale and basis of the facts, output rules without a model, full lists, 0/1 codes, new metrics."""
from __future__ import annotations

import pytest

from viqa.bench.insight_eval import (
    has_incomplete_list,
    has_pct_on_count,
    has_placeholder,
    has_raw_expr,
    has_share_on_nonadditive,
    has_small_rate_pct,
    quality_entry,
    quality_metrics,
)
from viqa.contracts import AnalysisPlan, ColumnInfo, ExecutionResult, InsightOutputV2, SchemaContext, TableInfo
from viqa.insight import (
    _check_parts,
    _metric_vi,
    asked_count,
    compute_facts,
    display_names,
    leak_context,
    leak_reason,
    numbers_supported,
    write_insight_v2,
)
from viqa.insight_fallback import fallback_text
from viqa.llm import FakeLLM

DEPARTMENTS = [["Product Management", 7764542.0], ["Customer Support", 6757395.0], ["Sales", 5000000.0],
               ["Dev", 1620906.0]]


def result(columns, rows):
    return ExecutionResult(columns=[name for name, _ in columns], column_types=[dtype for _, dtype in columns],
                           rows=rows, row_count=len(rows))


def plan(shape="ranking", metrics=None, dimensions=None):
    return AnalysisPlan(answer_shape=shape, metrics=metrics or [], dimensions=dimensions or [])  # type: ignore[arg-type]


def schema(*columns: tuple[str, str]) -> SchemaContext:
    infos = [ColumnInfo(name=name, dtype="VARCHAR", description_vi=meaning) for name, meaning in columns]
    return SchemaContext(tables=[TableInfo(name="expenses", columns=infos, description_vi="Chi phí.")])


def dept_facts(metric="total_expense", metric_vi="", question="Chi phí theo phòng ban"):
    data = result([("department", "VARCHAR"), (metric, "DOUBLE")], DEPARTMENTS)
    return compute_facts(data, plan(metrics=[metric_vi] if metric_vi else []), question)


def out(ket_luan="Product Management dẫn đầu với 7.764.542.", phat_hien=None, gia_thuyet="", next_questions=None):
    return InsightOutputV2(ket_luan=ket_luan, phat_hien=phat_hien or [], luu_y="", gia_thuyet=gia_thuyet,
                           next_questions=next_questions or ["Q1", "Q2", "Q3"])


# ------------------------------------------------------------------------------------------------ A. not additive

@pytest.mark.parametrize("column", ["avg_expense", "average_amount", "median_cost", "cost_per_head", "per_head",
                                    "binh_quan_chi", "trung_vi_chi"])
def test_average_like_columns_make_no_share_of_a_total(column: str) -> None:
    facts = dept_facts(column)
    assert "ty_trong_1" not in facts.named and "tong" not in facts.named and "muc_do_tap_trung" not in facts.named
    assert not any("chiếm" in line or "Tổng" in line for line in facts.lines)


def test_a_sum_column_still_has_shares() -> None:
    facts = dept_facts("total_expense")
    assert "ty_trong_1" in facts.named and "tong" in facts.named


@pytest.mark.parametrize("metric_vi", ["chi phí bình quân", "chi phí trên mỗi người", "chi phí trung bình mỗi người"])
def test_display_names_of_an_average_are_not_additive(metric_vi: str) -> None:
    assert "ty_trong_1" not in dept_facts("expense", metric_vi).named


def test_per_inside_a_word_is_not_an_average_mark() -> None:
    assert "ty_trong_1" in dept_facts("paper_cost").named  # "paper_" holds "per_" but is no "per" word


# ------------------------------------------------------------------------------------------------ B. rate scale

def rate_facts(column="conversion_rate", values=(0.19, 0.15, 0.3), shape="ranking", metric_vi=""):
    rows = [[name, value] for name, value in zip(["A", "B", "C"], values, strict=False)]
    return compute_facts(result([("kenh", "VARCHAR"), (column, "DOUBLE")], rows),
                         plan(shape, [metric_vi] if metric_vi else []))


def test_a_zero_one_rate_becomes_a_percent_and_the_raw_value_stays_allowed() -> None:
    facts = rate_facts()
    assert facts.values["A"] == 19.0 and facts.rate and "Giá trị gốc ở thang 0–1, đã đổi sang %." in facts.lines
    assert numbers_supported("A đạt 19%.", facts, "") and numbers_supported("A đạt 0,19.", facts, "")
    assert facts.raw_values["A"] == 0.19


def test_the_difference_of_two_scaled_rates_is_in_percentage_points() -> None:
    facts = rate_facts(values=(0.19, 0.06), shape="comparison")
    assert facts.named["chenh_diem_pt"].value == -13.0 and "điểm phần trăm" in facts.named["chenh_diem_pt"].text
    assert "ty_le_thay_doi" not in facts.named


def test_single_zero_one_rate_is_scaled() -> None:
    facts = compute_facts(result([("conversion_rate", "DOUBLE")], [[0.19]]), plan("single_value"))
    assert facts.lines[0] == "conversion_rate: 19%." and facts.rate and 0.19 in facts.raw_numbers


@pytest.mark.parametrize("column,values", [("conversion_pct", (0.5, 0.3, 0.2)),   # named as a percent already
                                           ("conversion_rate", (0.4, 12.5, 3.0)),  # not all inside [0, 1]
                                           ("so_don", (0.4, 0.3, 0.2)),            # not a rate by name
                                           ("conversion_rate", (1.0, 0.0, 1.0))])  # nothing strictly inside (0, 1)
def test_only_zero_one_rates_are_scaled(column: str, values: tuple[float, ...]) -> None:
    facts = rate_facts(column, values)
    assert facts.raw_values == {} and "Giá trị gốc ở thang 0–1, đã đổi sang %." not in facts.lines


def test_a_count_named_rate_in_the_display_name_is_not_a_rate() -> None:
    data = result([("loai", "VARCHAR"), ("n", "BIGINT")], [["a", 8728], ["b", 4802], ["c", 120]])
    facts = compute_facts(data, plan("ranking", ["tỷ lệ phần trăm"]))
    assert not facts.rate and not any("%" in fact.text and key.startswith(("chenh_diem", "gia_tri"))
                                      for key, fact in facts.named.items())
    assert "điểm phần trăm" not in " ".join(fact.text for fact in facts.named.values())


def test_a_rate_column_with_a_rate_name_stays_a_rate() -> None:
    data = result([("loai", "VARCHAR"), ("ty_le_huy", "BIGINT")], [["a", 80], ["b", 60]])
    assert compute_facts(data, plan("ranking", ["tỷ lệ phần trăm"])).rate


# ------------------------------------------------------------------------------------------------ C. basis

def test_each_relative_gap_has_both_bases() -> None:
    facts = dept_facts(question="Chi phí theo phòng ban")
    more, less = facts.named["hon_1_2_pt"], facts.named["kem_2_1_pt"]
    assert more.value == 14.9 and "so với Customer Support" in more.text
    assert less.value == 13.0
    assert "Customer Support thấp hơn Product Management 13,0% (so với Product Management" in less.text


def test_a_sentence_with_the_wrong_basis_is_dropped() -> None:
    facts = dept_facts()
    wrong = "Customer Support thấp hơn Product Management 14,9%."
    right = "Customer Support thấp hơn Product Management 13,0%."
    kept, dropped = _check_parts(out(phat_hien=[wrong, right]), facts, "Chi phí", leak_context(facts, None))
    assert kept["phat_hien"] == [right] and dropped == 1


def test_a_right_sentence_in_the_other_direction_is_kept() -> None:
    facts = dept_facts()
    sentence = "Product Management cao hơn Customer Support 14,9%."
    kept, dropped = _check_parts(out(phat_hien=[sentence]), facts, "Chi phí", leak_context(facts, None))
    assert kept["phat_hien"] == [sentence] and dropped == 0
    flipped, _ = _check_parts(out(phat_hien=["Product Management cao hơn Customer Support 13,0%."]), facts, "Chi phí",
                              leak_context(facts, None))
    assert flipped["phat_hien"] == []


TOP5 = [[f"H{i}", float(100 - i * 10)] for i in range(5)]


def test_a_list_cut_by_the_question_or_by_limit_has_no_total() -> None:
    data = result([("hang", "VARCHAR"), ("so_don", "BIGINT")], TOP5)
    asked = compute_facts(data, plan(metrics=["số đơn"]), "Top 5 hãng có nhiều đơn nhất")
    limited = compute_facts(data, plan(metrics=["số đơn"]), "Hãng có nhiều đơn nhất", sql="SELECT 1 LIMIT 5")
    whole = compute_facts(data, plan(metrics=["số đơn"]), "Số đơn theo hãng")
    for facts in (asked, limited):
        assert facts.truncated and "tong" not in facts.named and "ty_trong_1" not in facts.named
        assert "danh_sach_cat" in facts.named and not any("chiếm" in line for line in facts.lines)
    assert not whole.truncated and "tong" in whole.named and "ty_trong_1" in whole.named


def test_a_share_of_a_total_on_a_cut_list_is_dropped() -> None:
    data = result([("hang", "VARCHAR"), ("so_don", "BIGINT")], TOP5)
    facts = compute_facts(data, plan(metrics=["số đơn"]), "Top 5 hãng có nhiều đơn nhất")
    bad = "H0 chiếm 40,0% tổng số đơn của toàn bộ hãng."
    ok = "H0 chiếm 40,0% trong 5 mục được liệt kê."
    assert numbers_supported(bad, facts, "Top 5")
    kept, _ = _check_parts(out(phat_hien=[bad, ok, "H0 có 100 đơn, cao nhất."]), facts, "Top 5",
                           leak_context(facts, None))
    assert bad not in kept["phat_hien"] and "H0 có 100 đơn, cao nhất." in kept["phat_hien"]


@pytest.mark.parametrize("question,asked", [("Top 5 hãng", 5), ("Mười hãng nào có nhiều đơn nhất?", 10),
                                            ("Năm hệ điều hành nào phổ biến nhất?", 5), ("Năm nào bán nhiều nhất?", 0),
                                            ("Doanh thu theo tháng", 0)])
def test_asked_count(question: str, asked: int) -> None:
    assert asked_count(question) == asked


# ------------------------------------------------------------------------------------------------ D. output rules

CONTEXT_SCHEMA = schema(("department", "Phòng ban"), ("total_freight_cost", "Phí vận chuyển"), ("number", "Số"))


def context_for(facts):
    return leak_context(facts, CONTEXT_SCHEMA, "Chi phí theo phòng ban")


@pytest.mark.parametrize("text", ["{location} có nhiều đơn nhất.", "Tại [địa điểm] doanh thu cao.",
                                  "Mục <name> dẫn đầu.",
                                  "Có COUNT(number) bằng 5.", "count(*) là 3.", "Trung bình AVG(age) là 30.",
                                  "Cao nhất ở total_freight_cost.", "Total freight cost: 5 đơn.",
                                  "department = number cho thấy."])
def test_leaks_are_found(text: str) -> None:
    assert leak_reason(text, context_for(dept_facts()))


@pytest.mark.parametrize("text", ["Product Management dẫn đầu với 7.764.542 [1].", "Phòng ban Sales có chi phí thấp.",
                                  "Kết quả < 5 và > 3 đơn.", "Giá trị đạt 5 = mức sàn."])
def test_clean_text_has_no_leak(text: str) -> None:
    assert leak_reason(text, context_for(dept_facts())) == ""


def test_an_item_that_is_also_a_column_name_is_allowed() -> None:
    data = result([("loai", "VARCHAR"), ("so_don", "BIGINT")], [["number", 5], ["category", 2]])
    facts = compute_facts(data, plan(metrics=["số đơn"]))
    assert leak_reason("Mục number dẫn đầu.", leak_context(facts, CONTEXT_SCHEMA)) == ""
    assert leak_reason("Cao nhất ở number_cost.", leak_context(facts, schema(("number_cost", "")))) != ""


def test_unclean_sentences_hypothesis_and_questions_are_dropped() -> None:
    facts = dept_facts()
    context = context_for(facts)
    parts, dropped = _check_parts(
        out(phat_hien=["{location} có nhiều nhất.", "Sales có 5.000.000."], gia_thuyet="Có thể do total_freight_cost."),
        facts, "Chi phí", context)
    assert parts["phat_hien"] == ["Sales có 5.000.000."] and parts["gia_thuyet"] == "" and dropped == 2


def test_a_conclusion_with_a_blank_is_asked_again_once_then_falls_back() -> None:
    facts = dept_facts("total_expense", "tổng chi phí")
    bad = out("{location} dẫn đầu với 7.764.542.", next_questions=["Theo category?", "Q2", "Q3"])
    good = out("Product Management dẫn đầu với 7.764.542.", next_questions=["Theo tháng?", "Q2", "Q3"])
    llm = FakeLLM([bad, good])
    answer = write_insight_v2(llm, "Chi phí theo phòng ban", facts, CONTEXT_SCHEMA)
    assert answer.source == "llm_retry" and len(llm.calls) == 2 and "Product Management" in answer.text
    assert answer.next_questions == ["Theo tháng?", "Q2", "Q3"]
    stubborn = write_insight_v2(FakeLLM([bad, bad]), "Chi phí theo phòng ban", facts, CONTEXT_SCHEMA)
    assert stubborn.source == "facts" and "{" not in stubborn.text


def test_follow_up_questions_with_raw_names_are_dropped() -> None:
    facts = dept_facts()
    answer = write_insight_v2(FakeLLM([out(next_questions=["Theo total_freight_cost nào?", "Theo tháng?", "{x}?"])]),
                              "Chi phí theo phòng ban", facts, CONTEXT_SCHEMA)
    assert answer.next_questions == ["Theo tháng?"]


def test_a_metric_name_is_never_an_sql_expression() -> None:
    assert _metric_vi(plan(metrics=["COUNT(*)"])) == ""
    assert _metric_vi(plan(metrics=["Doanh thu (VND)"])) == "Doanh thu (VND)"
    assert display_names(["count(number)"], plan(metrics=["AVG(age)"], dimensions=["nhóm"])) == "nhóm"
    assert display_names(["count(number)"], None) == "giá trị"
    data = result([("nhom", "VARCHAR"), ("count(number)", "BIGINT")], [["a", 3], ["b", 1]])
    facts = compute_facts(data, plan(metrics=["COUNT(number)"]))
    assert not any("count(" in line.lower() for line in facts.lines)
    answer = write_insight_v2(FakeLLM([out("A có 3.")]), "Số lượng", facts,
                              schema(("number", "số điện thoại")), names="")
    assert answer.source == "llm"


# ------------------------------------------------------------------------------------------------ E. lists, 0/1

NAMES5 = [["Dell", 90.0], ["HP", 80.0], ["Asus", 70.0], ["Acer", 60.0], ["Lenovo", 50.0], ["MSI", 40.0]]


def test_the_full_list_is_a_fact_when_the_result_is_small_and_ranked_or_asked() -> None:
    data = result([("hang", "VARCHAR"), ("so_may", "BIGINT")], NAMES5)
    ranked = compute_facts(data, plan(metrics=["số máy"]), "Hãng nào bán nhiều nhất")
    assert ranked.danh_sach == [row[0] for row in NAMES5] and "Dell, HP, Asus" in ranked.named["danh_sach"].value
    other = compute_facts(data, plan("other", ["số máy"]), "Số máy theo hãng")
    assert other.danh_sach == []
    big = result([("hang", "VARCHAR"), ("so_may", "BIGINT")], [[f"H{i}", 100.0 - i] for i in range(11)])
    assert compute_facts(big, plan(metrics=["số máy"]), "Hãng nào").danh_sach == []


def test_top_five_with_too_few_names_is_asked_again_and_the_fallback_lists_all() -> None:
    data = result([("hang", "VARCHAR"), ("so_may", "BIGINT")], NAMES5[:5])
    facts = compute_facts(data, plan(metrics=["số máy"]), "Năm hãng nào bán nhiều máy nhất?")
    assert facts.asked_n == 5
    short = out("Dell dẫn đầu với 90 máy, tiếp theo là HP.")
    full = out("Năm hãng đầu là Dell, HP, Asus, Acer và Lenovo.")
    llm = FakeLLM([short, full])
    answer = write_insight_v2(llm, "Năm hãng nào bán nhiều máy nhất?", facts, schema(("hang", "Hãng")))
    assert answer.source == "llm_retry" and "danh_sach" in llm.calls[1][-1]["content"]
    stubborn = write_insight_v2(FakeLLM([short, short]), "Năm hãng nào bán nhiều máy nhất?", facts, schema())
    assert stubborn.source == "facts"
    assert all(name in stubborn.text for name in ["Dell", "HP", "Asus", "Acer", "Lenovo"])


def test_a_conclusion_that_names_every_item_needs_no_retry() -> None:
    data = result([("hang", "VARCHAR"), ("so_may", "BIGINT")], NAMES5[:5])
    facts = compute_facts(data, plan(metrics=["số máy"]), "Năm hãng nào bán nhiều máy nhất?")
    llm = FakeLLM([out("Dell, HP, Asus, Acer và Lenovo là năm hãng đầu.")])
    assert write_insight_v2(llm, "Năm hãng nào bán nhiều máy nhất?", facts, schema()).source == "llm"
    assert len(llm.calls) == 1


def test_zero_one_codes_read_yes_no_with_the_meaning() -> None:
    data = result([("is_referred", "BIGINT"), ("so_khach", "BIGINT")], [[0, 900], [1, 100]])
    facts = compute_facts(data, plan(metrics=["số khách"]), "Số khách theo giới thiệu",
                          meanings={"is_referred": "khách được giới thiệu"})
    assert facts.values == {"Không (khách được giới thiệu)": 900, "Có (khách được giới thiệu)": 100}
    assert "0 = " not in " ".join(facts.lines)
    bools = result([("vip", "BOOLEAN"), ("so_khach", "BIGINT")], [[False, 900], [True, 100]])
    named = compute_facts(bools, plan(metrics=["số khách"], dimensions=["khách VIP"]))
    assert set(named.values) == {"Không (khách VIP)", "Có (khách VIP)"}


def test_a_label_column_with_other_values_is_not_decoded() -> None:
    data = result([("diem", "BIGINT"), ("so_khach", "BIGINT")], [[1, 900], [2, 100], [3, 50]])
    assert set(compute_facts(data, plan(metrics=["số khách"])).values) == {"1", "2", "3"}
    text = result([("nhom", "VARCHAR"), ("so", "BIGINT")], [["0", 900], ["1", 100]])
    assert set(compute_facts(text, plan(metrics=["số khách"])).values) == {"0", "1"}


def test_a_ranking_without_item_names_is_not_named() -> None:
    data = result([("so_don", "BIGINT")], [[900], [700], [400]])
    facts = compute_facts(data, plan("ranking", ["số đơn"]), "Những nhóm nào có nhiều đơn nhất")
    assert facts.no_names and "Kết quả không có tên mục, không được tự đặt tên." in facts.lines
    parts = fallback_text(facts, "ranking")
    assert parts["ket_luan"].startswith("Kết quả không có tên mục; chỉ có giá trị 900; 700; 400")
    assert not compute_facts(data, plan("other", ["số đơn"])).no_names  # only ranking and list results


# ------------------------------------------------------------------------------------------------ F. metrics

def test_new_metrics_on_sample_strings() -> None:
    assert has_placeholder("Tại {location} cao.") and has_placeholder("[địa điểm]") and not has_placeholder("như [1].")
    assert has_raw_expr("COUNT(number) là 5") and has_raw_expr("AVG(age)") and not has_raw_expr("Doanh thu (VND) là 5")
    assert has_share_on_nonadditive("A chiếm 20% tổng.", "avg_expense", "")
    assert not has_share_on_nonadditive("A chiếm 20% tổng.", "total_expense", "")
    assert not has_share_on_nonadditive("A đạt 20.", "avg_expense", "")
    assert has_small_rate_pct("Tỷ lệ là 0,14%.") and has_small_rate_pct("tăng 0,05 điểm phần trăm")
    assert not has_small_rate_pct("Tỷ lệ là 10,14%.") and not has_small_rate_pct("Tỷ lệ là 14%.")
    assert has_pct_on_count("Có 8.728% khách.", [8728.0, 5.0]) and not has_pct_on_count("Tăng 250%.", [8728.0])
    assert has_incomplete_list("Dell là hãng đầu.", "Năm hãng nào?", ["Dell", "HP", "Asus", "Acer", "Lenovo"]) is True
    assert has_incomplete_list("Dell, HP, Asus, Acer, Lenovo.", "Năm hãng nào?",
                               ["Dell", "HP", "Asus", "Acer", "Lenovo"]) is False
    assert has_incomplete_list("Dell.", "Hãng nào bán nhiều nhất?", ["Dell", "HP"]) is None


def test_quality_metrics_rates() -> None:
    columns, rows = ["hang", "avg_cost"], [["Dell", 90.0], ["HP", 80.0]]
    good = quality_entry({"insight": "Dell cao nhất với 90."}, "Hãng nào cao nhất?", columns, rows)
    bad = quality_entry({"insight": "{x} chiếm 52,9% tổng, COUNT(a) là 0,14%.", "next_questions": []},
                        "Hãng nào cao nhất?", columns, rows)
    metrics = quality_metrics([good, bad])
    assert metrics["placeholder_rate"] == 0.5 and metrics["raw_expr_rate"] == 0.5
    assert metrics["share_nonadditive_rate"] == 0.5 and metrics["rate_scale_rate"] == 0.5
    assert metrics["pct_on_count_rate"] == 0.0 and metrics["incomplete_list_rate"] is None
    assert quality_metrics([])["placeholder_rate"] is None


# ------------------------------------------------------------------------------------------------ round 2: pipeline

def _run_pipeline(catalog, sql: str, question: str, conclusion: str = "Ghi nhận."):
    from viqa.config import Settings
    from viqa.contracts import SQLCandidate
    from viqa.pipeline import Pipeline

    llm = FakeLLM([SQLCandidate(sql=sql), out(conclusion)])
    settings = Settings(planner=False, knowledge=False, insight=True, insight_style=True)
    answer = Pipeline(catalog, llm, settings).run(question)
    return answer, llm.calls[-1][0]["content"]


PRODUCTS_SQL = ("SELECT p.product_name, COUNT(*) AS so_lan FROM order_products op "
                "JOIN products p ON p.product_id = op.product_id GROUP BY 1 ORDER BY 2 DESC")


def test_pipeline_passes_the_limit_so_a_cut_list_has_no_share_of_a_total(catalog) -> None:
    answer, prompt = _run_pipeline(catalog, PRODUCTS_SQL + " LIMIT 5", "Sản phẩm bán chạy nhất")
    assert "- danh_sach_cat =" in prompt and "ty_trong_1" not in prompt and "- tong =" not in prompt
    assert not any("tổng" in line.lower() and "chiếm" in line for line in answer.facts)
    whole, whole_prompt = _run_pipeline(catalog, PRODUCTS_SQL, "Sản phẩm bán chạy nhất")
    assert "- ty_trong_1 =" in whole_prompt and "- danh_sach_cat =" not in whole_prompt


def test_pipeline_labels_a_zero_one_dimension_with_the_catalog_meaning(catalog) -> None:
    sql = "SELECT reordered, COUNT(*) AS so_dong FROM order_products GROUP BY 1 ORDER BY 1"
    answer, prompt = _run_pipeline(catalog, sql, "Số dòng theo mua lại")
    assert "Có (1 nếu là lần mua lại)" in prompt and "Không (1 nếu là lần mua lại)" in prompt
    assert any("Có (1 nếu là lần mua lại)" in line for line in answer.facts)


def test_column_meanings_reads_the_schema() -> None:
    from viqa.insight import column_meanings

    found = column_meanings(schema(("department", "Phòng ban"), ("x", "")))
    assert found == {"department": "Phòng ban"} and column_meanings(None) == {}


def test_the_fallback_lists_every_item_for_a_which_question_without_a_count() -> None:
    data = result([("hang", "VARCHAR"), ("so_may", "BIGINT")], [["Dell", 90], ["HP", 80], ["Asus", 70]])
    asked = compute_facts(data, plan(metrics=["số máy"]), "Những hãng nào bán nhiều máy nhất?")
    assert asked.ask_list and "Gồm 3 mục theo thứ tự: Dell (90), HP (80), Asus (70)." in fallback_text(
        asked, "ranking")["ket_luan"]
    single = compute_facts(data, plan(metrics=["số máy"]), "Hãng nào bán nhiều máy nhất?")
    assert not single.ask_list and "Gồm" not in fallback_text(single, "ranking")["ket_luan"]


# ------------------------------------------------------------------------------------------------ T55f

def test_a_one_row_comparison_needs_no_label_column_but_a_ranking_does() -> None:
    from viqa.config import Settings
    from viqa.contracts import Answer
    from viqa.pipeline import Pipeline

    pipe = Pipeline.__new__(Pipeline)
    pipe.settings = Settings(planner=True, shape_check=True)
    one = result([("tang_pct", "DOUBLE")], [[12.5]])
    answer = Answer(question="Doanh thu tăng bao nhiêu phần trăm so với cùng kỳ?",
                    plan=plan("comparison", ["tăng"], ["kỳ"]))
    assert pipe._shape_error(answer, 1, one) is None
    two = result([("tang_pct", "DOUBLE")], [[12.5], [3.0]])
    assert pipe._shape_error(answer, 2, two) is not None  # two rows have items to name
    ranking = Answer(question="Phòng ban nào?", plan=plan("ranking", ["chi phí"], ["phòng ban"]))
    three = result([("chi_phi", "DOUBLE")], [[3.0], [2.0], [1.0]])
    assert pipe._shape_error(ranking, 3, three) is not None


def _share_facts():
    data = result([("khu_vuc", "VARCHAR"), ("n", "BIGINT")], [["Surburban", 8728], ["Urban", 7842], ["Rural", 2835]])
    return compute_facts(data, plan("ranking", ["tỷ lệ phần trăm"]), "Khu vực nào?")


def test_a_count_written_as_a_percent_is_dropped_but_a_share_is_kept() -> None:
    facts = _share_facts()
    assert facts.count_like and facts.metric_vi == "số lượng" and 8728.0 in facts.count_cells
    bad, ok = "Surburban chiếm 8.728%.", "Surburban chiếm 46,1% trên tổng 18.... "
    from viqa.insight import count_as_percent
    assert count_as_percent(bad, facts) and count_as_percent("Surburban đạt 8.728 phần trăm.", facts)
    assert not count_as_percent("Surburban có 8.728 và chiếm 46,1%.", facts)
    assert not count_as_percent("Tăng 250%.", facts) and ok


def test_the_metric_name_sent_to_the_model_drops_the_rate_words_of_a_count() -> None:
    facts = _share_facts()
    llm = FakeLLM([out("Surburban có 8.728.")])
    write_insight_v2(llm, "Khu vực nào?", facts, schema(("khu_vuc", "Khu vực")), "tỷ lệ phần trăm, khu vực")
    line = next(x for x in llm.calls[0][0]["content"].splitlines() if x.startswith("- metric_vi ="))
    assert "tỷ lệ" not in line and "phần trăm" not in line and "số lượng" in line


def test_a_number_of_another_item_is_dropped() -> None:
    data = result([("khu_vuc", "VARCHAR"), ("so", "BIGINT")], [["Surburban", 45], ["Urban", 40], ["Rural", 15]])
    facts = compute_facts(data, plan("ranking", ["số khách"]), "Khu vực nào?")
    total = facts.named["tong"].value
    assert total == 100
    from viqa.insight import number_of_another_item
    assert number_of_another_item("Rural chiếm 45,0%.", facts)
    assert not number_of_another_item("Surburban chiếm 45,0%.", facts)
    assert not number_of_another_item("Surburban 45,0% và Urban 40,0%.", facts)
    assert not number_of_another_item("Rural có 15 khách.", facts)
    kept, dropped = _check_parts(out(phat_hien=["Rural chiếm 45,0%.", "Surburban chiếm 45,0%."]), facts, "Khu vực nào?",
                                 leak_context(facts, None))
    assert kept["phat_hien"] == ["Surburban chiếm 45,0%."] and dropped == 1


def test_a_conclusion_with_the_number_of_another_item_is_asked_again() -> None:
    data = result([("khu_vuc", "VARCHAR"), ("so", "BIGINT")], [["Surburban", 45], ["Urban", 40], ["Rural", 15]])
    facts = compute_facts(data, plan("ranking", ["số khách"]), "Khu vực nào?")
    llm = FakeLLM([out("Rural chiếm 45,0%."), out("Surburban chiếm 45,0%.")])
    answer = write_insight_v2(llm, "Khu vực nào?", facts, schema(("khu_vuc", "Khu vực")))
    assert answer.source == "llm_retry" and len(llm.calls) == 2


def test_clean_metric_name() -> None:
    from viqa.insight import clean_metric_name

    assert clean_metric_name("Tỷ lệ hủy (%) = ROUND(100.0 * SUM(a) / COUNT(*), 2)") == "Tỷ lệ hủy"
    assert clean_metric_name("Tỷ lệ hoàn thành (%)") == "Tỷ lệ hoàn thành"
    assert clean_metric_name("Doanh thu (VND)") == "Doanh thu (VND)" and clean_metric_name("  số   đơn ") == "số đơn"
    assert clean_metric_name("COUNT(*)") == "" and clean_metric_name("= SUM(x)") == ""
    data = result([("nhom", "VARCHAR"), ("ty_le", "DOUBLE")], [["a", 5.0], ["b", 3.0]])
    assert compute_facts(data, plan("ranking", ["Tỷ lệ hủy (%) = ROUND(1, 2)"])).metric_vi == "Tỷ lệ hủy"
    assert display_names(["x"], plan(metrics=["Tỷ lệ (%) = ROUND(1)"], dimensions=["nhóm"])) == "Tỷ lệ, nhóm"


def test_with_no_display_name_the_catalog_meaning_names_the_metric() -> None:
    data = result([("nhom", "VARCHAR"), ("chi_phi", "DOUBLE")], [["a", 5.0], ["b", 3.0]])
    facts = compute_facts(data, plan("ranking", ["= ROUND(1)"]), "Nhóm nào?")
    llm = FakeLLM([out("A cao nhất với 5.")])
    write_insight_v2(llm, "Nhóm nào?", facts, schema(("chi_phi", "Chi phí")), "")
    assert "- metric_vi = Chi phí" in llm.calls[0][0]["content"]
