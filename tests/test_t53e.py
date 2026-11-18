"""T53e: meaning of the fact pack (thin periods, direction, multiples, rates, units, labels) and the new metrics."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from viqa import prompts
from viqa.bench.__main__ import _parser, main
from viqa.bench.insight_eval import (
    compute_metrics,
    has_bad_ratio,
    has_raw_period,
    has_relative_rate,
    has_unit_dup,
    load_insight_cases,
    recompute_metrics,
)
from viqa.contracts import AnalysisPlan, ExecutionResult
from viqa.insight import compute_facts, keyed_facts, numbers_supported, thin_tail
from viqa.insight_fallback import fallback_text
from viqa.knowledge.styles import FACT_KEYS, default_bank

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "bench" / "insight" / "cases.yaml"


def result(columns: list[tuple[str, str]], rows: list[list[object]]) -> ExecutionResult:
    return ExecutionResult(columns=[name for name, _ in columns], column_types=[dtype for _, dtype in columns],
                           rows=rows, row_count=len(rows))


def plan(shape: str = "other", metrics: list[str] | None = None) -> AnalysisPlan:
    return AnalysisPlan(answer_shape=shape, metrics=metrics or [])  # type: ignore[arg-type]


def value(facts, key):
    return facts.named[key].value


def months(values: list[float], year: int = 2018, month: int = 1) -> list[list[object]]:
    rows = []
    for index, number in enumerate(values):
        shift = month - 1 + index
        rows.append([f"{year + shift // 12}-{shift % 12 + 1:02d}", number])
    return rows


MONTH_COLUMNS = [("thang", "VARCHAR"), ("so_don", "BIGINT")]
OLIST_ORDERS = [7269, 6728, 7211, 6939, 6873, 6167, 6292, 6512, 16, 4]  # in15
SCORES = [["office_furniture", 3.62], ["không rõ", 3.91], ["bed_bath_table", 3.97], ["telephony", 4.0],
          ["furniture_decor", 4.01], ["computers_accessories", 4.03], ["baby", 4.04], ["consoles_games", 4.07]]
SCORE_COLUMNS = [("danh_muc", "VARCHAR"), ("diem_danh_gia_tb", "DOUBLE")]


# ---- A. thin last periods -------------------------------------------------------------------------------------

def test_two_thin_months_are_kept_out_of_the_trend_keys():
    facts = compute_facts(result(MONTH_COLUMNS, months(OLIST_ORDERS)), plan("trend", ["số đơn"]))
    assert value(facts, "ky_thieu") == "tháng 9/2018, tháng 10/2018" and value(facts, "so_ky_thieu") == 2
    assert value(facts, "ky_cuoi_bat_thuong") == 1.0
    assert value(facts, "ky_cuoi") == "tháng 8/2018" and value(facts, "gia_tri_cuoi") == 6512
    assert value(facts, "ty_le_thay_doi") == round((6512 - 7269) / 7269 * 100, 1)  # -10.4, not -99.9
    assert value(facts, "ky_truoc") == "tháng 7/2018" and value(facts, "ky_day") == "tháng 6/2018"
    assert value(facts, "xu_huong") == "giảm"
    assert value(facts, "ty_le_ky_cuoi_trung_vi") < 1  # the first thin month (16) against the median of the full ones
    note = fallback_text(facts, "trend")["luu_y"]
    assert note == ("Tháng 9/2018, tháng 10/2018 có số liệu rất thấp (2 kỳ cuối), nhiều khả năng dữ liệu chưa đủ "
                    "nên không đưa vào so sánh.")
    parts = fallback_text(facts, "trend")
    assert "tháng 8/2018" in parts["ket_luan"] and "99" not in parts["ket_luan"]
    assert numbers_supported(" ".join([parts["ket_luan"], *parts["phat_hien"], note]), facts, "")


def test_thin_tail_rules():
    full = [100.0] * 8
    assert thin_tail(full + [49.0]) == 1 and thin_tail(full + [50.0]) == 0  # strictly below half the median
    assert thin_tail(full + [10.0, 5.0, 1.0]) == 3 and thin_tail(full + [10.0, 5.0, 1.0, 2.0]) == 3  # at most 3
    assert thin_tail(full + [10.0, 100.0]) == 0  # a thin month followed by a full one is not "at the end"
    assert thin_tail([100.0, 100.0, 100.0, 10.0]) == 1 and thin_tail([100.0, 100.0, 10.0]) == 0  # at least 4 periods


def test_an_average_series_is_never_called_thin():
    data = result([("thang", "VARCHAR"), ("gia_tb", "DOUBLE")], months([100.0] * 8 + [5.0]))
    facts = compute_facts(data, plan("trend", ["giá trị trung bình"]))
    assert "ky_thieu" not in facts.named and value(facts, "ky_cuoi") == "tháng 9/2018"


# ---- B. direction ---------------------------------------------------------------------------------------------

def test_rising_rows_and_a_lowest_question_make_the_lowest_item_first():
    question = "Trong các danh mục có ít nhất 500 lượt đánh giá, 8 danh mục nào có điểm thấp nhất?"
    facts = compute_facts(result(SCORE_COLUMNS, SCORES), plan("ranking", ["điểm đánh giá"]), question)
    assert value(facts, "chieu") == "thap_nhat" and value(facts, "muc_1") == "office_furniture"
    assert value(facts, "gia_tri_1") == 3.62 and value(facts, "muc_2") == "không rõ"
    assert value(facts, "muc_cuoi") == "consoles_games" and value(facts, "gia_tri_cuoi") == 4.07
    assert not [key for key in facts.named if key.startswith("lan_")]
    assert next(iter(facts.named)) == "chieu"
    assert facts.named["chieu"].text == "Câu hỏi hỏi các mục thấp nhất; office_furniture là mục thấp nhất."
    assert facts.lines[1] == facts.named["chieu"].text
    text = fallback_text(facts, "ranking")["ket_luan"]
    assert text.startswith(  # T55b: the question asks for 8 items, so the fallback lists them all after the sentence
        "Mục office_furniture có điểm đánh giá thấp nhất (3,62); cao nhất là consoles_games (4,07). Gồm 8 mục")


def test_the_direction_comes_from_the_rows_alone_and_the_question_alone():
    rising = compute_facts(result(SCORE_COLUMNS, SCORES), plan("ranking"))
    assert value(rising, "chieu") == "thap_nhat" and value(rising, "muc_1") == "office_furniture"
    shuffled = [SCORES[3], SCORES[0], SCORES[6], SCORES[1], SCORES[7], SCORES[2], SCORES[5], SCORES[4]]
    asked = compute_facts(result(SCORE_COLUMNS, shuffled), plan("ranking"), "Danh mục nào kém nhất?")
    assert value(asked, "chieu") == "thap_nhat" and value(asked, "muc_1") == "office_furniture"
    plain = compute_facts(result(SCORE_COLUMNS, shuffled), plan("ranking"), "Danh mục nào cao nhất?")
    assert value(plain, "chieu") == "cao_nhat" and value(plain, "muc_1") == "consoles_games"
    assert plain.named["chieu"].text == "Câu hỏi hỏi các mục cao nhất; consoles_games là mục cao nhất."
    both = compute_facts(result(SCORE_COLUMNS, shuffled), plan("ranking"), "Mục cao nhất và thấp nhất là gì?")
    assert value(both, "chieu") == "cao_nhat"


def test_the_lowest_first_pack_of_a_summable_metric():
    rows = [["a", 5], ["b", 30], ["c", 40], ["d", 100]]
    facts = compute_facts(result([("nhom", "VARCHAR"), ("so_don", "BIGINT")], rows), plan("ranking", ["số đơn"]),
                          "Nhóm nào có ít đơn nhất?")
    assert value(facts, "muc_1") == "a" and value(facts, "muc_2") == "b" and value(facts, "muc_cuoi") == "d"
    assert value(facts, "lan_1_2") == 6.0  # b over a: the larger over the smaller
    assert facts.named["lan_1_2"].text == "b gấp 6 lần a (5 đơn)."
    assert value(facts, "lan_1_cuoi") == 20.0 and "lan_1_tb" not in facts.named
    parts = fallback_text(facts, "ranking")
    assert parts["ket_luan"].startswith("Mục a thấp nhất về số đơn với 5, chiếm 2,9% trong tổng 175.")
    assert parts["phat_hien"][0] == "Mục b gấp 6 lần a (5)."


# ---- C. multiples ---------------------------------------------------------------------------------------------

def test_a_comparison_never_writes_a_multiple_below_one_or_below_1_2():
    data = result([("nam", "VARCHAR"), ("doanh_thu", "HUGEINT")], [["2024", 1026009300], ["2025", 1190021600]])
    facts = compute_facts(data, plan("comparison", ["doanh thu"]))
    assert not [key for key in facts.named if key.startswith("lan_")]
    assert value(facts, "hon_lon_nho_pt") == 16.0 and value(facts, "muc_lon") == "năm 2025"
    assert facts.named["hon_lon_nho_pt"].text == (  # T55b: the text names the basis
        "năm 2025 cao hơn năm 2024 16,0% (so với năm 2024, 1.026.009.300).")
    assert value(facts, "ty_le_thay_doi") == 16.0 and value(facts, "tang_giam") == "tăng"
    assert all("gấp" not in line for line in facts.lines)
    swapped = compute_facts(result([("nam", "VARCHAR"), ("doanh_thu", "HUGEINT")],
                                   [["2025", 1190021600], ["2024", 1026009300]]), plan("comparison"))
    assert value(swapped, "muc_lon") == "năm 2025" and value(swapped, "tang_giam") == "giảm"


def test_a_big_ratio_is_a_multiple_of_the_larger_over_the_smaller():
    data = result([("nam", "VARCHAR"), ("doanh_thu", "DOUBLE")], [["2017", 200.0], ["2018", 100.0]])
    facts = compute_facts(data, plan("comparison"))
    assert value(facts, "lan_lon_nho") == 2.0 and value(facts, "muc_lon") == "năm 2017"
    assert value(facts, "muc_nho") == "năm 2018" and "hon_lon_nho_pt" not in facts.named


def test_a_close_first_pair_reads_as_a_percent_and_an_average_has_no_multiple():
    rows = [["a", 1100], ["b", 1000], ["c", 200]]
    facts = compute_facts(result([("nhom", "VARCHAR"), ("so_don", "BIGINT")], rows), plan("ranking", ["số đơn"]))
    assert "lan_1_2" not in facts.named and value(facts, "hon_1_2_pt") == 10.0
    assert facts.named["hon_1_2_pt"].text == "a cao hơn b 10,0% (so với b, 1.000 đơn)."  # T55b: names the basis
    assert fallback_text(facts, "ranking")["phat_hien"][0] == "Mục a cao hơn b 10,0%."
    avg_rows = [["a", 300.0], ["b", 100.0], ["c", 50.0]]
    means = compute_facts(result([("nhom", "VARCHAR"), ("gia_tb", "DOUBLE")], avg_rows),
                          plan("ranking", ["giá trị trung bình"]))
    assert not [key for key in means.named if key.startswith(("lan_", "hon_"))]
    assert value(means, "chenh_lech") == 250 and value(means, "chenh_1_2") == 200


# ---- D. rates ---------------------------------------------------------------------------------------------------

def test_a_rate_trend_moves_in_percentage_points():
    rates = [4.13, 4.55, 4.33, 3.59, 4.43, 3.05, 3.07, 2.95, 3.92, 3.08]  # in20
    data = result([("thang", "VARCHAR"), ("ty_le_huy", "DOUBLE")], months(rates, 2025))
    facts = compute_facts(data, plan("trend", ["tỷ lệ hủy"]))
    assert facts.rate and "ty_le_thay_doi" not in facts.named and "ty_le_ky_truoc" not in facts.named
    assert value(facts, "chenh_diem_pt") == -1.05 and value(facts, "chenh_diem_pt_ky_truoc") == -0.84
    assert facts.named["gia_tri_dau"].text == "tháng 1/2025: 4,13%."
    assert facts.named["chenh_diem_pt"].text == "Từ tháng 1/2025 đến tháng 10/2025 giảm 1,05 điểm phần trăm."
    assert "ky_thieu" not in facts.named  # a rate is not summable, so no period is called thin
    assert any("điểm phần trăm" in line for line in facts.lines) and not any("25,4" in line for line in facts.lines)
    parts = fallback_text(facts, "trend")
    assert parts["ket_luan"] == ("Tỷ lệ hủy giảm từ 4,13% (tháng 1/2025) xuống 3,08% (tháng 10/2025), "
                                 "tương ứng giảm 1,05 điểm phần trăm.")
    assert parts["phat_hien"][1] == "Tháng 10/2025 giảm 0,84 điểm phần trăm so với tháng 9/2025."
    assert numbers_supported(" ".join([parts["ket_luan"], *parts["phat_hien"]]), facts, "")


def test_a_rate_comparison_and_the_rate_detection():
    data = result([("loai", "VARCHAR"), ("ty_le_huy", "DOUBLE")], [["thường", 4.0], ["vip", 2.5]])
    facts = compute_facts(data, plan("comparison", ["tỷ lệ hủy"]))
    assert "ty_le_thay_doi" not in facts.named and value(facts, "chenh_diem_pt") == -1.5
    assert fallback_text(facts, "comparison")["ket_luan"] == (
        "Mục vip đạt 2,5%, giảm 1,5 điểm phần trăm so với thường (4%).")
    by_vi = compute_facts(result([("thang", "VARCHAR"), ("gia_tri", "DOUBLE")], months([10.0, 20.0, 15.0, 12.0])),
                          plan("trend", ["tỷ lệ hoàn thành (%)"]))
    assert by_vi.rate and "chenh_diem_pt" in by_vi.named
    weak = compute_facts(result([("nhom", "VARCHAR"), ("ratio", "DOUBLE")], [["a", 0.5], ["b", 0.2]]), plan("ranking"))
    assert weak.rate
    big_rows = [["a", 500.0], ["b", 200.0]]
    big = compute_facts(result([("nhom", "VARCHAR"), ("ratio", "DOUBLE")], big_rows), plan("ranking"))
    assert not big.rate  # a weak name needs every value in [0, 100]


# ---- E. units and period labels --------------------------------------------------------------------------------

@pytest.mark.parametrize(("metric_vi", "expected"), [
    ("số hóa đơn", "hóa đơn"), ("số lượng đơn hàng", "đơn hàng"), ("tổng số khách", "khách"),
    ("tổng doanh thu", ""), ("giá trị đơn trung bình", ""), ("lợi nhuận gộp", ""), ("tỷ lệ hóa đơn bị hủy", ""),
    ("điểm đánh giá", ""), ("", ""),
])
def test_unit_name_from_the_display_name(metric_vi, expected):
    from viqa.insight import unit_name

    assert unit_name(metric_vi, "cot") == expected


def test_the_unit_is_written_without_the_counting_word():
    facts = compute_facts(result([("so_hoa_don", "BIGINT")], [[3804]]), plan("single_value", ["số hóa đơn"]))
    assert facts.don_vi == "hóa đơn" and value(facts, "don_vi") == "hóa đơn"
    assert facts.named["gia_tri_so_hoa_don"].text == "so_hoa_don: 3.804 hóa đơn."
    money = compute_facts(result([("tong_doanh_thu", "DOUBLE")], [[1234.5]]), plan("single_value", ["tổng doanh thu"]))
    assert money.don_vi == "" and "don_vi" not in money.named
    group = compute_facts(result([("chi_nhanh", "VARCHAR"), ("so_hoa_don", "BIGINT")], [["a", 30], ["b", 10]]),
                          plan("ranking", ["số hóa đơn"]))
    assert group.named["gia_tri_1"].text == "a: 30 hóa đơn." and "don_vi = hóa đơn" in keyed_facts(group, "số hóa đơn")


def test_period_labels_in_named_and_in_the_keyed_pack():
    quarters = compute_facts(result([("quy", "VARCHAR"), ("so_don", "BIGINT")],
                                    [["2024-Q1", 10], ["2024-Q2", 12], ["2024-Q3", 11], ["2024-Q4", 13]]),
                             plan("trend", ["số đơn"]))
    assert value(quarters, "ky_dau") == "quý 1/2024" and value(quarters, "ky_cuoi") == "quý 4/2024"
    year_rows = [["2023", 10], ["2024", 12], ["2025", 15]]
    years = compute_facts(result([("nam", "VARCHAR"), ("so_don", "BIGINT")], year_rows), plan("trend", ["số đơn"]))
    assert value(years, "ky_cuoi") == "năm 2025"
    pack = keyed_facts(compute_facts(result(MONTH_COLUMNS, months(OLIST_ORDERS)), plan("trend", ["số đơn"])), "số đơn")
    assert "ky_thieu = tháng 9/2018, tháng 10/2018" in pack and "ky_cuoi = tháng 8/2018" in pack
    assert not re.search(r"\b\d{4}-\d{2}\b", pack)
    fact_text = compute_facts(result(MONTH_COLUMNS, months(OLIST_ORDERS)), plan("trend"))
    assert numbers_supported("Tháng 8/2018 có 6.512 đơn, còn tháng 9/2018 chỉ có 16.", fact_text, "")


# ---- F. labels -------------------------------------------------------------------------------------------------

def test_concentration_labels_on_boundary_examples():
    def label(values):
        rows = [[f"m{i}", v] for i, v in enumerate(values)]
        facts = compute_facts(result([("nhom", "VARCHAR"), ("so_don", "BIGINT")], rows), plan("ranking", ["số đơn"]))
        return value(facts, "muc_do_tap_trung") if "muc_do_tap_trung" in facts.named else None

    assert label([50, 20, 20, 10]) == "rất cao" and label([49, 21, 20, 10]) != "rất cao"
    assert label([30, 25, 20, 15, 10]) == "vừa"  # 4 of 5 items to 80%, top 30% = exactly 1.5 x the even share
    assert label([20, 20, 20, 20, 20]) == "phân tán"
    assert label([40, 40, 4, 4, 4, 4, 2, 2]) == "cao"  # 2 of 8 items hold 80%
    assert label([30, 30, 40]) is None  # fewer than 4 items
    averages = compute_facts(result([("nhom", "VARCHAR"), ("gia_tb", "DOUBLE")],
                                    [["a", 5.0], ["b", 4.0], ["c", 3.0], ["d", 2.0]]), plan("ranking"))
    assert "muc_do_tap_trung" not in averages.named


def test_gap_labels_between_the_first_two_items():
    def gap(first, second, kind="BIGINT"):
        rows = [["a", first], ["b", second], ["c", 1]]
        return value(compute_facts(result([("nhom", "VARCHAR"), ("so_don", kind)], rows), plan("ranking")),
                     "khoang_cach_1_2")

    assert gap(200, 100) == "rất xa" and gap(199, 100) == "rõ" and gap(120, 100) == "rõ" and gap(119, 100) == "sát nhau"
    avg = compute_facts(result([("nhom", "VARCHAR"), ("gia_tb", "DOUBLE")], [["a", 4.5], ["b", 4.0], ["c", 3.0]]),
                        plan("ranking"))
    assert value(avg, "khoang_cach_1_2") == "sát nhau"  # computed for averages too (relative gap 12.5%)


def test_trend_labels():
    def label(values, column="so_don", dtype="BIGINT"):
        data = result([("thang", "VARCHAR"), (column, dtype)], months(values))
        return value(compute_facts(data, plan("trend")), "xu_huong")

    assert label([100, 105, 110, 120]) == "tăng" and label([100, 90, 80, 70]) == "giảm"
    assert label([100, 101, 99, 102, 100]) == "đi ngang" and label([100, 109]) == "đi ngang"
    assert label([100, 110]) == "tăng"
    assert label([100, 160, 90, 170, 95, 100]) == "biến động"  # up and down alternate, range is over 30% of the mean
    assert label([3.0, 3.5, 3.9], "ty_le_huy", "DOUBLE") == "đi ngang"  # a rate needs one point to count as a move
    assert label([3.0, 3.5, 4.1], "ty_le_huy", "DOUBLE") == "tăng"


# ---- G. prompt and cards --------------------------------------------------------------------------------------

def test_the_prompt_has_rules_10_to_13_and_the_hypothesis_addition():
    text = prompts.render("insight_v2", facts="-", tables="-", methods="-", cards="")
    assert "10. Trả lời đúng chiều câu hỏi: hỏi thấp nhất thì kết luận nêu mục thấp nhất." in text
    assert ("11. Chỉ dùng tính từ đánh giá (rõ, sát nhau, tập trung, phân tán, tăng, giảm, đi ngang, biến động) khi dữ "
            "kiện có nhãn tương ứng (`khoang_cach_1_2`, `muc_do_tap_trung`, `xu_huong`); không chép lời đánh giá của "
            "thẻ mẫu nếu nhãn khác.") in text
    assert ("12. Câu hỏi dạng 'những … nào' thì kết luận nêu tên 3 mục đầu và nói rõ tổng số mục; không liệt kê thiếu "
            "mà làm như đã đủ.") in text
    assert ("13. Viết số kèm đơn vị theo `don_vi` (ví dụ '3.804 hóa đơn'). Chỉ dùng 'điểm phần trăm' khi dữ kiện "
            "có khóa `chenh_diem_pt…`; mọi thay đổi khác viết bằng '%'. Chênh lệch của điểm đánh giá hay giá trị "
            "trung bình "
            "thì viết bằng đơn vị của chỉ số (ví dụ 0,45 điểm), không quy ra phần trăm.") in text
    assert ("Yếu tố nêu trong giả thuyết phải là thứ kiểm tra được bằng các bảng và cột đã cho, hoặc là giới hạn của "
            "dữ liệu; không nêu mùa vụ khi kết quả không có chiều thời gian.") in text


def test_card_r01_uses_the_gap_label_and_the_new_keys_pass_the_loader():
    cards = {card.id: card for card in default_bank().items}
    assert any("{khoang_cach_1_2}" in item for item in cards["ban_le/r01"].phat_hien)
    assert not any("rõ:" in item for item in cards["ban_le/r01"].phat_hien)
    assert "lệch hẳn" not in " ".join(cards["ban_le/r02"].phat_hien)
    for key in ("chieu", "don_vi", "hon_1_2_pt", "lan_lon_nho", "ky_thieu", "so_ky_thieu", "khoang_cach_1_2",
                "muc_do_tap_trung", "xu_huong", "chenh_diem_pt", "chenh_diem_pt_ky_truoc"):
        assert key in FACT_KEYS


def test_every_card_blank_names_a_key_the_pack_can_produce():
    # The loader already checks the blanks against FACT_KEYS; here each key must really exist in some pack.
    produced = set()
    packs = [
        compute_facts(result(MONTH_COLUMNS, months(OLIST_ORDERS)), plan("trend", ["số đơn"])),
        compute_facts(result(SCORE_COLUMNS, SCORES), plan("ranking", ["điểm"]), "thấp nhất"),
        compute_facts(result([("nhom", "VARCHAR"), ("so_don", "BIGINT")], [[f"m{i}", 100 - i * 7] for i in range(10)]),
                      plan("ranking", ["số hóa đơn"])),
    ]
    for facts in packs:
        produced |= set(facts.named)
    assert {"ky_thieu", "chieu", "khoang_cach_1_2", "muc_do_tap_trung", "xu_huong", "don_vi"} <= produced


# ---- H. metrics ------------------------------------------------------------------------------------------------

def test_wording_mistake_detectors_on_sample_strings():
    assert has_bad_ratio("Mục A gấp 0,86 lần mục B.") and has_bad_ratio("A gấp 1,04 lần B")
    assert has_bad_ratio("gấp 1,12 lần")
    assert not has_bad_ratio("gấp 1,2 lần") and not has_bad_ratio("gấp 2,05 lần") and not has_bad_ratio("gấp 10,5 lần")
    assert has_unit_dup("Có 3.804 số hóa đơn trong năm.") and not has_unit_dup("Có 3.804 hóa đơn trong năm.")
    assert not has_unit_dup("Số hóa đơn là 3.804.")
    assert has_raw_period("Tháng 2025-10 có 4 đơn.") and has_raw_period("Quý 2025-Q4 thấp nhất.")
    assert not has_raw_period("Tháng 10/2025 có 4 đơn; mã 12345-6789.")
    assert has_relative_rate("Tỷ lệ hủy giảm 25,4% so với đầu năm.")
    assert not has_relative_rate("Tỷ lệ hủy giảm 1,05 điểm phần trăm so với đầu năm.")
    assert has_relative_rate("Giảm 1,05 điểm phần trăm. Tăng 3% nữa.")  # the second sentence has no "điểm phần trăm"


def _record(case_id, text, question, columns, variant="V2"):
    return {"id": case_id, "variant": variant, "model": "m", "question": question, "columns": columns,
            "insight": text, "insight_parts": None, "insight_source": "llm", "insight_dropped": 0,
            "next_questions": [], "warnings": [], "usage": {"input_tokens": 10, "output_tokens": 5, "calls": 1}}


@pytest.fixture(scope="module")
def cases():
    return load_insight_cases(CASES)


def test_the_four_new_metrics_on_a_mixed_set(cases):
    by_id = {case.id: case for case in cases}
    records = [
        _record("in04", "Danh mục A gấp 1,04 lần danh mục B.", by_id["in04"].question, by_id["in04"].result.columns),
        _record("in15", "Có 3.804 số hóa đơn; tháng 2018-09 rất thấp.", by_id["in15"].question,
                by_id["in15"].result.columns),
        _record("in20", "Tỷ lệ hủy giảm 25,4%.", by_id["in20"].question, by_id["in20"].result.columns),
        _record("in22", "Doanh thu tăng 16%.", by_id["in22"].question, by_id["in22"].result.columns),
    ]
    metrics = compute_metrics(records, by_id, "V2", "m")
    assert metrics["bad_ratio_rate"] == 0.25 and metrics["unit_dup_rate"] == 0.25
    assert metrics["raw_period_rate"] == 0.25
    assert metrics["n_rate_cases"] == 1 and metrics["rate_relative_rate"] == 1.0  # only in20 is a rate case
    clean = compute_metrics([_record("in22", "Doanh thu năm 2025 cao hơn 16%.", by_id["in22"].question, [])],
                            by_id, "V2", "m")
    assert clean["bad_ratio_rate"] == clean["unit_dup_rate"] == clean["raw_period_rate"] == 0.0
    assert clean["rate_relative_rate"] is None  # no rate case in the set


def test_insight_metrics_rewrites_metrics_json_and_keeps_cases_jsonl(cases, tmp_path, capsys):
    by_id = {case.id: case for case in cases}
    run = tmp_path / "fake_run"
    run.mkdir()
    lines = [json.dumps(_record(case_id, text, by_id[case_id].question, by_id[case_id].result.columns),
                        ensure_ascii=False)
             for case_id, text in (("in05", "Điểm gấp 1,12 lần."), ("in20", "Tỷ lệ giảm 25,4%."))]
    (run / "cases.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (run / "meta.json").write_text(json.dumps({"variant": "V2", "model": "m"}), encoding="utf-8")
    (run / "metrics.json").write_text(json.dumps({"numbers_ok_rate": 0.9, "n": 2}), encoding="utf-8")
    before = (run / "cases.jsonl").read_bytes()
    assert _parser().parse_args(["insight-metrics", "--run", str(run)]).command == "insight-metrics"
    assert main(["insight-metrics", "--run", str(run)]) == 0
    assert "bad_ratio_rate" in capsys.readouterr().out
    saved = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
    assert saved["bad_ratio_rate"] == 0.5 and saved["rate_relative_rate"] == 1.0 and saved["n_scored"] == 2
    assert saved["numbers_ok_rate"] == 0.9  # carried over: the facts of the original run are not stored
    assert (run / "cases.jsonl").read_bytes() == before
    assert recompute_metrics(run, cases)["n"] == 2
    with pytest.raises(ValueError, match="Không có kết quả"):
        recompute_metrics(tmp_path, cases)


# ---- pack on the stored in05 / in15 / in20 results ----------------------------------------------------------------

def test_stored_cases_give_the_expected_meaning(cases):
    by_id = {case.id: case for case in cases}

    def pack(case_id):
        case = by_id[case_id]
        return compute_facts(case.result, case.plan(), case.question)

    in05, in15, in20 = pack("in05"), pack("in15"), pack("in20")
    assert value(in05, "chieu") == "thap_nhat" and value(in05, "muc_1") == "office_furniture"
    assert value(in15, "ky_thieu") == "tháng 9/2018, tháng 10/2018" and value(in15, "ky_cuoi") == "tháng 8/2018"
    assert in20.rate and "ty_le_thay_doi" not in in20.named and value(in20, "chenh_diem_pt") == -1.05
    in22 = pack("in22")
    assert "lan_lon_nho" not in in22.named and value(in22, "hon_lon_nho_pt") == 16.0
    in04 = pack("in04")
    assert "lan_1_2" not in in04.named and value(in04, "hon_1_2_pt") == 4.5  # health_beauty over watches_gifts
