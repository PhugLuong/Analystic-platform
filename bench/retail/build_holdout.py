# ruff: noqa: E501  (case table: one question and its gold SQL per line)
"""Regenerate bench/retail/cases_holdout.yaml (T30): the frozen held-out set for Olist.

The questions were written from the schema, the 16 conventions of bench/retail/manifest.yaml and the built-in
metric definitions only, without looking at any measurement. The set is used for a single overall number and is
never used to tune the system. Needs data/olist.duckdb (override with VIQA_OLIST_DB).

Every gold query is executed here. Checks: no error, no empty result, no NULL, no 0 in a one-row result,
and, for every top-N question, the N-th and (N+1)-th metric values differ (no tie at the boundary)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import duckdb
import yaml

OUT = Path(__file__).resolve().parent  # bench/retail
DB = Path(os.environ.get("VIQA_OLIST_DB", OUT.parents[2] / "data" / "olist.duckdb"))

# Reusable fragments (the conventions of the manifest: delivered orders for sales metrics, unique buyer id, English category names).
DELIVERED = "o.order_status = 'delivered'"
OI_O = "order_items oi JOIN orders o ON o.order_id = oi.order_id"
OI_CAT = ("JOIN products p ON p.product_id = oi.product_id "
          "JOIN product_categories pc ON pc.product_category_name = p.product_category_name")
LATE = "o.order_delivered_customer_date > o.order_estimated_delivery_date"
HAS_DATE = "o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL"

# (group, topic, question, gold_sql, extra) where extra may hold ordered=True and tie_sql (metric values, best first, N+1 rows).
CASES = [
    # ---------------------------------------------------------------- single_table (8)
    ("single_table", "anh-san-pham", "Có bao nhiêu sản phẩm có từ 5 ảnh trở lên?",
     "SELECT COUNT(*) FROM products WHERE product_photos_qty >= 5", {}),
    ("single_table", "tra-gop-dai-han", "Có bao nhiêu lượt thanh toán trả góp từ 10 kỳ trở lên?",
     "SELECT COUNT(*) FROM order_payments WHERE payment_installments >= 10", {}),
    ("single_table", "mon-hang-gia-cao", "Tính trên mọi đơn hàng, có bao nhiêu món hàng có giá từ 1.000 BRL trở lên?",
     "SELECT COUNT(*) FROM order_items WHERE price >= 1000", {}),
    ("single_table", "giao-tre-nhieu-ngay", "Có bao nhiêu đơn đã giao bị trễ từ 7 ngày trở lên so với ngày dự kiến?",
     "SELECT COUNT(*) FROM orders o WHERE o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL "
     "AND date_diff('day', o.order_estimated_delivery_date, o.order_delivered_customer_date) >= 7", {}),
    ("single_table", "thanh-pho-mot-nguoi-ban", "Có bao nhiêu thành phố chỉ có đúng một người bán?",
     "SELECT COUNT(*) FROM (SELECT seller_city FROM sellers GROUP BY seller_city HAVING COUNT(*) = 1)", {}),
    ("single_table", "bang-dong-khach", "Có bao nhiêu bang có ít nhất 1.000 khách hàng?",
     "SELECT COUNT(*) FROM (SELECT customer_state FROM customers GROUP BY customer_state HAVING COUNT(DISTINCT customer_unique_id) >= 1000)", {}),
    ("single_table", "ky-tra-gop-the", "Trung bình mỗi lượt thanh toán bằng thẻ tín dụng được trả góp bao nhiêu kỳ?",
     "SELECT AVG(payment_installments) FROM order_payments WHERE payment_type = 'credit_card'", {}),
    ("single_table", "the-tich-san-pham", "Sản phẩm to nhất (dài nhân rộng nhân cao) có thể tích bao nhiêu cm khối?",
     "SELECT MAX(product_length_cm * product_width_cm * product_height_cm) FROM products", {}),
    # ---------------------------------------------------------------- multi_table (12)
    ("multi_table", "gia-ban-nguoi-ban-mg", "Giá bán trung bình của một món hàng do người bán ở bang MG bán ra là bao nhiêu?",
     f"SELECT AVG(oi.price) FROM {OI_O} JOIN sellers s ON s.seller_id = oi.seller_id WHERE {DELIVERED} AND s.seller_state = 'MG'", {}),
    ("multi_table", "doanh-thu-hang-nang", "Doanh thu từ các sản phẩm nặng trên 5 kg là bao nhiêu?",
     f"SELECT SUM(oi.price) FROM {OI_O} JOIN products p ON p.product_id = oi.product_id WHERE {DELIVERED} AND p.product_weight_g > 5000", {}),
    ("multi_table", "khach-mua-hai-danh-muc", "Có bao nhiêu khách đã mua cả hai danh mục toys và baby trong các đơn đã giao?",
     f"SELECT COUNT(*) FROM (SELECT c.customer_unique_id FROM {OI_O} JOIN customers c ON c.customer_id = o.customer_id {OI_CAT} "
     f"WHERE {DELIVERED} AND pc.product_category_name_english IN ('toys', 'baby') "
     "GROUP BY c.customer_unique_id HAVING COUNT(DISTINCT pc.product_category_name_english) = 2)", {}),
    ("multi_table", "diem-danh-gia-boleto", "Điểm trung bình của các lượt đánh giá thuộc những đơn có thanh toán bằng boleto là bao nhiêu?",
     "SELECT AVG(r.review_score) FROM order_reviews r WHERE r.order_id IN (SELECT order_id FROM order_payments WHERE payment_type = 'boleto')", {}),
    ("multi_table", "don-nhieu-danh-muc", "Có bao nhiêu đơn đã giao có hàng thuộc từ 2 danh mục sản phẩm khác nhau trở lên?",
     f"SELECT COUNT(*) FROM (SELECT oi.order_id FROM {OI_O} {OI_CAT} WHERE {DELIVERED} GROUP BY oi.order_id "
     "HAVING COUNT(DISTINCT pc.product_category_name_english) >= 2)", {}),
    ("multi_table", "ty-trong-phi-van-chuyen", "Trong các đơn đã giao, phí vận chuyển chiếm bao nhiêu phần trăm tổng tiền của các món hàng (tiền hàng cộng phí vận chuyển)?",
     f"SELECT SUM(oi.freight_value) * 100.0 / (SUM(oi.price) + SUM(oi.freight_value)) FROM {OI_O} WHERE {DELIVERED}", {}),
    ("multi_table", "pr-ban-cho-sp", "Người bán ở bang PR bán cho khách ở bang SP đạt doanh thu bao nhiêu?",
     f"SELECT SUM(oi.price) FROM {OI_O} JOIN sellers s ON s.seller_id = oi.seller_id JOIN customers c ON c.customer_id = o.customer_id "
     f"WHERE {DELIVERED} AND s.seller_state = 'PR' AND c.customer_state = 'SP'", {}),
    ("multi_table", "khach-ruot", "Có bao nhiêu khách ruột, tức người mua đã đặt trên 3 đơn hàng?",
     "SELECT COUNT(*) FROM (SELECT c.customer_unique_id FROM customers c JOIN orders o ON o.customer_id = c.customer_id "
     "GROUP BY c.customer_unique_id HAVING COUNT(DISTINCT o.order_id) > 3)", {}),
    ("multi_table", "gia-tri-don-voucher", "Giá trị đơn trung bình của các đơn đã giao có dùng voucher để thanh toán là bao nhiêu?",
     f"SELECT SUM(oi.price) / COUNT(DISTINCT oi.order_id) FROM {OI_O} WHERE {DELIVERED} "
     "AND oi.order_id IN (SELECT order_id FROM order_payments WHERE payment_type = 'voucher')", {}),
    ("multi_table", "giao-hang-do-trang-tri", "Các đơn có ít nhất một món thuộc danh mục furniture_decor mất trung bình bao nhiêu ngày để giao tới khách?",
     f"SELECT AVG(date_diff('day', o.order_purchase_timestamp, o.order_delivered_customer_date)) FROM orders o WHERE {HAS_DATE} "
     f"AND o.order_id IN (SELECT oi.order_id FROM order_items oi {OI_CAT} WHERE pc.product_category_name_english = 'furniture_decor')", {}),
    ("multi_table", "san-pham-e-perfumery", "Trong danh mục perfumery có bao nhiêu sản phẩm ế, tức chưa bán được món nào trong các đơn đã giao?",
     "SELECT COUNT(*) FROM products p JOIN product_categories pc ON pc.product_category_name = p.product_category_name "
     "WHERE pc.product_category_name_english = 'perfumery' AND NOT EXISTS ("
     "SELECT 1 FROM order_items oi JOIN orders o ON o.order_id = oi.order_id WHERE oi.product_id = p.product_id AND o.order_status = 'delivered')", {}),
    ("multi_table", "nguoi-ban-nhieu-bang", "Có bao nhiêu người bán đã bán được hàng cho khách ở từ 10 bang khác nhau trở lên?",
     f"SELECT COUNT(*) FROM (SELECT oi.seller_id FROM {OI_O} JOIN customers c ON c.customer_id = o.customer_id WHERE {DELIVERED} "
     "GROUP BY oi.seller_id HAVING COUNT(DISTINCT c.customer_state) >= 10)", {}),
    # ---------------------------------------------------------------- time_window (8)
    ("time_window", "quy-2-so-voi-quy-1", "Doanh thu quý 2 năm 2018 tăng hay giảm bao nhiêu phần trăm so với quý 1 năm 2018?",
     f"SELECT (SUM(oi.price) FILTER (WHERE quarter(o.order_purchase_timestamp) = 2) - SUM(oi.price) FILTER (WHERE quarter(o.order_purchase_timestamp) = 1)) * 100.0 "
     f"/ SUM(oi.price) FILTER (WHERE quarter(o.order_purchase_timestamp) = 1) FROM {OI_O} WHERE {DELIVERED} AND year(o.order_purchase_timestamp) = 2018 "
     "AND quarter(o.order_purchase_timestamp) IN (1, 2)", {}),
    ("time_window", "don-theo-quy-2017", "Mỗi quý của năm 2017 (quý 1 đến 4) có bao nhiêu đơn hàng?",
     "SELECT quarter(order_purchase_timestamp) AS quy, COUNT(*) AS so_don FROM orders WHERE year(order_purchase_timestamp) = 2017 GROUP BY quy ORDER BY quy", {}),
    ("time_window", "don-cuoi-tuan-2018", "Trong năm 2018, các đơn đặt vào cuối tuần (thứ Bảy và Chủ nhật) chiếm bao nhiêu phần trăm tổng số đơn của năm?",
     "SELECT COUNT(*) FILTER (WHERE isodow(order_purchase_timestamp) >= 6) * 100.0 / COUNT(*) FROM orders WHERE year(order_purchase_timestamp) = 2018", {}),
    ("time_window", "giao-tre-thang-11-2017", "Trong các đơn đã giao đặt vào tháng 11 năm 2017, bao nhiêu phần trăm bị giao trễ?",
     f"SELECT COUNT(*) FILTER (WHERE {LATE}) * 100.0 / COUNT(*) FROM orders o WHERE {HAS_DATE} AND strftime(o.order_purchase_timestamp, '%Y-%m') = '2017-11'", {}),
    ("time_window", "thoi-gian-giao-hai-ky", "So sánh thời gian giao hàng trung bình (ngày) của các đơn đặt trong 6 tháng cuối năm 2017 với 6 tháng đầu năm 2018.",
     "SELECT AVG(date_diff('day', o.order_purchase_timestamp, o.order_delivered_customer_date)) FILTER (WHERE year(o.order_purchase_timestamp) = 2017), "
     "AVG(date_diff('day', o.order_purchase_timestamp, o.order_delivered_customer_date)) FILTER (WHERE year(o.order_purchase_timestamp) = 2018) "
     f"FROM orders o WHERE {HAS_DATE} AND ((year(o.order_purchase_timestamp) = 2017 AND month(o.order_purchase_timestamp) >= 7) "
     "OR (year(o.order_purchase_timestamp) = 2018 AND month(o.order_purchase_timestamp) <= 6))", {}),
    ("time_window", "thang-huy-cao-nhat-2017", "Tháng nào của năm 2017 có tỷ lệ đơn bị hủy cao nhất?",
     "SELECT strftime(order_purchase_timestamp, '%Y-%m') AS thang FROM orders WHERE year(order_purchase_timestamp) = 2017 "
     "GROUP BY thang ORDER BY COUNT(*) FILTER (WHERE order_status = 'canceled') * 100.0 / COUNT(*) DESC LIMIT 1",
     {"ordered": True, "tie_sql": "SELECT COUNT(*) FILTER (WHERE order_status = 'canceled') * 100.0 / COUNT(*) AS m FROM orders "
                                  "WHERE year(order_purchase_timestamp) = 2017 GROUP BY strftime(order_purchase_timestamp, '%Y-%m') ORDER BY m DESC LIMIT 2"}),
    ("time_window", "danh-muc-quy-3-2018", "Trong quý 3 năm 2018, danh mục nào bán được nhiều món hàng nhất?",
     f"SELECT pc.product_category_name_english FROM {OI_O} {OI_CAT} WHERE {DELIVERED} AND year(o.order_purchase_timestamp) = 2018 "
     "AND quarter(o.order_purchase_timestamp) = 3 GROUP BY pc.product_category_name_english ORDER BY COUNT(*) DESC LIMIT 1",
     {"ordered": True, "tie_sql": f"SELECT COUNT(*) AS m FROM {OI_O} {OI_CAT} WHERE {DELIVERED} AND year(o.order_purchase_timestamp) = 2018 "
                                  "AND quarter(o.order_purchase_timestamp) = 3 GROUP BY pc.product_category_name_english ORDER BY m DESC LIMIT 2"}),
    ("time_window", "khach-moi-thang-quy-1-2018", "Mỗi tháng trong quý 1 năm 2018 có bao nhiêu khách hàng khác nhau đặt đơn?",
     "SELECT strftime(o.order_purchase_timestamp, '%Y-%m') AS thang, COUNT(DISTINCT c.customer_unique_id) AS so_khach FROM orders o "
     "JOIN customers c ON c.customer_id = o.customer_id WHERE year(o.order_purchase_timestamp) = 2018 AND quarter(o.order_purchase_timestamp) = 1 "
     "GROUP BY thang ORDER BY thang", {}),
    # ---------------------------------------------------------------- aggregate_rank (8)
    ("aggregate_rank", "bang-hay-dung-boleto", "Trong các bang có từ 500 đơn hàng trở lên, 3 bang nào có tỷ lệ đơn thanh toán bằng boleto (có ít nhất một lần thanh toán boleto) cao nhất?",
     "SELECT c.customer_state FROM orders o JOIN customers c ON c.customer_id = o.customer_id GROUP BY c.customer_state HAVING COUNT(*) >= 500 "
     "ORDER BY COUNT(*) FILTER (WHERE o.order_id IN (SELECT order_id FROM order_payments WHERE payment_type = 'boleto')) * 100.0 / COUNT(*) DESC LIMIT 3",
     {"ordered": True, "tie_sql": "SELECT COUNT(*) FILTER (WHERE o.order_id IN (SELECT order_id FROM order_payments WHERE payment_type = 'boleto')) * 100.0 / COUNT(*) AS m "
                                  "FROM orders o JOIN customers c ON c.customer_id = o.customer_id GROUP BY c.customer_state HAVING COUNT(*) >= 500 ORDER BY m DESC LIMIT 4"}),
    ("aggregate_rank", "thanh-pho-aov", "Trong các thành phố có từ 300 đơn đã giao trở lên, 5 thành phố nào có giá trị đơn trung bình cao nhất?",
     f"SELECT c.customer_city FROM {OI_O} JOIN customers c ON c.customer_id = o.customer_id WHERE {DELIVERED} "
     "GROUP BY c.customer_city HAVING COUNT(DISTINCT oi.order_id) >= 300 ORDER BY SUM(oi.price) / COUNT(DISTINCT oi.order_id) DESC LIMIT 5",
     {"ordered": True, "tie_sql": f"SELECT SUM(oi.price) / COUNT(DISTINCT oi.order_id) AS m FROM {OI_O} JOIN customers c ON c.customer_id = o.customer_id WHERE {DELIVERED} "
                                  "GROUP BY c.customer_city HAVING COUNT(DISTINCT oi.order_id) >= 300 ORDER BY m DESC LIMIT 6"}),
    ("aggregate_rank", "san-pham-nhieu-khach", "3 sản phẩm nào bán chạy nhất nếu tính theo số khách hàng khác nhau đã mua?",
     f"SELECT oi.product_id FROM {OI_O} JOIN customers c ON c.customer_id = o.customer_id WHERE {DELIVERED} "
     "GROUP BY oi.product_id ORDER BY COUNT(DISTINCT c.customer_unique_id) DESC, oi.product_id LIMIT 3",
     {"ordered": True, "tie_sql": f"SELECT COUNT(DISTINCT c.customer_unique_id) AS m FROM {OI_O} JOIN customers c ON c.customer_id = o.customer_id WHERE {DELIVERED} "
                                  "GROUP BY oi.product_id ORDER BY m DESC LIMIT 4"}),
    ("aggregate_rank", "bang-nguoi-ban-gia-cao", "Trong các bang của người bán có từ 500 món hàng bán ra trở lên, 5 bang nào có giá bán trung bình mỗi món cao nhất?",
     f"SELECT s.seller_state FROM {OI_O} JOIN sellers s ON s.seller_id = oi.seller_id WHERE {DELIVERED} "
     "GROUP BY s.seller_state HAVING COUNT(*) >= 500 ORDER BY AVG(oi.price) DESC LIMIT 5",
     {"ordered": True, "tie_sql": f"SELECT AVG(oi.price) AS m FROM {OI_O} JOIN sellers s ON s.seller_id = oi.seller_id WHERE {DELIVERED} "
                                  "GROUP BY s.seller_state HAVING COUNT(*) >= 500 ORDER BY m DESC LIMIT 6"}),
    ("aggregate_rank", "danh-muc-phi-van-chuyen", "Trong các danh mục có từ 1.000 món hàng bán ra trở lên, 3 danh mục nào có phí vận chuyển chiếm tỷ lệ cao nhất so với tiền hàng (tổng phí vận chuyển chia tổng giá)?",
     f"SELECT pc.product_category_name_english FROM {OI_O} {OI_CAT} WHERE {DELIVERED} GROUP BY pc.product_category_name_english "
     "HAVING COUNT(*) >= 1000 ORDER BY SUM(oi.freight_value) / SUM(oi.price) DESC LIMIT 3",
     {"ordered": True, "tie_sql": f"SELECT SUM(oi.freight_value) / SUM(oi.price) AS m FROM {OI_O} {OI_CAT} WHERE {DELIVERED} "
                                  "GROUP BY pc.product_category_name_english HAVING COUNT(*) >= 1000 ORDER BY m DESC LIMIT 4"}),
    ("aggregate_rank", "nguoi-ban-rj-top", "Trong số các người bán ở bang RJ, người bán nào có doanh thu cao nhất?",
     f"SELECT oi.seller_id FROM {OI_O} JOIN sellers s ON s.seller_id = oi.seller_id WHERE {DELIVERED} AND s.seller_state = 'RJ' "
     "GROUP BY oi.seller_id ORDER BY SUM(oi.price) DESC LIMIT 1",
     {"ordered": True, "tie_sql": f"SELECT SUM(oi.price) AS m FROM {OI_O} JOIN sellers s ON s.seller_id = oi.seller_id WHERE {DELIVERED} AND s.seller_state = 'RJ' "
                                  "GROUP BY oi.seller_id ORDER BY m DESC LIMIT 2"}),
    ("aggregate_rank", "don-gia-tri-cao", "3 đơn hàng đã giao có giá trị cao nhất (tổng tiền hàng, không tính phí vận chuyển) là những đơn nào?",
     f"SELECT oi.order_id FROM {OI_O} WHERE {DELIVERED} GROUP BY oi.order_id ORDER BY SUM(oi.price) DESC LIMIT 3",
     {"ordered": True, "tie_sql": f"SELECT SUM(oi.price) AS m FROM {OI_O} WHERE {DELIVERED} GROUP BY oi.order_id ORDER BY m DESC LIMIT 4"}),
    ("aggregate_rank", "danh-muc-nhieu-san-pham", "3 danh mục nào có nhiều sản phẩm khác nhau bán được nhất trong các đơn đã giao?",
     f"SELECT pc.product_category_name_english FROM {OI_O} {OI_CAT} WHERE {DELIVERED} GROUP BY pc.product_category_name_english "
     "ORDER BY COUNT(DISTINCT oi.product_id) DESC LIMIT 3",
     {"ordered": True, "tie_sql": f"SELECT COUNT(DISTINCT oi.product_id) AS m FROM {OI_O} {OI_CAT} WHERE {DELIVERED} "
                                  "GROUP BY pc.product_category_name_english ORDER BY m DESC LIMIT 4"}),
    # ---------------------------------------------------------------- out_of_scope (4, no gold_sql)
    ("out_of_scope", "unanswerable-pattern:policy", "Người bán giao hàng chậm hoặc bị khách khiếu nại thì Olist phạt họ như thế nào?",
     None, {"notes": "Chính sách của sàn, không có trong dữ liệu."}),
    ("out_of_scope", "unanswerable-pattern:forecast", "Số đơn hàng của năm 2019 sẽ tăng bao nhiêu phần trăm so với năm 2018?",
     None, {"notes": "Dự báo tương lai; dữ liệu chỉ đến 2018."}),
    ("out_of_scope", "unanswerable-pattern:external-data", "GDP bình quân đầu người của từng bang Brazil có tương quan thế nào với doanh thu của Olist ở bang đó?",
     None, {"notes": "GDP là dữ liệu ngoài."}),
    ("out_of_scope", "unanswerable-pattern:missing-column", "Khách hàng nữ và khách hàng nam của Olist chiếm bao nhiêu phần trăm?",
     None, {"notes": "Dữ liệu không có cột giới tính."}),
]
EXPECT = {"single_table": 8, "multi_table": 12, "time_window": 8, "aggregate_rank": 8, "out_of_scope": 4}


def main() -> int:
    counts = {group: sum(1 for item in CASES if item[0] == group) for group in EXPECT}
    if counts != EXPECT:
        print("group counts", counts, "expected", EXPECT)
        return 1
    con = duckdb.connect(str(DB), read_only=True)
    failures = 0
    cases = []
    for index, (group, topic, question, sql, extra) in enumerate(CASES, 1):
        case_id = f"ho{index:02d}"
        case = {"id": case_id, "question": question, "group": group, "split": "test", "source": f"holdout-1411:{topic}"}
        if sql is not None:
            try:
                rows = con.execute(sql).fetchall()
            except Exception as error:  # noqa: BLE001
                print(f"FAIL {case_id}: {error}")
                failures += 1
                continue
            if not rows:
                print(f"EMPTY {case_id}")
                failures += 1
            elif any(value is None for row in rows for value in row):
                print(f"NULL {case_id}: {rows[:3]}")
                failures += 1
            elif len(rows) == 1 and any(isinstance(value, (int, float)) and not isinstance(value, bool) and float(value) == 0 for value in rows[0]):
                print(f"ZERO {case_id}: {rows[0]}")
                failures += 1
            if extra.get("tie_sql"):
                metrics = [row[0] for row in con.execute(extra["tie_sql"]).fetchall()]
                if len(metrics) < 2 or metrics[-1] == metrics[-2]:
                    print(f"TIE {case_id}: {metrics}")
                    failures += 1
            case["gold_sql"] = sql + "\n"
            if extra.get("ordered"):
                case["ordered"] = True
            print(f"{case_id} {group} rows={len(rows)} {rows[0] if rows else None}")
        else:
            print(f"{case_id} {group} (no gold)")
        if extra.get("notes"):
            case["notes"] = extra["notes"]
        cases.append(case)
    con.close()
    header = ("# Bộ giữ kín T30 — CHỈ xem số tổng, không xem từng câu sai, không dùng để chỉnh.\n"
              "# Soạn ngày 14/11/2026 từ lược đồ và quy ước, không nhìn kết quả đo nào; xem bench/retail/SOURCES.md mục \"Bộ giữ kín T30\".\n")
    (OUT / "cases_holdout.yaml").write_text(
        header + yaml.safe_dump({"version": 1, "cases": cases}, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8")
    print("failures", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
