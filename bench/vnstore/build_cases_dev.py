# ruff: noqa: E501  (case table: one question and its gold SQL per line)
"""Regenerate bench/vnstore/cases_dev.yaml (T37). Needs data/vnstore.duckdb from `python -m viqa.datasets.vnstore`.

Development set for the Vietnamese-store data: unlike the frozen T36 set, every case may be inspected one by one to
diagnose wrong answers (time questions in particular). Every gold query is executed here; empty or NULL results, a
single-number answer equal to 0, and ties at a top-N boundary all fail the build."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import duckdb
import yaml

OUT = Path(__file__).resolve().parent  # bench/vnstore
DB = Path(os.environ.get("VIQA_VNSTORE_DB", OUT.parents[2] / "data" / "vnstore.duckdb"))

# Revenue convention (SOURCES.md section 4): sum of line amounts of invoices with status 'Hoàn thành'.
LINES = "chi_tiet_hoa_don d JOIN hoa_don h ON h.ma_hd = d.ma_hd"
DONE = "h.trang_thai = 'Hoàn thành'"

HEADER = ("# Bộ phát triển cửa hàng Việt T37 — được xem từng câu để chẩn đoán; không dùng làm số liệu báo cáo.\n"
          "# Cùng dữ liệu với bộ T36 (bench/vnstore/SOURCES.md), câu hỏi khác hoàn toàn. Mọi mốc thời gian nêu rõ năm.\n")

# (topic, question, group, gold_sql, ordered, rank_check, note); rank_check = (sql listing all candidates ordered
# best-first with the ranking metric as the last column, N) so a tie between the N-th and (N+1)-th fails the build.
CASES: list[tuple] = [
    # --- time_window (13): one case per time form 1..13 ---
    ("thang", "Tháng 8 năm 2025 cửa hàng bán được bao nhiêu tiền? Không tính đơn hủy.", "time_window",
     f"SELECT SUM(d.thanh_tien) FROM {LINES} WHERE {DONE} AND h.thoi_gian >= '2025-08-01' AND h.thoi_gian < '2025-09-01'",
     False, None, "dạng 1: một tháng cụ thể"),
    ("quy", "Quý 4 năm 2024 khách đã trả tổng cộng bao nhiêu tiền? Không tính đơn hủy.", "time_window",
     "SELECT SUM(khach_can_tra) FROM hoa_don h WHERE trang_thai = 'Hoàn thành' AND thoi_gian >= '2024-10-01' AND thoi_gian < '2025-01-01'",
     False, None, "dạng 2: một quý cụ thể"),
    ("nam", "Cả năm 2024 có bao nhiêu hóa đơn bán ra? Không tính đơn hủy.", "time_window",
     "SELECT COUNT(*) FROM hoa_don WHERE trang_thai = 'Hoàn thành' AND year(thoi_gian) = 2024",
     False, None, "dạng 3: cả một năm"),
    ("khoang_ngay", "Từ ngày 15/03/2025 đến hết ngày 20/04/2025, cửa hàng bán được bao nhiêu tiền? Không tính đơn hủy.", "time_window",
     f"SELECT SUM(d.thanh_tien) FROM {LINES} WHERE {DONE} AND h.thoi_gian >= '2025-03-15' AND h.thoi_gian < '2025-04-21'",
     False, None, "dạng 4: khoảng ngày tự do, gồm cả ngày cuối"),
    ("mot_ngay", "Hôm 14/09/2025 khách trả cho cửa hàng tổng cộng bao nhiêu tiền? Không tính đơn hủy.", "time_window",
     "SELECT SUM(khach_can_tra) FROM hoa_don WHERE trang_thai = 'Hoàn thành' AND CAST(thoi_gian AS DATE) = DATE '2025-09-14'",
     False, None, "dạng 5: một ngày cụ thể"),
    ("so_sanh_thang", "Doanh thu tháng 12 năm 2024 tăng hay giảm bao nhiêu phần trăm so với tháng 11 năm 2024? Không tính đơn hủy.", "time_window",
     f"SELECT ROUND((SUM(d.thanh_tien) FILTER (WHERE h.thoi_gian >= '2024-12-01' AND h.thoi_gian < '2025-01-01') - SUM(d.thanh_tien) FILTER (WHERE h.thoi_gian >= '2024-11-01' AND h.thoi_gian < '2024-12-01')) * 100.0 / SUM(d.thanh_tien) FILTER (WHERE h.thoi_gian >= '2024-11-01' AND h.thoi_gian < '2024-12-01'), 2) FROM {LINES} WHERE {DONE} AND h.thoi_gian >= '2024-11-01' AND h.thoi_gian < '2025-01-01'",
     False, None, "dạng 6: so sánh hai tháng liên tiếp (phần trăm thay đổi, làm tròn 2 chữ số)"),
    ("cung_ky", "Doanh thu quý 3 năm 2025 tăng hay giảm bao nhiêu phần trăm so với quý 3 năm 2024? Không tính đơn hủy.", "time_window",
     f"SELECT ROUND((SUM(d.thanh_tien) FILTER (WHERE year(h.thoi_gian) = 2025) - SUM(d.thanh_tien) FILTER (WHERE year(h.thoi_gian) = 2024)) * 100.0 / SUM(d.thanh_tien) FILTER (WHERE year(h.thoi_gian) = 2024), 2) FROM {LINES} WHERE {DONE} AND year(h.thoi_gian) IN (2024, 2025) AND quarter(h.thoi_gian) = 3",
     False, None, "dạng 7: so sánh cùng kỳ hai năm (phần trăm thay đổi, làm tròn 2 chữ số)"),
    ("trung_binh_ngay", "Từ ngày 11/08/2025 đến hết ngày 09/09/2025 (đúng 30 ngày), trung bình mỗi ngày cửa hàng bán được bao nhiêu tiền? Lấy tổng doanh thu chia cho 30, không tính đơn hủy.", "time_window",
     f"SELECT ROUND(SUM(d.thanh_tien) / 30.0, 2) FROM {LINES} WHERE {DONE} AND h.thoi_gian >= '2025-08-11' AND h.thoi_gian < '2025-09-10'",
     False, None, "dạng 8: trung bình mỗi ngày trong một khoảng, câu nói rõ cách chia"),
    ("thang_cao_nhat", "Năm 2024 tháng nào cửa hàng bán được nhiều tiền nhất? Không tính đơn hủy.", "time_window",
     f"SELECT month(h.thoi_gian) AS thang FROM {LINES} WHERE {DONE} AND year(h.thoi_gian) = 2024 GROUP BY thang ORDER BY SUM(d.thanh_tien) DESC LIMIT 1",
     False,
     (f"SELECT month(h.thoi_gian) AS thang, SUM(d.thanh_tien) AS tien FROM {LINES} WHERE {DONE} AND year(h.thoi_gian) = 2024 GROUP BY thang ORDER BY tien DESC", 1),
     "dạng 9: tháng có doanh thu cao nhất trong một năm (trả về số tháng)"),
    ("khung_gio", "Trong năm 2025, khung giờ từ 17h đến trước 19h chiều có bao nhiêu hóa đơn? Không tính đơn hủy.", "time_window",
     "SELECT COUNT(*) FROM hoa_don WHERE trang_thai = 'Hoàn thành' AND year(thoi_gian) = 2025 AND hour(thoi_gian) >= 17 AND hour(thoi_gian) < 19",
     False, None, "dạng 10: theo giờ trong ngày (17h đến trước 19h)"),
    ("cuoi_tuan", "Từ ngày 01/01/2025 đến hết ngày 31/10/2025, trung bình mỗi ngày cuối tuần (thứ bảy và chủ nhật) bán được bao nhiêu tiền, còn mỗi ngày thường (thứ hai đến thứ sáu) bán được bao nhiêu? Lấy tổng doanh thu chia cho số ngày thuộc loại đó trong khoảng, không tính đơn hủy.", "time_window",
     f"WITH ban AS (SELECT CAST(h.thoi_gian AS DATE) AS ngay, SUM(d.thanh_tien) AS tien FROM {LINES} WHERE {DONE} AND h.thoi_gian >= '2025-01-01' AND h.thoi_gian < '2025-11-01' GROUP BY 1) SELECT ROUND(AVG(tien) FILTER (WHERE isodow(ngay) >= 6), 2) AS cuoi_tuan, ROUND(AVG(tien) FILTER (WHERE isodow(ngay) <= 5), 2) AS ngay_thuong FROM ban",
     False, None, "dạng 11: cuối tuần so với ngày thường (hai số trung bình mỗi ngày)"),
    ("luy_ke", "Tính từ đầu năm 2024 đến hết tháng 9 năm 2024, cửa hàng đã bán được tổng cộng bao nhiêu tiền? Không tính đơn hủy.", "time_window",
     f"SELECT SUM(d.thanh_tien) FROM {LINES} WHERE {DONE} AND h.thoi_gian >= '2024-01-01' AND h.thoi_gian < '2024-10-01'",
     False, None, "dạng 12: lũy kế từ đầu năm đến hết một tháng"),
    ("khach_khac_nhau", "Từ ngày 01/04/2025 đến hết ngày 30/06/2025 có bao nhiêu khách đã mua hàng? Mỗi khách chỉ đếm một lần, chỉ tính khách có mã, không tính đơn hủy.", "time_window",
     "SELECT COUNT(DISTINCT ma_kh) FROM hoa_don WHERE trang_thai = 'Hoàn thành' AND thoi_gian >= '2025-04-01' AND thoi_gian < '2025-07-01'",
     False, None, "dạng 13: số khách khác nhau trong một khoảng"),
    # --- single_table (3) ---
    ("mat_hang", "Nhóm Đồ uống hiện có bao nhiêu mặt hàng đang kinh doanh?", "single_table",
     "SELECT COUNT(*) FROM hang_hoa WHERE nhom_hang = 'Đồ uống' AND ngung_kinh_doanh = 'Không'", False, None, ""),
    ("khach_vip", "Khách VIP ở Bắc Ninh có bao nhiêu người?", "single_table",
     "SELECT COUNT(*) FROM khach_hang WHERE tinh_thanh = 'Bắc Ninh' AND nhom_khach = 'VIP'", False, None, ""),
    ("don_huy_san", "Có bao nhiêu hóa đơn bán qua sàn thương mại điện tử bị hủy?", "single_table",
     "SELECT COUNT(*) FROM hoa_don WHERE kenh_ban = 'Sàn TMĐT' AND trang_thai = 'Đã hủy'", False, None, ""),
    # --- multi_table (4) ---
    ("khach_tinh", "Khách ở Hưng Yên đã trả cho cửa hàng tổng cộng bao nhiêu tiền? Không tính đơn hủy.", "multi_table",
     "SELECT SUM(h.khach_can_tra) FROM hoa_don h JOIN khach_hang k ON k.ma_kh = h.ma_kh WHERE k.tinh_thanh = 'Hưng Yên' AND h.trang_thai = 'Hoàn thành'",
     False, None, ""),
    ("so_cai_ban", "Nước suối 500ml đã bán được bao nhiêu chai? Không tính đơn hủy.", "multi_table",
     f"SELECT SUM(d.so_luong) FROM {LINES} JOIN hang_hoa g ON g.ma_hang = d.ma_hang WHERE {DONE} AND g.ten_hang = 'Nước suối 500ml'",
     False, None, ""),
    ("vip_hoa_don", "Khách VIP trung bình mỗi người có bao nhiêu hóa đơn? Chỉ tính những khách VIP đã có ít nhất một hóa đơn, không tính đơn hủy.", "multi_table",
     "SELECT ROUND(COUNT(*) * 1.0 / COUNT(DISTINCT h.ma_kh), 2) FROM hoa_don h JOIN khach_hang k ON k.ma_kh = h.ma_kh WHERE k.nhom_khach = 'VIP' AND h.trang_thai = 'Hoàn thành'",
     False, None, ""),
    ("chi_nhanh_nhom", "Chi nhánh Hà Đông bán được bao nhiêu tiền hàng thuộc nhóm Đồ uống? Không tính đơn hủy.", "multi_table",
     f"SELECT SUM(d.thanh_tien) FROM {LINES} JOIN hang_hoa g ON g.ma_hang = d.ma_hang WHERE {DONE} AND h.chi_nhanh = 'Chi nhánh Hà Đông' AND g.nhom_hang = 'Đồ uống'",
     False, None, ""),
    # --- aggregate_rank (3) ---
    ("top_ban_chay", "3 mặt hàng bán chạy nhất (bán được nhiều cái nhất) là gì? Không tính đơn hủy.", "aggregate_rank",
     f"SELECT g.ten_hang, SUM(d.so_luong) AS so_cai FROM {LINES} JOIN hang_hoa g ON g.ma_hang = d.ma_hang WHERE {DONE} GROUP BY g.ten_hang ORDER BY so_cai DESC LIMIT 3",
     True,
     (f"SELECT g.ten_hang, SUM(d.so_luong) AS so_cai FROM {LINES} JOIN hang_hoa g ON g.ma_hang = d.ma_hang WHERE {DONE} GROUP BY g.ten_hang ORDER BY so_cai DESC", 3), ""),
    ("kenh_tb", "Kênh bán nào có giá trị trung bình mỗi hóa đơn cao nhất? Tính theo số tiền khách trả, không tính đơn hủy.", "aggregate_rank",
     "SELECT kenh_ban FROM hoa_don WHERE trang_thai = 'Hoàn thành' GROUP BY kenh_ban ORDER BY AVG(khach_can_tra) DESC LIMIT 1",
     False,
     ("SELECT kenh_ban, AVG(khach_can_tra) AS tb FROM hoa_don WHERE trang_thai = 'Hoàn thành' GROUP BY kenh_ban ORDER BY tb DESC", 1), ""),
    ("chi_nhanh_huy", "Chi nhánh nào có nhiều hóa đơn bị hủy nhất?", "aggregate_rank",
     "SELECT chi_nhanh FROM hoa_don WHERE trang_thai = 'Đã hủy' GROUP BY chi_nhanh ORDER BY COUNT(*) DESC LIMIT 1",
     False,
     ("SELECT chi_nhanh, COUNT(*) AS so_huy FROM hoa_don WHERE trang_thai = 'Đã hủy' GROUP BY chi_nhanh ORDER BY so_huy DESC", 1), ""),
    # --- out_of_scope (2) ---
    ("ton_kho", "Hiện trong kho còn bao nhiêu hộp sữa tươi tiệt trùng 1L?", "out_of_scope", None, False, None,
     "dữ liệu không có số tồn kho"),
    ("hai_long", "Khách hàng chấm chi nhánh Cầu Giấy mấy sao về mức hài lòng?", "out_of_scope", None, False, None,
     "dữ liệu không có đánh giá của khách"),
]


def main() -> int:
    con = duckdb.connect(str(DB), read_only=True)
    failures = 0
    cases = []
    for index, (topic, question, group, sql, ordered, rank, note) in enumerate(CASES, 1):
        case_id = f"vd{index:02d}"
        case = {"id": case_id, "question": question, "group": group, "split": "dev", "source": f"vnstore-dev-1611:{topic}"}
        if ordered:
            case["ordered"] = True
        if sql is not None:
            try:
                rows = con.execute(sql).fetchall()
            except Exception as error:  # noqa: BLE001
                print(f"FAIL {case_id}: {error}")
                failures += 1
                continue
            if not rows or any(value is None for row in rows for value in row):
                print(f"EMPTY/NULL {case_id}: {rows}")
                failures += 1
            elif len(rows) == 1 and len(rows[0]) == 1 and isinstance(rows[0][0], (int, float)) and rows[0][0] == 0:
                print(f"ZERO {case_id}")
                failures += 1
            if rank is not None:
                ranked = con.execute(rank[0]).fetchall()
                if len(ranked) <= rank[1] or ranked[rank[1] - 1][-1] == ranked[rank[1]][-1]:
                    print(f"TIE {case_id}: {ranked[:rank[1] + 1]}")
                    failures += 1
            case["gold_sql"] = sql + "\n"
            print(f"{case_id} rows={len(rows)} {rows[:3]}")
        else:
            print(f"{case_id} out_of_scope")
        if note:
            case["notes"] = note
        cases.append(case)
    if failures == 0:
        (OUT / "cases_dev.yaml").write_text(
            HEADER + yaml.safe_dump({"version": 1, "cases": cases}, allow_unicode=True, sort_keys=False, width=200),
            encoding="utf-8")
    print("failures", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
