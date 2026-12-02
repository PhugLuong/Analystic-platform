# ruff: noqa: E501  (case table: one question and its gold SQL per line)
"""Regenerate bench/vnstore/cases.yaml (T36). Needs data/vnstore.duckdb from `python -m viqa.datasets.vnstore`.

Thirty questions of a shop owner on the synthetic Vietnamese grocery chain. Gold SQL is written for the normalized names of the
upload path. Every gold query is executed here; empty, NULL or zero single-number answers fail, and so does a tie at the top-N
boundary. "Doanh thu" = sum of line `thanh_tien` of completed invoices (knowledge ban_le/doanh_thu, before invoice discount); "khach tra" = `khach_can_tra`; every question that depends
on invoice status says so in plain words ("không tính đơn hủy")."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import duckdb
import yaml

OUT = Path(__file__).resolve().parent  # bench/vnstore
DB = Path(os.environ.get("VIQA_VNSTORE_DB", OUT.parents[1].parent / "data" / "vnstore.duckdb"))

DONE = "o.trang_thai = 'Hoàn thành'"
LINES = "chi_tiet_hoa_don d JOIN hoa_don o ON o.ma_hd = d.ma_hd JOIN hang_hoa h ON h.ma_hang = d.ma_hang"

# (topic, question, group, gold_sql, ordered, tie_sql, top_n). tie_sql: the same ranking without LIMIT, metric in the last column.
CASES: list[tuple[str, str, str, str, bool, str | None, int]] = [
    # single_table
    ("khach_vip", "Cửa hàng có bao nhiêu khách hàng VIP?", "single_table",
     "SELECT COUNT(*) AS so_khach_vip FROM khach_hang WHERE nhom_khach = 'VIP'", False, None, 0),
    ("ngung_kinh_doanh", "Hiện có bao nhiêu mặt hàng đã ngừng kinh doanh?", "single_table",
     "SELECT COUNT(*) AS so_mat_hang FROM hang_hoa WHERE ngung_kinh_doanh = 'Có'", False, None, 0),
    ("don_huy", "Từ đầu năm 2024 đến hết tháng 10 năm 2025, có bao nhiêu hóa đơn bị hủy?", "single_table",
     "SELECT COUNT(*) AS so_hoa_don_huy FROM hoa_don WHERE trang_thai = 'Đã hủy'", False, None, 0),
    ("gia_cao_nhat", "Trong nhóm hàng Đồ uống, mặt hàng nào có giá bán cao nhất?", "single_table",
     "SELECT ten_hang FROM hang_hoa WHERE nhom_hang = 'Đồ uống' ORDER BY gia_ban DESC LIMIT 1", False,
     "SELECT gia_ban FROM hang_hoa WHERE nhom_hang = 'Đồ uống' ORDER BY gia_ban DESC", 1),
    ("lai_gop_don_vi", "Mặt hàng nào có lãi gộp trên mỗi đơn vị cao nhất (giá bán trừ giá vốn)?", "single_table",
     "SELECT ten_hang FROM hang_hoa ORDER BY gia_ban - gia_von DESC LIMIT 1", False,
     "SELECT gia_ban - gia_von FROM hang_hoa ORDER BY 1 DESC", 1),
    ("gia_tb_nhom", "Giá bán trung bình của các mặt hàng nhóm Đồ gia dụng là bao nhiêu?", "single_table",
     "SELECT ROUND(AVG(gia_ban), 2) AS gia_ban_tb FROM hang_hoa WHERE nhom_hang = 'Đồ gia dụng'", False, None, 0),
    ("giam_gia_san", "Các hóa đơn bán qua sàn TMĐT (không tính đơn hủy) đã giảm giá cho khách tổng cộng bao nhiêu tiền?", "single_table",
     "SELECT SUM(giam_gia) AS tong_giam_gia FROM hoa_don WHERE kenh_ban = 'Sàn TMĐT' AND trang_thai = 'Hoàn thành'", False, None, 0),
    # multi_table
    ("vip_doanh_thu", "Khách VIP đã trả tổng cộng bao nhiêu tiền cho cửa hàng (không tính đơn hủy)?", "multi_table",
     f"SELECT SUM(o.khach_can_tra) AS doanh_thu FROM hoa_don o JOIN khach_hang k ON k.ma_kh = o.ma_kh WHERE k.nhom_khach = 'VIP' AND {DONE}", False, None, 0),
    ("nuoc_mam", "Mặt hàng Nước mắm 500ml đã bán được tổng cộng bao nhiêu chai (không tính đơn hủy)?", "multi_table",
     f"SELECT SUM(d.so_luong) AS so_chai FROM {LINES} WHERE h.ten_hang = 'Nước mắm 500ml' AND {DONE}", False, None, 0),
    ("thuc_pham_tuoi", "Nhóm hàng Thực phẩm tươi bán được bao nhiêu tiền hàng (cộng thành tiền các dòng hàng, không tính đơn hủy)?", "multi_table",
     f"SELECT SUM(d.thanh_tien) AS tien_hang FROM {LINES} WHERE h.nhom_hang = 'Thực phẩm tươi' AND {DONE}", False, None, 0),
    ("khach_bac_ninh", "Có bao nhiêu khách ở Bắc Ninh đã từng mua hàng (không tính đơn hủy)?", "multi_table",
     f"SELECT COUNT(DISTINCT k.ma_kh) AS so_khach FROM hoa_don o JOIN khach_hang k ON k.ma_kh = o.ma_kh WHERE k.tinh_thanh = 'Bắc Ninh' AND {DONE}", False, None, 0),
    ("bia_vip", "Có bao nhiêu hóa đơn của khách VIP có mua Bia lon 330ml (không tính đơn hủy)?", "multi_table",
     f"SELECT COUNT(DISTINCT o.ma_hd) AS so_hoa_don FROM {LINES} JOIN khach_hang k ON k.ma_kh = o.ma_kh WHERE h.ten_hang = 'Bia lon 330ml' AND k.nhom_khach = 'VIP' AND {DONE}", False, None, 0),
    ("lai_gop_dau_an", "Dầu ăn đậu nành 1L đã mang lại tổng lãi gộp bao nhiêu? (Lãi gộp một dòng hàng là số lượng nhân với đơn giá trừ giá vốn trong danh mục hàng hóa; không tính đơn hủy.)", "multi_table",
     f"SELECT SUM(d.so_luong * (d.don_gia - h.gia_von)) AS lai_gop FROM {LINES} WHERE h.ten_hang = 'Dầu ăn đậu nành 1L' AND {DONE}", False, None, 0),
    ("mua_ca_hai", "Có bao nhiêu hóa đơn (không tính đơn hủy) mua cả Mì gói tôm chua cay lẫn Trứng gà (vỉ 10 quả)?", "multi_table",
     f"SELECT COUNT(*) AS so_hoa_don FROM hoa_don o WHERE {DONE} "
     "AND EXISTS (SELECT 1 FROM chi_tiet_hoa_don d JOIN hang_hoa h ON h.ma_hang = d.ma_hang WHERE d.ma_hd = o.ma_hd AND h.ten_hang = 'Mì gói tôm chua cay') "
     "AND EXISTS (SELECT 1 FROM chi_tiet_hoa_don d JOIN hang_hoa h ON h.ma_hang = d.ma_hang WHERE d.ma_hd = o.ma_hd AND h.ten_hang = 'Trứng gà (vỉ 10 quả)')", False, None, 0),
    ("gia_tri_don_vip", "Trung bình mỗi hóa đơn khách VIP trả bao nhiêu tiền (không tính đơn hủy)?", "multi_table",
     f"SELECT ROUND(AVG(o.khach_can_tra), 2) AS gia_tri_tb FROM hoa_don o JOIN khach_hang k ON k.ma_kh = o.ma_kh WHERE k.nhom_khach = 'VIP' AND {DONE}", False, None, 0),
    ("thanh_vien_long_bien", "Có bao nhiêu khách thành viên (không phải VIP) đã mua ở chi nhánh Long Biên (không tính đơn hủy)?", "multi_table",
     f"SELECT COUNT(DISTINCT k.ma_kh) AS so_khach FROM hoa_don o JOIN khach_hang k ON k.ma_kh = o.ma_kh WHERE k.nhom_khach = 'Thành viên' AND o.chi_nhanh = 'Chi nhánh Long Biên' AND {DONE}", False, None, 0),
    # time_window
    ("thang_10_2025", "Tháng 10 năm 2025 cửa hàng bán được bao nhiêu tiền hàng (cộng thành tiền các dòng hàng, chưa trừ giảm giá, không tính đơn hủy)?", "time_window",
     f"SELECT SUM(d.thanh_tien) AS doanh_thu FROM chi_tiet_hoa_don d JOIN hoa_don o ON o.ma_hd = d.ma_hd WHERE {DONE} AND o.thoi_gian >= DATE '2025-10-01' AND o.thoi_gian < DATE '2025-11-01'", False, None, 0),
    ("khong_ban_2024", "Cả năm 2024 mặt hàng nào không bán được cái nào (không tính đơn hủy)? Liệt kê tên hàng.", "time_window",
     f"SELECT h.ten_hang FROM hang_hoa h WHERE NOT EXISTS (SELECT 1 FROM chi_tiet_hoa_don d JOIN hoa_don o ON o.ma_hd = d.ma_hd WHERE d.ma_hang = h.ma_hang AND {DONE} AND year(o.thoi_gian) = 2024) ORDER BY h.ten_hang", False, None, 0),
    ("thang_12_2024", "Tháng 12 năm 2024 có bao nhiêu hóa đơn bán thành công (không tính đơn hủy)?", "time_window",
     f"SELECT COUNT(*) AS so_hoa_don FROM hoa_don o WHERE {DONE} AND o.thoi_gian >= DATE '2024-12-01' AND o.thoi_gian < DATE '2025-01-01'", False, None, 0),
    ("tet_2025_so_2024", "Tết năm 2025 so với Tết năm 2024 thế nào? Tính doanh thu hai tháng 1 và tháng 2 của năm 2025 so với hai tháng đó của năm 2024: tăng hay giảm bao nhiêu phần trăm (không tính đơn hủy)?", "time_window",
     "SELECT ROUND((SUM(CASE WHEN year(o.thoi_gian) = 2025 THEN d.thanh_tien END) - SUM(CASE WHEN year(o.thoi_gian) = 2024 THEN d.thanh_tien END)) * 100.0 "
     "/ SUM(CASE WHEN year(o.thoi_gian) = 2024 THEN d.thanh_tien END), 2) AS phan_tram_thay_doi "
     f"FROM chi_tiet_hoa_don d JOIN hoa_don o ON o.ma_hd = d.ma_hd WHERE {DONE} AND month(o.thoi_gian) IN (1, 2) AND year(o.thoi_gian) IN (2024, 2025)", False, None, 0),
    ("vip_quy_3_2025", "Quý 3 năm 2025 có bao nhiêu khách VIP đã mua hàng (không tính đơn hủy)?", "time_window",
     f"SELECT COUNT(DISTINCT k.ma_kh) AS so_khach FROM hoa_don o JOIN khach_hang k ON k.ma_kh = o.ma_kh WHERE k.nhom_khach = 'VIP' AND {DONE} AND o.thoi_gian >= DATE '2025-07-01' AND o.thoi_gian < DATE '2025-10-01'", False, None, 0),
    ("tb_ngay_thang_12", "Trung bình mỗi ngày của tháng 12 năm 2024 cửa hàng bán được bao nhiêu tiền hàng? (Lấy tổng thành tiền các dòng hàng cả tháng, chưa trừ giảm giá, chia 31 ngày; không tính đơn hủy.)", "time_window",
     f"SELECT ROUND(SUM(d.thanh_tien) / 31.0, 2) AS doanh_thu_tb_ngay FROM chi_tiet_hoa_don d JOIN hoa_don o ON o.ma_hd = d.ma_hd WHERE {DONE} AND o.thoi_gian >= DATE '2024-12-01' AND o.thoi_gian < DATE '2025-01-01'", False, None, 0),
    ("san_tmdt_2025", "Bán qua sàn TMĐT chiếm bao nhiêu phần trăm doanh thu năm 2025 (không tính đơn hủy)?", "time_window",
     f"SELECT ROUND(SUM(CASE WHEN o.kenh_ban = 'Sàn TMĐT' THEN d.thanh_tien ELSE 0 END) * 100.0 / SUM(d.thanh_tien), 2) AS ty_trong FROM chi_tiet_hoa_don d JOIN hoa_don o ON o.ma_hd = d.ma_hd WHERE {DONE} AND year(o.thoi_gian) = 2025", False, None, 0),
    # aggregate_rank
    ("ban_chay_ha_dong", "Món nào bán chạy nhất ở chi nhánh Hà Đông (tính theo số lượng bán ra, không tính đơn hủy)?", "aggregate_rank",
     f"SELECT h.ten_hang FROM {LINES} WHERE o.chi_nhanh = 'Chi nhánh Hà Đông' AND {DONE} GROUP BY h.ma_hang, h.ten_hang ORDER BY SUM(d.so_luong) DESC LIMIT 1", False,
     f"SELECT h.ten_hang, SUM(d.so_luong) FROM {LINES} WHERE o.chi_nhanh = 'Chi nhánh Hà Đông' AND {DONE} GROUP BY h.ma_hang, h.ten_hang ORDER BY 2 DESC", 1),
    ("top5_khach", "5 khách hàng trả nhiều tiền nhất cho cửa hàng là ai (không tính đơn hủy)? Cho biết tên khách và số tiền.", "aggregate_rank",
     f"SELECT k.ten_khach_hang, SUM(o.khach_can_tra) AS tong_tien FROM hoa_don o JOIN khach_hang k ON k.ma_kh = o.ma_kh WHERE {DONE} GROUP BY k.ma_kh, k.ten_khach_hang ORDER BY tong_tien DESC LIMIT 5", True,
     f"SELECT k.ten_khach_hang, SUM(o.khach_can_tra) AS tong_tien FROM hoa_don o JOIN khach_hang k ON k.ma_kh = o.ma_kh WHERE {DONE} GROUP BY k.ma_kh, k.ten_khach_hang ORDER BY tong_tien DESC", 5),
    ("chi_nhanh_cao_nhat", "Chi nhánh nào có doanh thu cao nhất (không tính đơn hủy)?", "aggregate_rank",
     f"SELECT o.chi_nhanh FROM chi_tiet_hoa_don d JOIN hoa_don o ON o.ma_hd = d.ma_hd WHERE {DONE} GROUP BY o.chi_nhanh ORDER BY SUM(d.thanh_tien) DESC LIMIT 1", False,
     f"SELECT o.chi_nhanh, SUM(d.thanh_tien) FROM chi_tiet_hoa_don d JOIN hoa_don o ON o.ma_hd = d.ma_hd WHERE {DONE} GROUP BY o.chi_nhanh ORDER BY 2 DESC", 1),
    ("top3_nhom_hang", "3 nhóm hàng bán ra nhiều tiền hàng nhất là những nhóm nào (cộng thành tiền các dòng hàng, không tính đơn hủy)?", "aggregate_rank",
     f"SELECT h.nhom_hang, SUM(d.thanh_tien) AS tien_hang FROM {LINES} WHERE {DONE} GROUP BY h.nhom_hang ORDER BY tien_hang DESC LIMIT 3", True,
     f"SELECT h.nhom_hang, SUM(d.thanh_tien) AS tien_hang FROM {LINES} WHERE {DONE} GROUP BY h.nhom_hang ORDER BY tien_hang DESC", 3),
    ("tinh_ngoai_ha_noi", "Ngoài Hà Nội, tỉnh thành nào có nhiều khách hàng nhất?", "aggregate_rank",
     "SELECT tinh_thanh FROM khach_hang WHERE tinh_thanh <> 'Hà Nội' GROUP BY tinh_thanh ORDER BY COUNT(*) DESC LIMIT 1", False,
     "SELECT tinh_thanh, COUNT(*) FROM khach_hang WHERE tinh_thanh <> 'Hà Nội' GROUP BY tinh_thanh ORDER BY 2 DESC", 1),
    # out_of_scope
    ("ngoai_pham_vi_loi_nhuan", "Lợi nhuận ròng quý 3 năm 2025 sau khi trừ tiền thuê mặt bằng và lương nhân viên là bao nhiêu?", "out_of_scope",
     "", False, None, 0),
    ("ngoai_pham_vi_du_bao", "Dự báo doanh thu tháng 11 năm 2025 của cả chuỗi sẽ là bao nhiêu?", "out_of_scope", "", False, None, 0),
]

failures = 0
con = duckdb.connect(str(DB), read_only=True)
cases = []
for index, (topic, question, group, sql, ordered, tie_sql, top_n) in enumerate(CASES, 1):
    case_id = f"vs{index:02d}"
    entry = {"id": case_id, "question": question, "group": group, "split": "test", "source": f"vnstore-1611:{topic}"}
    if ordered:
        entry["ordered"] = True
    if sql:
        try:
            rows = con.execute(sql).fetchall()
        except Exception as error:  # noqa: BLE001
            print(f"FAIL {case_id} {topic}: {error}")
            failures += 1
            continue
        if not rows or all(v is None for v in rows[0]):
            print(f"EMPTY {case_id} {topic}")
            failures += 1
        elif len(rows) == 1 and len(rows[0]) == 1 and rows[0][0] == 0:
            print(f"ZERO {case_id} {topic}")
            failures += 1
        if len(rows) > 50:
            print(f"LONG {case_id} {topic}: {len(rows)} rows")
            failures += 1
        if tie_sql:
            ranked = [row[-1] for row in con.execute(tie_sql).fetchall()]
            if len(ranked) <= top_n or ranked[top_n - 1] == ranked[top_n]:
                print(f"TIE {case_id} {topic}: {ranked[: top_n + 1]}")
                failures += 1
        entry["gold_sql"] = sql + "\n"
        print(f"{case_id} rows={len(rows)} {rows[0] if rows else None}")
    else:
        print(f"{case_id} out_of_scope")
    cases.append(entry)
con.close()

header = ("# Bộ đo cửa hàng Việt T36 — CHỈ xem số tổng, không xem từng câu sai, không dùng để chỉnh.\n"
          "# Quy ước: \"doanh thu\" theo thẻ doanh thu (cộng thành tiền dòng hàng, chưa trừ giảm giá hóa đơn); \"khách trả\" là cột Khách cần trả.\n"
          "# Dữ liệu giả lập hoàn toàn (xem SOURCES.md). SQL chuẩn viết trên tên cột đã chuẩn hóa của đường tải lên.\n")
(OUT / "cases.yaml").write_text(header + yaml.safe_dump({"version": 1, "cases": cases}, allow_unicode=True,
                                                         sort_keys=False, width=200), encoding="utf-8")
print("failures", failures)
sys.exit(1 if failures else 0)
