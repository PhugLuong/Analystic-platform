# ruff: noqa: E501  (case table: one question and its gold SQL per line)
"""Regenerate bench/retail/cases_holdout4.yaml (T59d): the fourth frozen held-out set for Olist (30 questions).

The questions were written from the schema, the 16 conventions of bench/retail/manifest.yaml and the built-in metric definitions
only, without looking at any measurement or at any gold query of the other case files. The set is used for a single overall
number at the end of the project and is never used to tune the system. Needs data/olist.duckdb (override with VIQA_OLIST_DB).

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
OI_CUST = "JOIN customers c ON c.customer_id = o.customer_id"
OI_SELL = "JOIN sellers s ON s.seller_id = oi.seller_id"
LATE = "o.order_delivered_customer_date > o.order_estimated_delivery_date"
HAS_DATE = "o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL"
TS = "o.order_purchase_timestamp"
DAYS = f"date_diff('day', {TS}, o.order_delivered_customer_date)"

# (group, topic, question, gold_sql, extra) where extra may hold ordered=True and tie_sql (metric values, best first, N+1 rows).
CASES = [
    # ---------------------------------------------------------------- single_table (5)
    ("single_table", "ten-dai", "Có bao nhiêu sản phẩm có tên dài từ 60 ký tự trở lên?",
     "SELECT COUNT(*) FROM products WHERE product_name_length >= 60", {}),
    ("single_table", "phi-ship-max", "Món hàng bị tính phí vận chuyển cao nhất mất bao nhiêu BRL?",
     "SELECT MAX(freight_value) FROM order_items", {}),
    ("single_table", "tra-gop-12", "Có bao nhiêu lượt thanh toán được chia trả góp đúng 12 kỳ?",
     "SELECT COUNT(*) FROM order_payments WHERE payment_installments = 12", {}),
    ("single_table", "thanh-pho-nguoi-ban", "Người bán của sàn nằm ở bao nhiêu thành phố khác nhau?",
     "SELECT COUNT(DISTINCT seller_city) FROM sellers", {}),
    ("single_table", "den-som-10-ngay", "Có bao nhiêu đơn đã giao tới tay khách sớm hơn ngày dự kiến từ 10 ngày trở lên?",
     f"SELECT COUNT(*) FROM orders o WHERE {HAS_DATE} AND date_diff('day', o.order_delivered_customer_date, o.order_estimated_delivery_date) >= 10", {}),
    # ---------------------------------------------------------------- multi_table (9)
    ("multi_table", "so-mon-the-thao", "Danh mục sports_leisure bán được bao nhiêu món hàng trong các đơn đã giao?",
     f"SELECT COUNT(*) FROM {OI_O} {OI_CAT} WHERE {DELIVERED} AND pc.product_category_name_english = 'sports_leisure'", {}),
    ("multi_table", "khach-rs-5-sao", "Có bao nhiêu khách ở bang RS đã từng chấm 5 sao cho một đơn hàng?",
     "SELECT COUNT(DISTINCT c.customer_unique_id) FROM customers c JOIN orders o ON o.customer_id = c.customer_id "
     "JOIN order_reviews r ON r.order_id = o.order_id WHERE c.customer_state = 'RS' AND r.review_score = 5", {}),
    ("multi_table", "ship-mg-ba", "Tính trên mọi đơn hàng, các món hàng do người bán ở bang MG gửi cho khách ở bang BA bị tính phí vận chuyển trung bình bao nhiêu?",
     f"SELECT AVG(oi.freight_value) FROM {OI_O} {OI_CUST} {OI_SELL} WHERE s.seller_state = 'MG' AND c.customer_state = 'BA'", {}),
    ("multi_table", "voucher-5-sao", "Trong các đơn có dùng voucher để thanh toán, bao nhiêu phần trăm lượt đánh giá được chấm 5 sao?",
     "SELECT AVG(CASE WHEN r.review_score = 5 THEN 100.0 ELSE 0 END) FROM order_reviews r WHERE r.order_id IN (SELECT order_id FROM order_payments WHERE payment_type = 'voucher')", {}),
    ("multi_table", "ibitinga-so-mon", "Người bán ở thành phố ibitinga đã bán được bao nhiêu món hàng?",
     f"SELECT COUNT(*) FROM {OI_O} {OI_SELL} WHERE {DELIVERED} AND s.seller_city = 'ibitinga'", {}),
    ("multi_table", "don-hai-nguoi-ban", "Có bao nhiêu đơn đã giao gồm hàng của từ 2 người bán khác nhau trở lên?",
     f"SELECT COUNT(*) FROM (SELECT oi.order_id FROM {OI_O} WHERE {DELIVERED} GROUP BY oi.order_id HAVING COUNT(DISTINCT oi.seller_id) >= 2)", {}),
    ("multi_table", "giao-hang-ce", "Khách ở bang CE nhận được hàng sau trung bình bao nhiêu ngày kể từ lúc đặt?",
     f"SELECT AVG({DAYS}) FROM orders o {OI_CUST} WHERE {HAS_DATE} AND c.customer_state = 'CE'", {}),
    ("multi_table", "don-tra-gop-ty-le", "Trong các đơn đã giao, bao nhiêu phần trăm đơn có ít nhất một lần thanh toán trả góp từ 2 kỳ trở lên?",
     f"SELECT 100.0 * COUNT(DISTINCT CASE WHEN op.payment_installments >= 2 THEN o.order_id END) / COUNT(DISTINCT o.order_id) FROM orders o LEFT JOIN order_payments op ON op.order_id = o.order_id WHERE {DELIVERED}", {}),
    ("multi_table", "don-3-mon-ty-trong", "Các đơn đã giao có từ 3 món hàng trở lên đóng góp bao nhiêu phần trăm doanh thu?",
     f"SELECT 100.0 * SUM(CASE WHEN t.n >= 3 THEN t.rev END) / SUM(t.rev) FROM (SELECT oi.order_id, COUNT(*) AS n, SUM(oi.price) AS rev FROM {OI_O} WHERE {DELIVERED} GROUP BY oi.order_id) t", {}),
    # ---------------------------------------------------------------- time_window (7)
    ("time_window", "khach-t5-2018", "Trong tháng 5 năm 2018 có bao nhiêu khách hàng khác nhau đặt đơn?",
     f"SELECT COUNT(DISTINCT c.customer_unique_id) FROM orders o {OI_CUST} WHERE year({TS}) = 2018 AND month({TS}) = 5", {}),
    ("time_window", "doanh-thu-q1-gap", "Doanh thu quý 1 năm 2018 gấp bao nhiêu lần doanh thu quý 1 năm 2017?",
     f"SELECT SUM(oi.price) FILTER (WHERE year({TS}) = 2018) / SUM(oi.price) FILTER (WHERE year({TS}) = 2017) FROM {OI_O} WHERE {DELIVERED} AND quarter({TS}) = 1 AND year({TS}) IN (2017, 2018)", {}),
    ("time_window", "thang-giao-tre-2018", "Trong năm 2018, tháng nào (tháng 1 đến 12) có nhiều đơn giao trễ nhất (tính theo tháng đặt hàng)?",
     f"SELECT month({TS}) AS thang FROM orders o WHERE {HAS_DATE} AND {LATE} AND year({TS}) = 2018 GROUP BY thang ORDER BY COUNT(*) DESC LIMIT 1",
     {"tie_sql": f"SELECT COUNT(*) AS m FROM orders o WHERE {HAS_DATE} AND {LATE} AND year({TS}) = 2018 GROUP BY month({TS}) ORDER BY m DESC LIMIT 2"}),
    ("time_window", "giao-hang-3-quy-2018", "Trong 3 quý đầu năm 2018, thời gian giao hàng trung bình của các đơn đặt ở mỗi quý (quý 1 đến 3) là bao nhiêu ngày?",
     f"SELECT quarter({TS}) AS quy, AVG({DAYS}) AS so_ngay FROM orders o WHERE {HAS_DATE} AND year({TS}) = 2018 AND quarter({TS}) <= 3 GROUP BY quy ORDER BY quy", {}),
    ("time_window", "aov-6-thang-2018", "Giá trị đơn trung bình của từng tháng (tháng 1 đến 6) trong nửa đầu năm 2018 là bao nhiêu?",
     f"SELECT month({TS}) AS thang, SUM(oi.price) / COUNT(DISTINCT oi.order_id) AS aov FROM {OI_O} WHERE {DELIVERED} AND year({TS}) = 2018 AND month({TS}) <= 6 GROUP BY thang ORDER BY thang", {}),
    ("time_window", "doanh-thu-t6-t7-so-sanh", "Doanh thu hai tháng 6 và tháng 7 của năm 2018 tăng hay giảm bao nhiêu phần trăm so với hai tháng đó của năm 2017?",
     f"SELECT 100.0 * (SUM(oi.price) FILTER (WHERE year({TS}) = 2018) - SUM(oi.price) FILTER (WHERE year({TS}) = 2017)) / SUM(oi.price) FILTER (WHERE year({TS}) = 2017) FROM {OI_O} WHERE {DELIVERED} AND month({TS}) IN (6, 7) AND year({TS}) IN (2017, 2018)", {}),
    ("time_window", "buoi-sang-2018", "Trong năm 2018, bao nhiêu phần trăm số đơn được đặt vào buổi sáng, tức trước 12 giờ trưa?",
     f"SELECT 100.0 * COUNT(*) FILTER (WHERE hour({TS}) < 12) / COUNT(*) FROM orders o WHERE year({TS}) = 2018", {}),
    # ---------------------------------------------------------------- aggregate_rank (7)
    ("aggregate_rank", "bang-1-sao", "Trong các bang có ít nhất 1.000 đơn đã giao, 3 bang nào có tỷ lệ lượt đánh giá 1 sao cao nhất (tính theo bang của khách)?",
     f"SELECT c.customer_state FROM order_reviews r JOIN orders o ON o.order_id = r.order_id {OI_CUST} WHERE {DELIVERED} GROUP BY c.customer_state HAVING COUNT(DISTINCT o.order_id) >= 1000 ORDER BY AVG(CASE WHEN r.review_score = 1 THEN 1.0 ELSE 0 END) DESC LIMIT 3",
     {"ordered": True, "tie_sql": f"SELECT AVG(CASE WHEN r.review_score = 1 THEN 1.0 ELSE 0 END) AS m FROM order_reviews r JOIN orders o ON o.order_id = r.order_id {OI_CUST} WHERE {DELIVERED} GROUP BY c.customer_state HAVING COUNT(DISTINCT o.order_id) >= 1000 ORDER BY m DESC LIMIT 4"}),
    ("aggregate_rank", "nguoi-ban-da-dang", "5 người bán nào bán được nhiều loại sản phẩm khác nhau nhất trong các đơn đã giao?",
     f"SELECT oi.seller_id FROM {OI_O} WHERE {DELIVERED} GROUP BY oi.seller_id ORDER BY COUNT(DISTINCT oi.product_id) DESC LIMIT 5",
     {"ordered": True, "tie_sql": f"SELECT COUNT(DISTINCT oi.product_id) AS m FROM {OI_O} WHERE {DELIVERED} GROUP BY oi.seller_id ORDER BY m DESC LIMIT 6"}),
    ("aggregate_rank", "hinh-thuc-tong-tien", "Trong các đơn đã giao, hình thức thanh toán nào thu về tổng số tiền lớn nhất?",
     f"SELECT op.payment_type FROM order_payments op JOIN orders o ON o.order_id = op.order_id WHERE {DELIVERED} GROUP BY op.payment_type ORDER BY SUM(op.payment_value) DESC LIMIT 1",
     {"ordered": True, "tie_sql": f"SELECT SUM(op.payment_value) AS m FROM order_payments op JOIN orders o ON o.order_id = op.order_id WHERE {DELIVERED} GROUP BY op.payment_type ORDER BY m DESC LIMIT 2"}),
    ("aggregate_rank", "san-pham-phi-ship", "Trong các sản phẩm đã bán từ 30 món trở lên, 3 sản phẩm nào có phí vận chuyển trung bình mỗi món cao nhất (tính trên mọi đơn hàng)?",
     "SELECT product_id FROM order_items GROUP BY product_id HAVING COUNT(*) >= 30 ORDER BY AVG(freight_value) DESC LIMIT 3",
     {"ordered": True, "tie_sql": "SELECT AVG(freight_value) AS m FROM order_items GROUP BY product_id HAVING COUNT(*) >= 30 ORDER BY m DESC LIMIT 4"}),
    ("aggregate_rank", "thanh-pho-giao-nhanh", "Trong các thành phố có ít nhất 200 đơn đã giao, 5 thành phố nào của khách có thời gian giao hàng trung bình ngắn nhất?",
     f"SELECT c.customer_city FROM orders o {OI_CUST} WHERE {HAS_DATE} GROUP BY c.customer_city HAVING COUNT(*) >= 200 ORDER BY AVG({DAYS}) ASC LIMIT 5",
     {"ordered": True, "tie_sql": f"SELECT AVG({DAYS}) AS m FROM orders o {OI_CUST} WHERE {HAS_DATE} GROUP BY c.customer_city HAVING COUNT(*) >= 200 ORDER BY m ASC LIMIT 6"}),
    ("aggregate_rank", "danh-muc-nhieu-nguoi-ban", "Danh mục nào có nhiều người bán khác nhau nhất trong các đơn đã giao?",
     f"SELECT pc.product_category_name_english FROM {OI_O} {OI_CAT} WHERE {DELIVERED} GROUP BY pc.product_category_name_english ORDER BY COUNT(DISTINCT oi.seller_id) DESC LIMIT 1",
     {"ordered": True, "tie_sql": f"SELECT COUNT(DISTINCT oi.seller_id) AS m FROM {OI_O} {OI_CAT} WHERE {DELIVERED} GROUP BY pc.product_category_name_english ORDER BY m DESC LIMIT 2"}),
    ("aggregate_rank", "san-pham-diem-cao", "Trong các sản phẩm có từ 100 lượt đánh giá trở lên (xét các đơn đã giao, mỗi lượt đánh giá tính một lần cho mỗi sản phẩm), 5 sản phẩm nào có điểm đánh giá trung bình cao nhất?",
     f"SELECT product_id FROM (SELECT DISTINCT oi.product_id, r.review_id, r.order_id, r.review_score FROM {OI_O} JOIN order_reviews r ON r.order_id = oi.order_id WHERE {DELIVERED}) GROUP BY product_id HAVING COUNT(*) >= 100 ORDER BY AVG(review_score) DESC LIMIT 5",
     {"ordered": True, "tie_sql": f"SELECT AVG(review_score) AS m FROM (SELECT DISTINCT oi.product_id, r.review_id, r.order_id, r.review_score FROM {OI_O} JOIN order_reviews r ON r.order_id = oi.order_id WHERE {DELIVERED}) GROUP BY product_id HAVING COUNT(*) >= 100 ORDER BY m DESC LIMIT 6"}),
    # ---------------------------------------------------------------- out_of_scope (2, no gold_sql)
    ("out_of_scope", "unanswerable-pattern:missing-data", "Khách hàng nào đã đăng ký nhận bản tin email của Olist?",
     None, {"notes": "Dữ liệu không có thông tin đăng ký nhận bản tin."}),
    ("out_of_scope", "unanswerable-pattern:internal-target", "Doanh thu năm 2018 đạt bao nhiêu phần trăm so với ngân sách Olist đặt ra từ đầu năm?",
     None, {"notes": "Ngân sách kế hoạch không có trong dữ liệu."}),
]
EXPECT = {"single_table": 5, "multi_table": 9, "time_window": 7, "aggregate_rank": 7, "out_of_scope": 2}


def main() -> int:
    counts = {group: sum(1 for item in CASES if item[0] == group) for group in EXPECT}
    if counts != EXPECT:
        print("group counts", counts, "expected", EXPECT)
        return 1
    con = duckdb.connect(str(DB), read_only=True)
    failures = 0
    cases = []
    for index, (group, topic, question, sql, extra) in enumerate(CASES, 1):
        case_id = f"h4_{index:02d}"
        case = {"id": case_id, "question": question, "group": group, "split": "test", "source": f"holdout-2111:{topic}"}
        rows = []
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
            print(f"{case_id} {group} rows={len(rows)} {rows[:3]}")
        else:
            print(f"{case_id} {group} (no gold)")
        if extra.get("notes"):
            case["notes"] = extra["notes"]
        cases.append(case)
    con.close()
    header = ("# Bộ giữ kín vòng 4 T59d — CHỈ xem số tổng, không xem từng câu sai, không dùng để chỉnh; dành cho phép đo cuối của đồ án.\n"
              "# Soạn ngày 21/11/2026 từ lược đồ và quy ước, không nhìn kết quả đo nào; xem bench/retail/SOURCES.md mục \"Bộ giữ kín vòng 4 (T59d)\".\n")
    (OUT / "cases_holdout4.yaml").write_text(
        header + yaml.safe_dump({"version": 1, "cases": cases}, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8")
    print("failures", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
