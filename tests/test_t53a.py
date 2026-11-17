"""T53a: keyed facts, the number check over them, and the fallback insight written as prose."""
from __future__ import annotations

from viqa.contracts import AnalysisPlan, ExecutionResult
from viqa.insight import compute_facts, numbers_supported
from viqa.insight_fallback import fallback_text


def result(columns: list[tuple[str, str]], rows: list[list[object]]) -> ExecutionResult:
    return ExecutionResult(columns=[name for name, _ in columns], column_types=[dtype for _, dtype in columns],
                           rows=rows, row_count=len(rows))


def plan(shape: str = "other", metrics: list[str] | None = None) -> AnalysisPlan:
    return AnalysisPlan(answer_shape=shape, metrics=metrics or [])  # type: ignore[arg-type]


STATUS = [["delivered", 96478], ["shipped", 1107], ["canceled", 625], ["unavailable", 609], ["invoiced", 314],
          ["processing", 301], ["created", 5], ["approved", 2]]
STATUS_COLUMNS = [("trang_thai", "VARCHAR"), ("so_don", "BIGINT")]
MONTHS = [7269, 6728, 7211, 6939, 6873, 6167, 6292, 6512]


def month_rows(values: list[float], start_year: int = 2018, start_month: int = 1) -> list[list[object]]:
    rows = []
    for index, value in enumerate(values):
        month = start_month - 1 + index
        rows.append([f"{start_year + month // 12}-{month % 12 + 1:02d}", value])
    return rows


MONTH_COLUMNS = [("thang", "VARCHAR"), ("so_don", "BIGINT")]


def value(facts, key):
    return facts.named[key].value


def test_status_ranking_has_shares_ratios_and_concentration():
    facts = compute_facts(result(STATUS_COLUMNS, STATUS), plan("ranking", ["số đơn"]))
    assert value(facts, "ty_trong_1") == 97.0 and value(facts, "lan_1_2") == 87.15
    assert value(facts, "so_muc_80") == 1 and value(facts, "so_muc_duoi_1") == 6 and value(facts, "so_muc") == 8
    assert value(facts, "muc_1") == "delivered" and value(facts, "muc_cuoi") == "approved"
    assert value(facts, "gia_tri_cuoi") == 2 and value(facts, "tong") == 99441
    parts = fallback_text(facts, "list")
    assert parts["ket_luan"] == "Mục delivered dẫn đầu về số đơn với 96.478, chiếm 97,0% trong tổng 99.441."
    assert parts["phat_hien"][0] == "Mục delivered gấp 87,15 lần shipped (1.107)."
    assert parts["phat_hien"][1] == "7 mục còn lại cộng lại chỉ chiếm 3,0%." and parts["luu_y"] == ""
    assert numbers_supported(" ".join([parts["ket_luan"], *parts["phat_hien"]]), facts, "")
    spread = compute_facts(result(STATUS_COLUMNS, [["a", 30], ["b", 25], ["c", 20], ["d", 15], ["e", 10]]),
                           plan("list", ["số đơn"]))
    assert fallback_text(spread, "list")["phat_hien"][1] == "4 trong 5 mục đã chiếm 80% tổng."


def test_monthly_trend_names_peak_trough_and_last_step():
    facts = compute_facts(result(MONTH_COLUMNS, month_rows(MONTHS)), plan("trend", ["số đơn"]))
    # T53e: period labels in `named` read as a person says them ("tháng 1/2018"), not as "2018-01"
    assert value(facts, "ky_dinh") == "tháng 1/2018" and value(facts, "ky_day") == "tháng 6/2018"
    assert value(facts, "ky_truoc") == "tháng 7/2018" and value(facts, "ty_le_ky_truoc") == 3.5
    assert (value(facts, "so_ky_tang"), value(facts, "so_ky_giam")) == (3, 4)
    assert value(facts, "tang_giam_ky_truoc") == "tăng" and value(facts, "ky_tang_manh") == "tháng 3/2018"
    assert "ky_cuoi_bat_thuong" not in facts.named
    parts = fallback_text(facts, "trend")
    assert parts["ket_luan"] == ("Số đơn giảm từ 7.269 (tháng 1/2018) xuống 6.512 (tháng 8/2018), "
                                 "tương ứng giảm 10,4%.")
    assert parts["phat_hien"] == ["Cao nhất ở tháng 1/2018 (7.269), thấp nhất ở tháng 6/2018 (6.167).",
                                  "Tháng 8/2018 tăng 3,5% so với tháng 7/2018."]
    assert numbers_supported(" ".join([parts["ket_luan"], *parts["phat_hien"]]), facts, "")


def test_a_last_month_far_below_the_median_is_flagged():
    values = [1000, 1100, 900, 1050, 980, 1020, 1010, 990, 1005, 1015, 995, 101]
    facts = compute_facts(result(MONTH_COLUMNS, month_rows(values)), plan("trend", ["số đơn"]))
    assert value(facts, "ky_cuoi_bat_thuong") == 1.0 and value(facts, "ty_le_ky_cuoi_trung_vi") < 50
    note = fallback_text(facts, "trend")["luu_y"]
    # T53e: the thin period is named and kept out of the trend keys
    assert note == ("Tháng 12/2018 có số liệu rất thấp (1 kỳ cuối), nhiều khả năng dữ liệu chưa đủ "
                    "nên không đưa vào so sánh.")
    assert value(facts, "ky_cuoi") == "tháng 11/2018"
    quiet = compute_facts(result(MONTH_COLUMNS, month_rows(MONTHS)), plan("trend"))
    assert fallback_text(quiet, "trend")["luu_y"] == ""


def test_fourteen_months_compare_the_last_month_with_the_same_month_a_year_before():
    values = [100.0] * 12 + [110.0, 130.0]  # 2017-01..2018-02
    facts = compute_facts(result(MONTH_COLUMNS, month_rows(values, 2017, 1)), plan("trend"))
    assert value(facts, "ky_cuoi") == "tháng 2/2018"
    assert value(facts, "ty_le_cung_ky") == 30.0 and value(facts, "tang_giam_cung_ky") == "tăng"
    short = compute_facts(result(MONTH_COLUMNS, month_rows(MONTHS)), plan("trend"))
    assert "ty_le_cung_ky" not in short.named


def test_an_average_metric_is_never_summed_or_shared():
    data = result([("nhom", "VARCHAR"), ("diem_tb", "DOUBLE")], [["A", 4.5], ["B", 4.0], ["C", 3.5], ["D", 3.0]])
    facts = compute_facts(data, plan("ranking", ["điểm trung bình"]))
    for key in ("tong", "ty_trong_1", "ty_trong_2", "ty_trong_top3", "ty_trong_con_lai", "so_muc_80"):
        assert key not in facts.named
    parts = fallback_text(facts, "ranking")
    assert parts["ket_luan"] == "A có điểm trung bình cao nhất (4,5); thấp nhất là D (3)."
    assert parts["phat_hien"] == ["Chênh lệch giữa cao nhất và thấp nhất là 1,5."] and parts["luu_y"] == ""


def test_two_rows_compare_in_the_order_given():
    data = result([("nam", "VARCHAR"), ("doanh_thu", "DOUBLE")], [["2017", 200.0], ["2018", 250.0]])
    facts = compute_facts(data, plan("comparison", ["doanh thu"]))
    assert (value(facts, "muc_1"), value(facts, "muc_2")) == ("năm 2017", "năm 2018")
    assert value(facts, "ty_le_thay_doi") == 25.0 and value(facts, "tang_giam") == "tăng"
    # T53e: no multiple below 1 (the old `lan_1_cuoi` was 0.8); the ratio 1.25 is named from the larger over the smaller
    assert value(facts, "chenh_lech") == 50 and "lan_1_cuoi" not in facts.named
    assert value(facts, "lan_lon_nho") == 1.25 and value(facts, "muc_lon") == "năm 2018"
    parts = fallback_text(facts, "comparison")
    assert parts["ket_luan"] == "Năm 2018 đạt 250, tăng 25,0% so với năm 2017 (200)."
    assert parts["phat_hien"] == ["Chênh lệch tuyệt đối là 50."]
    swapped = result([("nam", "VARCHAR"), ("doanh_thu", "DOUBLE")], [["2018", 250.0], ["2017", 200.0]])
    reversed_rows = compute_facts(swapped, plan("comparison"))
    assert value(reversed_rows, "ty_le_thay_doi") == -20.0 and value(reversed_rows, "tang_giam") == "giảm"


def test_numbers_supported_accepts_keyed_values_and_still_rejects_invented_ones():
    facts = compute_facts(result(STATUS_COLUMNS, STATUS), plan("ranking"))
    assert numbers_supported("delivered gấp 87,15 lần shipped.", facts, "")
    assert not numbers_supported("delivered gấp 91,2 lần shipped.", facts, "")
    assert not numbers_supported("delivered chiếm 85% tổng.", facts, "")


def test_single_row_keys_and_share_of_two_columns():
    data = result([("so_don_huy", "BIGINT"), ("tong_don", "BIGINT")], [[625, 99441]])
    facts = compute_facts(data, plan("single_value", ["số đơn hủy"]))
    assert value(facts, "gia_tri_so_don_huy") == 625 and value(facts, "ty_le_hai_cot") == 0.6
    plain = result([("doanh_thu", "DOUBLE"), ("loi_nhuan", "DOUBLE")], [[10.0, 4.0]])
    other = compute_facts(plain, plan("single_value"))
    assert "ty_le_hai_cot" not in other.named
    one = compute_facts(result([("tong_doanh_thu", "DOUBLE")], [[1234.5]]), plan("single_value", ["tổng doanh thu"]))
    assert fallback_text(one, "single_value")["ket_luan"] == "Tổng doanh thu: 1.234,5."


def test_ranking_with_a_limit_warns_that_shares_cover_the_listed_items_only():
    facts = compute_facts(result(STATUS_COLUMNS, STATUS), plan("ranking"))
    assert fallback_text(facts, "ranking")["luu_y"] == (
        "Tỷ trọng tính trên các mục được liệt kê, không phải toàn bộ dữ liệu.")


def test_the_fallback_prefers_the_display_name_over_the_raw_column():
    with_name = compute_facts(result(STATUS_COLUMNS, STATUS), plan("ranking", ["số đơn hàng"]))
    text = fallback_text(with_name, "list")["ket_luan"]
    assert "số đơn hàng" in text and "so_don" not in text and "so don" not in text
    without = compute_facts(result(STATUS_COLUMNS, STATUS), plan("ranking"))
    assert fallback_text(without, "list")["ket_luan"].startswith("Mục delivered dẫn đầu với 96.478, chiếm")


def test_without_keyed_facts_the_fallback_uses_the_first_lines():
    facts = compute_facts(result([("a", "VARCHAR"), ("b", "VARCHAR")], [["x", "y"], ["z", "w"]]), None)
    parts = fallback_text(facts, "other")
    assert parts == {"ket_luan": "Kết quả có 2 dòng.", "phat_hien": [], "luu_y": "", "gia_thuyet": ""}
