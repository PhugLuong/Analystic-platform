# ruff: noqa: E501  (case table: one question and its gold SQL per line)
"""Regenerate bench/vnstore/cases_holdout4.yaml (T59d): the fourth frozen held-out set for the synthetic Vietnamese shop (15 questions).

The questions were written from the schema, the manifest and the built-in metric definitions only, without looking at any
measurement or at any gold query of the other case files. The set is for a single overall number at the end of the project and is
never used to tune the system. Needs data/vnstore.duckdb (override with VIQA_VNSTORE_DB).

Conventions (same as bench/vnstore/build_cases.py): "doanh thu" / "tiền hàng" = sum of line `thanh_tien` of completed invoices
(knowledge ban_le/doanh_thu, before invoice discount); "khách trả" = `khach_can_tra`; every question that depends on invoice status
says so in plain words ("không tính đơn hủy"). Every gold query is executed here. Checks: no error, no empty result, no NULL, no 0 in
a one-number result, not more than 50 rows, and for every top-N question the N-th and (N+1)-th metric values differ."""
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
OD = "chi_tiet_hoa_don d JOIN hoa_don o ON o.ma_hd = d.ma_hd"

# (topic, question, group, gold_sql, ordered, tie_sql, top_n). tie_sql: the same ranking without LIMIT, metric in the last column.
CASES: list[tuple[str, str, str, str, bool, str | None, int]] = [
    # single_table (3)
    ("sua_gia_cao", "Nhóm Sữa và chế phẩm có bao nhiêu mặt hàng giá bán từ 50.000 đồng trở lên?", "single_table",
     "SELECT COUNT(*) AS so_mat_hang FROM hang_hoa WHERE nhom_hang = 'Sữa và chế phẩm' AND gia_ban >= 50000", False, None, 0),
    ("khach_moi_2025", "Trong năm 2025 cửa hàng đã thêm được bao nhiêu khách hàng mới vào danh sách?", "single_table",
     "SELECT COUNT(*) AS so_khach FROM khach_hang WHERE year(ngay_tao) = 2025", False, None, 0),
    ("giao_hang_co_giam", "Có bao nhiêu hóa đơn kênh Giao hàng được giảm giá cho khách? Không tính đơn hủy.", "single_table",
     "SELECT COUNT(*) AS so_hoa_don FROM hoa_don WHERE kenh_ban = 'Giao hàng' AND giam_gia > 0 AND trang_thai = 'Hoàn thành'", False, None, 0),
    # multi_table (5)
    ("gao_cau_giay", "Chi nhánh Cầu Giấy đã bán ra bao nhiêu đơn vị Gạo thơm túi 5kg? Không tính đơn hủy.", "multi_table",
     f"SELECT SUM(d.so_luong) AS so_luong FROM {LINES} WHERE h.ten_hang = 'Gạo thơm túi 5kg' AND o.chi_nhanh = 'Chi nhánh Cầu Giấy' AND {DONE}", False, None, 0),
    ("hoa_don_hai_phong", "Khách ở Hải Phòng có tất cả bao nhiêu hóa đơn mua hàng (không tính đơn hủy)?", "multi_table",
     f"SELECT COUNT(*) AS so_hoa_don FROM hoa_don o JOIN khach_hang k ON k.ma_kh = o.ma_kh WHERE k.tinh_thanh = 'Hải Phòng' AND {DONE}", False, None, 0),
    ("cham_soc_ca_nhan_giao_hang", "Trong các hóa đơn kênh Giao hàng (không tính đơn hủy), nhóm Chăm sóc cá nhân chiếm bao nhiêu phần trăm tiền hàng? Tiền hàng là cộng thành tiền các dòng hàng.", "multi_table",
     f"SELECT SUM(CASE WHEN h.nhom_hang = 'Chăm sóc cá nhân' THEN d.thanh_tien ELSE 0 END) * 100.0 / SUM(d.thanh_tien) AS ty_trong FROM {LINES} WHERE o.kenh_ban = 'Giao hàng' AND {DONE}", False, None, 0),
    ("ngung_van_ban_2025", "Có bao nhiêu mặt hàng đã ngừng kinh doanh nhưng năm 2025 vẫn còn bán được? Không tính đơn hủy.", "multi_table",
     f"SELECT COUNT(DISTINCT h.ma_hang) AS so_mat_hang FROM {LINES} WHERE h.ngung_kinh_doanh = 'Có' AND {DONE} AND year(o.thoi_gian) = 2025", False, None, 0),
    ("vip_chua_mua", "Có bao nhiêu khách VIP chưa mua hàng lần nào? Không tính đơn hủy.", "multi_table",
     "SELECT COUNT(*) AS so_khach FROM khach_hang k WHERE k.nhom_khach = 'VIP' AND NOT EXISTS (SELECT 1 FROM hoa_don o WHERE o.ma_kh = k.ma_kh AND o.trang_thai = 'Hoàn thành')", False, None, 0),
    # time_window (3)
    ("long_bien_t11_2024", "Tháng 11 năm 2024 chi nhánh Long Biên xuất được bao nhiêu hóa đơn (không tính đơn hủy)?", "time_window",
     f"SELECT COUNT(*) AS so_hoa_don FROM hoa_don o WHERE o.chi_nhanh = 'Chi nhánh Long Biên' AND {DONE} AND o.thoi_gian >= DATE '2024-11-01' AND o.thoi_gian < DATE '2024-12-01'", False, None, 0),
    ("doanh_thu_quy_2_2025", "Ba tháng của quý 2 năm 2025, mỗi tháng cửa hàng bán được bao nhiêu tiền hàng (cộng thành tiền các dòng hàng, chưa trừ giảm giá, không tính đơn hủy)?", "time_window",
     f"SELECT month(o.thoi_gian) AS thang, SUM(d.thanh_tien) AS doanh_thu FROM {OD} WHERE {DONE} AND o.thoi_gian >= DATE '2025-04-01' AND o.thoi_gian < DATE '2025-07-01' GROUP BY thang ORDER BY thang", False, None, 0),
    ("san_tmdt_theo_thang_2025", "Từ tháng 1 đến hết tháng 10 năm 2025, mỗi tháng có bao nhiêu hóa đơn bán qua sàn TMĐT? Không tính đơn hủy.", "time_window",
     f"SELECT month(o.thoi_gian) AS thang, COUNT(*) AS so_hoa_don FROM hoa_don o WHERE o.kenh_ban = 'Sàn TMĐT' AND {DONE} AND year(o.thoi_gian) = 2025 GROUP BY thang ORDER BY thang", False, None, 0),
    # aggregate_rank (3)
    ("top3_mat_hang_2025", "Trong năm 2025, 3 mặt hàng nào bán ra nhiều tiền hàng nhất (cộng thành tiền các dòng hàng, không tính đơn hủy)?", "aggregate_rank",
     f"SELECT h.ten_hang, SUM(d.thanh_tien) AS tien_hang FROM {LINES} WHERE {DONE} AND year(o.thoi_gian) = 2025 GROUP BY h.ma_hang, h.ten_hang ORDER BY tien_hang DESC LIMIT 3", True,
     f"SELECT h.ten_hang, SUM(d.thanh_tien) AS tien_hang FROM {LINES} WHERE {DONE} AND year(o.thoi_gian) = 2025 GROUP BY h.ma_hang, h.ten_hang ORDER BY tien_hang DESC", 3),
    ("chi_nhanh_ty_le_huy", "Chi nhánh nào có tỷ lệ hóa đơn bị hủy cao nhất?", "aggregate_rank",
     "SELECT chi_nhanh FROM hoa_don GROUP BY chi_nhanh ORDER BY COUNT(*) FILTER (WHERE trang_thai = 'Đã hủy') * 1.0 / COUNT(*) DESC LIMIT 1", False,
     "SELECT chi_nhanh, COUNT(*) FILTER (WHERE trang_thai = 'Đã hủy') * 1.0 / COUNT(*) FROM hoa_don GROUP BY chi_nhanh ORDER BY 2 DESC", 1),
    ("do_uong_ban_chay", "Trong nhóm Đồ uống, 3 mặt hàng nào bán được nhiều nhất tính theo số lượng (không tính đơn hủy)?", "aggregate_rank",
     f"SELECT h.ten_hang, SUM(d.so_luong) AS so_luong FROM {LINES} WHERE h.nhom_hang = 'Đồ uống' AND {DONE} GROUP BY h.ma_hang, h.ten_hang ORDER BY so_luong DESC LIMIT 3", True,
     f"SELECT h.ten_hang, SUM(d.so_luong) AS so_luong FROM {LINES} WHERE h.nhom_hang = 'Đồ uống' AND {DONE} GROUP BY h.ma_hang, h.ten_hang ORDER BY so_luong DESC", 3),
    # out_of_scope (1)
    ("ngoai_pham_vi_thu_ngan", "Nhân viên thu ngân nào có doanh số cao nhất trong tháng 9 năm 2025?", "out_of_scope", "", False, None, 0),
]

failures = 0
con = duckdb.connect(str(DB), read_only=True)
cases = []
for index, (topic, question, group, sql, ordered, tie_sql, top_n) in enumerate(CASES, 1):
    case_id = f"v4_{index:02d}"
    entry = {"id": case_id, "question": question, "group": group, "split": "test", "source": f"vnstore-2111:{topic}"}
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
        elif any(v is None for row in rows for v in row):
            print(f"NULL {case_id} {topic}: {rows[:3]}")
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
        print(f"{case_id} {group} rows={len(rows)} {rows[:4]}")
    else:
        print(f"{case_id} out_of_scope")
    cases.append(entry)
con.close()

EXPECT = {"single_table": 3, "multi_table": 5, "time_window": 3, "aggregate_rank": 3, "out_of_scope": 1}
counts = {group: sum(1 for c in cases if c["group"] == group) for group in EXPECT}
if counts != EXPECT:
    print("group counts", counts, "expected", EXPECT)
    failures += 1

header = ("# Bộ giữ kín vòng 4 T59d (cửa hàng Việt) — CHỈ xem số tổng, không xem từng câu sai, không dùng để chỉnh; dành cho phép đo cuối của đồ án.\n"
          "# Quy ước: \"doanh thu\" theo thẻ doanh thu (cộng thành tiền dòng hàng, chưa trừ giảm giá hóa đơn); \"khách trả\" là cột Khách cần trả.\n"
          "# Dữ liệu giả lập hoàn toàn (xem SOURCES.md). SQL chuẩn viết trên tên cột đã chuẩn hóa của đường tải lên.\n")
(OUT / "cases_holdout4.yaml").write_text(header + yaml.safe_dump({"version": 1, "cases": cases}, allow_unicode=True,
                                                                 sort_keys=False, width=200), encoding="utf-8")
print("failures", failures)
sys.exit(1 if failures else 0)
