"""T53d: writes bench/insight/cases.yaml and the stored query results (results/<id>.json).

The SQL below is hand-written, one query per case. The results are stored so that the three insight versions
(V0, V1, V2) write their text on exactly the same rows, whatever a model would generate as SQL.

Run from the repository root (needs both databases):
    PYTHONPATH=src python bench/insight/build.py --olist <olist.duckdb> --vnstore <vnstore.duckdb>
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import yaml

HERE = Path(__file__).parent

# Same business rule as the stores' own cases: a completed invoice is `trang_thai = 'Hoàn thành'`.
DONE = "h.trang_thai = 'Hoàn thành'"

CASES: list[dict[str, str]] = [
    # ---- single_value (3)
    dict(id="in01", workspace="vnstore", shape="single_value", metric_vi="giá trị hóa đơn trung bình và trung vị",
         question="Năm 2025 một hóa đơn bán ra có giá trị trung bình và trung vị là bao nhiêu? Không tính đơn hủy.",
         sql="SELECT ROUND(AVG(khach_can_tra)::DOUBLE, 0) AS gia_tri_trung_binh, "
             "ROUND(MEDIAN(khach_can_tra)::DOUBLE, 0) AS gia_tri_trung_vi "
             "FROM hoa_don WHERE trang_thai = 'Hoàn thành' AND year(thoi_gian) = 2025"),
    dict(id="in02", workspace="vnstore", shape="single_value", metric_vi="số hóa đơn bị hủy và tổng số hóa đơn",
         question="Năm 2024 cửa hàng có bao nhiêu hóa đơn bị hủy trên tổng số hóa đơn?",
         sql="SELECT COUNT(*) FILTER (WHERE trang_thai = 'Đã hủy') AS so_hoa_don_huy, COUNT(*) AS tong_hoa_don "
             "FROM hoa_don WHERE year(thoi_gian) = 2024"),
    dict(id="in03", workspace="olist", shape="single_value",
         metric_vi="tổng thanh toán bằng thẻ tín dụng và tổng thanh toán",
         question="Tiền khách trả bằng thẻ tín dụng là bao nhiêu và so với tổng tiền thanh toán thì thế nào?",
         sql="SELECT ROUND(SUM(payment_value) FILTER (WHERE payment_type = 'credit_card')::DOUBLE, 2) "
             "AS tong_the_tin_dung, ROUND(SUM(payment_value)::DOUBLE, 2) AS tong_thanh_toan FROM order_payments"),
    # ---- ranking (6)
    dict(id="in04", workspace="olist", shape="ranking", metric_vi="doanh thu",
         question="10 danh mục hàng có doanh thu cao nhất toàn sàn là những danh mục nào?",
         sql="SELECT COALESCE(c.product_category_name_english, p.product_category_name, 'không rõ') AS danh_muc, "
             "ROUND(SUM(oi.price)::DOUBLE, 2) AS doanh_thu FROM order_items oi "
             "JOIN products p ON p.product_id = oi.product_id "
             "LEFT JOIN product_categories c ON c.product_category_name = p.product_category_name "
             "GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 10"),
    dict(id="in05", workspace="olist", shape="ranking", metric_vi="điểm đánh giá trung bình",
         question="Trong các danh mục có ít nhất 500 lượt đánh giá, 8 danh mục nào được khách chấm điểm thấp nhất?",
         sql="SELECT danh_muc, ROUND(AVG(review_score)::DOUBLE, 2) AS diem_danh_gia_tb, COUNT(*) AS so_luot "
             "FROM (SELECT DISTINCT r.review_id, r.review_score, "
             "COALESCE(c.product_category_name_english, p.product_category_name, 'không rõ') AS danh_muc "
             "FROM order_reviews r JOIN order_items oi ON oi.order_id = r.order_id "
             "JOIN products p ON p.product_id = oi.product_id "
             "LEFT JOIN product_categories c ON c.product_category_name = p.product_category_name) "
             "GROUP BY danh_muc HAVING COUNT(*) >= 500 ORDER BY 2, 1 LIMIT 8"),
    dict(id="in06", workspace="olist", shape="ranking", metric_vi="số đơn",
         question="10 thành phố có khách đặt nhiều đơn hàng nhất là những thành phố nào?",
         sql="SELECT c.customer_city AS thanh_pho, COUNT(*) AS so_don FROM orders o "
             "JOIN customers c ON c.customer_id = o.customer_id GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 10"),
    dict(id="in07", workspace="vnstore", shape="ranking", metric_vi="doanh thu",
         question="Doanh thu của từng chi nhánh là bao nhiêu, chi nhánh nào đứng đầu? Không tính đơn hủy.",
         sql="SELECT chi_nhanh, SUM(khach_can_tra) AS doanh_thu FROM hoa_don WHERE trang_thai = 'Hoàn thành' "
             "GROUP BY 1 ORDER BY 2 DESC"),
    dict(id="in08", workspace="vnstore", shape="ranking", metric_vi="doanh thu",
         question="Xếp các nhóm hàng theo doanh thu bán ra từ cao xuống thấp. Không tính đơn hủy.",
         sql="SELECT g.nhom_hang, SUM(d.thanh_tien) AS doanh_thu FROM chi_tiet_hoa_don d "
             "JOIN hoa_don h ON h.ma_hd = d.ma_hd JOIN hang_hoa g ON g.ma_hang = d.ma_hang "
             f"WHERE {DONE} GROUP BY 1 ORDER BY 2 DESC"),
    dict(id="in09", workspace="vnstore", shape="ranking", metric_vi="lợi nhuận gộp",
         question="10 mặt hàng nào mang lại lợi nhuận gộp cao nhất, tính theo giá bán trừ giá vốn? Không tính đơn hủy.",
         sql="SELECT g.ten_hang, SUM(d.so_luong * (d.don_gia - g.gia_von)) AS loi_nhuan_gop "
             "FROM chi_tiet_hoa_don d JOIN hoa_don h ON h.ma_hd = d.ma_hd JOIN hang_hoa g ON g.ma_hang = d.ma_hang "
             f"WHERE {DONE} GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 10"),
    # ---- list (5)
    dict(id="in10", workspace="olist", shape="list", metric_vi="giá trung bình mỗi món",
         question="Liệt kê 8 danh mục có giá trung bình mỗi món hàng cao nhất, chỉ xét danh mục có từ 100 món trở lên.",
         sql="SELECT COALESCE(c.product_category_name_english, p.product_category_name, 'không rõ') AS danh_muc, "
             "ROUND(AVG(oi.price)::DOUBLE, 2) AS gia_tb_mon, COUNT(*) AS so_mon FROM order_items oi "
             "JOIN products p ON p.product_id = oi.product_id "
             "LEFT JOIN product_categories c ON c.product_category_name = p.product_category_name "
             "GROUP BY 1 HAVING COUNT(*) >= 100 ORDER BY 2 DESC, 1 LIMIT 8"),
    dict(id="in11", workspace="olist", shape="list", metric_vi="số lượt đánh giá",
         question="Liệt kê từng mức điểm đánh giá và số lượt khách chấm ở mức đó.",
         sql="SELECT review_score AS diem, COUNT(*) AS so_luot FROM order_reviews GROUP BY 1 ORDER BY 1"),
    dict(id="in12", workspace="vnstore", shape="list", metric_vi="số khách hàng",
         question="Liệt kê các tỉnh thành nơi khách hàng sinh sống và số khách ở mỗi nơi.",
         sql="SELECT tinh_thanh, COUNT(*) AS so_khach FROM khach_hang GROUP BY 1 ORDER BY 2 DESC, 1"),
    dict(id="in13", workspace="vnstore", shape="list", metric_vi="tổng chi tiêu",
         question="Liệt kê 8 khách hàng đã chi nhiều tiền nhất cho cửa hàng, kèm nhóm khách. Không tính đơn hủy.",
         sql="SELECT k.ten_khach_hang, k.nhom_khach, SUM(h.khach_can_tra) AS tong_chi_tieu FROM hoa_don h "
             f"JOIN khach_hang k ON k.ma_kh = h.ma_kh WHERE {DONE} GROUP BY 1, 2 ORDER BY 3 DESC, 1 LIMIT 8"),
    dict(id="in14", workspace="vnstore", shape="list", metric_vi="giá trị hóa đơn",
         question="Liệt kê 6 hóa đơn có giá trị lớn nhất kèm kênh bán. Không tính đơn hủy.",
         sql="SELECT ma_hd, kenh_ban, khach_can_tra AS gia_tri_hoa_don FROM hoa_don WHERE trang_thai = 'Hoàn thành' "
             "ORDER BY 3 DESC, 1 LIMIT 6"),
    # ---- trend (6): in15-in17 end on the thin months of Olist (2018-09, 2018-10); in18 ends in a partial quarter
    dict(id="in15", workspace="olist", shape="trend", metric_vi="số đơn",
         question="Số đơn hàng mỗi tháng thay đổi thế nào từ đầu năm 2018?",
         sql="SELECT strftime(order_purchase_timestamp, '%Y-%m') AS thang, COUNT(*) AS so_don FROM orders "
             "WHERE order_purchase_timestamp >= TIMESTAMP '2018-01-01' GROUP BY 1 ORDER BY 1"),
    dict(id="in16", workspace="olist", shape="trend", metric_vi="doanh thu",
         question="Doanh thu từng tháng từ đầu năm 2017 đến nay biến động ra sao?",
         sql="SELECT strftime(o.order_purchase_timestamp, '%Y-%m') AS thang, "
             "ROUND(SUM(oi.price)::DOUBLE, 2) AS doanh_thu "
             "FROM orders o JOIN order_items oi ON oi.order_id = o.order_id "
             "WHERE o.order_purchase_timestamp >= TIMESTAMP '2017-01-01' GROUP BY 1 ORDER BY 1"),
    dict(id="in17", workspace="olist", shape="trend", metric_vi="giá trị trung bình mỗi đơn",
         question="Giá trị thanh toán trung bình của một đơn hàng theo từng tháng trong năm 2018 là bao nhiêu?",
         sql="SELECT thang, ROUND(AVG(tong)::DOUBLE, 2) AS gia_tri_tb_don FROM "
             "(SELECT strftime(o.order_purchase_timestamp, '%Y-%m') AS thang, o.order_id, SUM(p.payment_value) AS tong "
             "FROM orders o JOIN order_payments p ON p.order_id = o.order_id "
             "WHERE o.order_purchase_timestamp >= TIMESTAMP '2018-01-01' GROUP BY 1, 2) GROUP BY 1 ORDER BY 1"),
    dict(id="in18", workspace="vnstore", shape="trend", metric_vi="số hóa đơn",
         question="Số hóa đơn bán ra theo từng quý từ năm 2024 đến nay thế nào? Không tính đơn hủy.",
         sql="SELECT CAST(year(thoi_gian) AS VARCHAR) || '-Q' || CAST(quarter(thoi_gian) AS VARCHAR) AS quy, "
             "COUNT(*) AS so_hoa_don FROM hoa_don WHERE trang_thai = 'Hoàn thành' GROUP BY 1 ORDER BY 1"),
    dict(id="in19", workspace="vnstore", shape="trend", metric_vi="doanh thu",
         question="Doanh thu của cửa hàng từng tháng từ đầu năm 2024 đến hết tháng 10 năm 2025 diễn biến thế nào? "
                  "Không tính đơn hủy.",
         sql="SELECT strftime(thoi_gian, '%Y-%m') AS thang, SUM(khach_can_tra) AS doanh_thu FROM hoa_don "
             "WHERE trang_thai = 'Hoàn thành' GROUP BY 1 ORDER BY 1"),
    dict(id="in20", workspace="vnstore", shape="trend", metric_vi="tỷ lệ hóa đơn bị hủy",
         question="Tỷ lệ hóa đơn bị hủy theo từng tháng trong năm 2025 là bao nhiêu phần trăm?",
         sql="SELECT strftime(thoi_gian, '%Y-%m') AS thang, "
             "ROUND(100.0 * COUNT(*) FILTER (WHERE trang_thai = 'Đã hủy') / COUNT(*), 2) AS ty_le_huy "
             "FROM hoa_don WHERE year(thoi_gian) = 2025 GROUP BY 1 ORDER BY 1"),
    # ---- comparison (3)
    dict(id="in21", workspace="olist", shape="comparison", metric_vi="giá trị thanh toán trung bình mỗi đơn",
         question="So sánh giá trị thanh toán trung bình của một đơn giữa khách ở ba bang SP, RJ và MG.",
         sql="SELECT c.customer_state AS bang, ROUND(AVG(t.tong)::DOUBLE, 2) AS gia_tri_tb_don FROM "
             "(SELECT order_id, SUM(payment_value) AS tong FROM order_payments GROUP BY 1) t "
             "JOIN orders o ON o.order_id = t.order_id JOIN customers c ON c.customer_id = o.customer_id "
             "WHERE c.customer_state IN ('SP', 'RJ', 'MG') GROUP BY 1 ORDER BY 1"),
    dict(id="in22", workspace="vnstore", shape="comparison", metric_vi="doanh thu",
         question="Doanh thu mười tháng đầu năm 2025 so với mười tháng đầu năm 2024 như thế nào? Không tính đơn hủy.",
         sql="SELECT CAST(year(thoi_gian) AS VARCHAR) AS nam, SUM(khach_can_tra) AS doanh_thu FROM hoa_don "
             "WHERE trang_thai = 'Hoàn thành' AND month(thoi_gian) <= 10 GROUP BY 1 ORDER BY 1"),
    dict(id="in23", workspace="vnstore", shape="comparison", metric_vi="chi tiêu trung bình mỗi khách",
         question="Mỗi khách VIP chi trung bình bao nhiêu so với mỗi khách thành viên thường? Chỉ tính khách đã mua "
                  "và không tính đơn hủy.",
         sql="SELECT k.nhom_khach, ROUND(AVG(t.tong)::DOUBLE, 0) AS chi_tieu_tb_moi_khach FROM khach_hang k "
             "JOIN (SELECT ma_kh, SUM(khach_can_tra) AS tong FROM hoa_don "
             "WHERE trang_thai = 'Hoàn thành' AND ma_kh IS NOT NULL GROUP BY 1) t ON t.ma_kh = k.ma_kh "
             "GROUP BY 1 ORDER BY 1"),
    # ---- other (2)
    dict(id="in24", workspace="olist", shape="other", metric_vi="số đơn",
         question="Các đơn hàng phân bố thế nào theo nhóm giá trị thanh toán?",
         sql="SELECT nhom_gia_tri, COUNT(*) AS so_don FROM (SELECT order_id, CASE WHEN SUM(payment_value) < 50 "
             "THEN '1. Dưới 50' WHEN SUM(payment_value) < 100 THEN '2. Từ 50 đến dưới 100' "
             "WHEN SUM(payment_value) < 200 THEN '3. Từ 100 đến dưới 200' "
             "WHEN SUM(payment_value) < 500 THEN '4. Từ 200 đến dưới 500' ELSE '5. Từ 500 trở lên' END "
             "AS nhom_gia_tri FROM order_payments GROUP BY 1) GROUP BY 1 ORDER BY 1"),
    dict(id="in25", workspace="vnstore", shape="other", metric_vi="số hóa đơn",
         question="Hóa đơn tập trung vào những khung giờ nào trong ngày? Không tính đơn hủy.",
         sql="SELECT CASE WHEN hour(thoi_gian) < 11 THEN 'Sáng' WHEN hour(thoi_gian) < 14 THEN 'Trưa' "
             "WHEN hour(thoi_gian) < 18 THEN 'Chiều' ELSE 'Tối' END AS khung_gio, COUNT(*) AS so_hoa_don "
             "FROM hoa_don WHERE trang_thai = 'Hoàn thành' GROUP BY 1 ORDER BY 2 DESC"),
]

HEADER = (
    "# T53d: 25 kết quả truy vấn để đo chất lượng nhận xét (V0, V1, V2). SQL viết tay, kết quả lưu ở results/.\n"
    "# Sinh bởi build.py. Không lấy câu từ các bộ giữ kín; không trùng ý với bộ phát triển.\n"
)


def _json_value(value: object) -> object:
    if hasattr(value, "isoformat"):
        return value.isoformat(sep=" ") if hasattr(value, "hour") else value.isoformat()
    if hasattr(value, "as_tuple"):  # Decimal
        return float(value)
    return value


def run_case(case: dict[str, str], olist: str, vnstore: str) -> dict[str, object]:
    """Run one SQL on its database (read-only) and return the stored result."""
    import duckdb

    path = olist if case["workspace"] == "olist" else vnstore
    con = duckdb.connect(path, read_only=True)
    try:
        cursor = con.execute(case["sql"])
        columns = [item[0] for item in cursor.description]
        types = [str(item[1]) for item in cursor.description]
        rows = [[_json_value(value) for value in row] for row in cursor.fetchall()]
    finally:
        con.close()
    return {"columns": columns, "column_types": types, "rows": rows}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--olist", default=os.environ.get("VIQA_OLIST_DB", ""))
    parser.add_argument("--vnstore", default=os.environ.get("VIQA_VNSTORE_DB", ""))
    args = parser.parse_args()
    if not args.olist or not args.vnstore:
        raise SystemExit("Cần --olist và --vnstore (hoặc VIQA_OLIST_DB, VIQA_VNSTORE_DB)")
    (HERE / "results").mkdir(exist_ok=True)
    text = yaml.safe_dump({"version": 1, "cases": CASES}, allow_unicode=True, sort_keys=False, width=120)
    (HERE / "cases.yaml").write_text(HEADER + text, encoding="utf-8", newline="\r\n")
    for case in CASES:
        stored = run_case(case, args.olist, args.vnstore)
        (HERE / "results" / f"{case['id']}.json").write_text(
            json.dumps(stored, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(case["id"], case["workspace"], case["shape"], len(stored["rows"]), "dòng")


if __name__ == "__main__":
    main()
