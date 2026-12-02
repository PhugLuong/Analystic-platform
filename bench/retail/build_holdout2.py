# ruff: noqa: E501  (case table: one question and its gold SQL per line)
"""Regenerate bench/retail/cases_holdout2.yaml (T33): the second frozen held-out set for Olist (60 questions).

The questions were written from the schema, the 16 conventions of bench/retail/manifest.yaml and the built-in
metric definitions only, without looking at any measurement or at any gold query of the other case files. The set is
used for a single overall number (task T12) and is never used to tune the system. Needs data/olist.duckdb
(override with VIQA_OLIST_DB).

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
    # ---------------------------------------------------------------- single_table (10)
    ("single_table", "mot-anh", "Có bao nhiêu sản phẩm chỉ có đúng 1 ảnh?",
     "SELECT COUNT(*) FROM products WHERE product_photos_qty = 1", {}),
    ("single_table", "voucher-lon", "Có bao nhiêu lượt thanh toán bằng voucher có giá trị trên 100 BRL?",
     "SELECT COUNT(*) FROM order_payments WHERE payment_type = 'voucher' AND payment_value > 100", {}),
    ("single_table", "phi-ship-cao", "Có bao nhiêu món hàng bị tính phí vận chuyển từ 50 BRL trở lên?",
     "SELECT COUNT(*) FROM order_items WHERE freight_value >= 50", {}),
    ("single_table", "san-pham-sieu-nhe", "Có bao nhiêu sản phẩm nặng dưới 100 gam?",
     "SELECT COUNT(*) FROM products WHERE product_weight_g < 100", {}),
    ("single_table", "ten-dai-nhat", "Tên sản phẩm dài nhất có bao nhiêu ký tự?",
     "SELECT MAX(product_name_length) FROM products", {}),
    ("single_table", "bang-it-nguoi-ban", "Trong số các bang có người bán, có bao nhiêu bang có dưới 10 người bán?",
     "SELECT COUNT(*) FROM (SELECT seller_state FROM sellers GROUP BY seller_state HAVING COUNT(*) < 10)", {}),
    ("single_table", "binh-luan-dai", "Có bao nhiêu lượt đánh giá có phần bình luận dài hơn 200 ký tự?",
     "SELECT COUNT(*) FROM order_reviews WHERE length(review_comment_message) > 200", {}),
    ("single_table", "phi-ship-mon-re", "Tính trên mọi đơn hàng, các món hàng có giá dưới 20 BRL bị tính phí vận chuyển trung bình bao nhiêu?",
     "SELECT AVG(freight_value) FROM order_items WHERE price < 20", {}),
    ("single_table", "don-khong-dap-ung", "Có bao nhiêu đơn hàng ở trạng thái không thể đáp ứng (unavailable)?",
     "SELECT COUNT(*) FROM orders WHERE order_status = 'unavailable'", {}),
    ("single_table", "the-ghi-no-lon-nhat", "Lần thanh toán bằng thẻ ghi nợ có số tiền lớn nhất là bao nhiêu BRL?",
     "SELECT MAX(payment_value) FROM order_payments WHERE payment_type = 'debit_card'", {}),
    # ---------------------------------------------------------------- multi_table (18)
    ("multi_table", "doanh-thu-nhieu-anh", "Doanh thu từ các sản phẩm có từ 5 ảnh trở lên là bao nhiêu?",
     f"SELECT SUM(oi.price) FROM {OI_O} JOIN products p ON p.product_id = oi.product_id WHERE {DELIVERED} AND p.product_photos_qty >= 5", {}),
    ("multi_table", "khach-sp-quay-lai", "Trong số khách hàng ở bang SP, có bao nhiêu người đã đặt từ 2 đơn hàng trở lên?",
     "SELECT COUNT(*) FROM (SELECT c.customer_unique_id FROM customers c JOIN orders o ON o.customer_id = c.customer_id "
     "WHERE c.customer_state = 'SP' GROUP BY c.customer_unique_id HAVING COUNT(*) >= 2)", {}),
    ("multi_table", "danh-gia-the-ghi-no", "Điểm đánh giá trung bình của các đơn có thanh toán bằng thẻ ghi nợ (debit_card) là bao nhiêu?",
     "SELECT AVG(r.review_score) FROM order_reviews r WHERE r.order_id IN (SELECT order_id FROM order_payments WHERE payment_type = 'debit_card')", {}),
    ("multi_table", "doanh-thu-dong-ho-qua", "Danh mục đồng hồ và quà tặng (watches_gifts) mang lại doanh thu bao nhiêu?",
     f"SELECT SUM(oi.price) FROM {OI_O} {OI_CAT} WHERE {DELIVERED} AND pc.product_category_name_english = 'watches_gifts'", {}),
    ("multi_table", "don-tre-nguoi-ban-sp", "Có bao nhiêu đơn bị giao trễ có chứa hàng của người bán ở bang SP?",
     f"SELECT COUNT(DISTINCT o.order_id) FROM {OI_O} {OI_SELL} WHERE {HAS_DATE} AND {LATE} AND s.seller_state = 'SP'", {}),
    ("multi_table", "aov-bang-ba", "Giá trị đơn trung bình của các đơn đã giao tới khách ở bang BA là bao nhiêu?",
     f"SELECT SUM(oi.price) / COUNT(DISTINCT oi.order_id) FROM {OI_O} {OI_CUST} WHERE {DELIVERED} AND c.customer_state = 'BA'", {}),
    ("multi_table", "tra-gop-dai-tien", "Trong các đơn đã giao, tổng số tiền của những lần thanh toán trả góp từ 6 kỳ trở lên là bao nhiêu?",
     f"SELECT SUM(op.payment_value) FROM order_payments op JOIN orders o ON o.order_id = op.order_id WHERE {DELIVERED} AND op.payment_installments >= 6", {}),
    ("multi_table", "khach-mua-hang-nang", "Có bao nhiêu khách đã mua ít nhất một sản phẩm nặng trên 10 kg trong các đơn đã giao?",
     f"SELECT COUNT(DISTINCT c.customer_unique_id) FROM {OI_O} {OI_CUST} JOIN products p ON p.product_id = oi.product_id WHERE {DELIVERED} AND p.product_weight_g > 10000", {}),
    ("multi_table", "mot-sao-don-dung-han", "Trong các đơn đã giao đúng hạn hoặc sớm hơn dự kiến, bao nhiêu phần trăm lượt đánh giá chỉ được 1 sao?",
     "SELECT AVG(CASE WHEN r.review_score = 1 THEN 100.0 ELSE 0 END) FROM order_reviews r JOIN orders o ON o.order_id = r.order_id "
     "WHERE o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL AND o.order_delivered_customer_date <= o.order_estimated_delivery_date", {}),
    ("multi_table", "doanh-thu-nguoi-ban-mg", "Các người bán ở bang MG đạt tổng doanh thu bao nhiêu?",
     f"SELECT SUM(oi.price) FROM {OI_O} {OI_SELL} WHERE {DELIVERED} AND s.seller_state = 'MG'", {}),
    ("multi_table", "so-mon-khach-pr", "Khách hàng ở bang PR đã mua bao nhiêu món hàng trong các đơn đã giao?",
     f"SELECT COUNT(*) FROM {OI_O} {OI_CUST} WHERE {DELIVERED} AND c.customer_state = 'PR'", {}),
    ("multi_table", "phi-ship-do-choi", "Tính trên mọi đơn hàng, một món hàng thuộc danh mục đồ chơi (toys) bị tính phí vận chuyển trung bình bao nhiêu?",
     f"SELECT AVG(oi.freight_value) FROM order_items oi {OI_CAT} WHERE pc.product_category_name_english = 'toys'", {}),
    ("multi_table", "ban-cung-bang", "Bao nhiêu phần trăm đơn đã giao có ít nhất một món do người bán cùng bang với khách hàng cung cấp?",
     f"SELECT 100.0 * COUNT(DISTINCT CASE WHEN s.seller_state = c.customer_state THEN o.order_id END) / COUNT(DISTINCT o.order_id) FROM {OI_O} {OI_CUST} {OI_SELL} WHERE {DELIVERED}", {}),
    ("multi_table", "danh-gia-nguoi-ban-pr", "Điểm đánh giá trung bình của các đơn có hàng của người bán ở bang PR là bao nhiêu?",
     "SELECT AVG(r.review_score) FROM order_reviews r WHERE r.order_id IN (SELECT oi.order_id FROM order_items oi JOIN sellers s ON s.seller_id = oi.seller_id WHERE s.seller_state = 'PR')", {}),
    ("multi_table", "khach-3-nguoi-ban", "Có bao nhiêu khách hàng đã mua hàng của ít nhất 3 người bán khác nhau trong các đơn đã giao?",
     f"SELECT COUNT(*) FROM (SELECT c.customer_unique_id FROM {OI_O} {OI_CUST} WHERE {DELIVERED} GROUP BY c.customer_unique_id HAVING COUNT(DISTINCT oi.seller_id) >= 3)", {}),
    ("multi_table", "doanh-thu-mon-dat", "Những món hàng có giá từ 500 BRL trở lên đóng góp bao nhiêu doanh thu?",
     f"SELECT SUM(oi.price) FROM {OI_O} WHERE {DELIVERED} AND oi.price >= 500", {}),
    ("multi_table", "nguoi-ban-mot-danh-muc", "Có bao nhiêu người bán chỉ bán được hàng thuộc đúng một danh mục trong các đơn đã giao?",
     f"SELECT COUNT(*) FROM (SELECT oi.seller_id FROM {OI_O} {OI_CAT} WHERE {DELIVERED} GROUP BY oi.seller_id HAVING COUNT(DISTINCT pc.product_category_name_english) = 1)", {}),
    ("multi_table", "giao-hang-nguoi-ban-rj", "Các đơn có hàng của người bán ở bang RJ mất trung bình bao nhiêu ngày để giao tới khách?",
     f"SELECT AVG({DAYS}) FROM orders o WHERE {HAS_DATE} AND o.order_id IN (SELECT oi.order_id FROM order_items oi JOIN sellers s ON s.seller_id = oi.seller_id WHERE s.seller_state = 'RJ')", {}),
    # ---------------------------------------------------------------- time_window (12)
    ("time_window", "so-don-quy-3", "Số đơn đặt trong quý 3 năm 2018 tăng hay giảm bao nhiêu phần trăm so với quý 3 năm 2017?",
     f"SELECT 100.0 * (COUNT(*) FILTER (WHERE year({TS}) = 2018) - COUNT(*) FILTER (WHERE year({TS}) = 2017)) / COUNT(*) FILTER (WHERE year({TS}) = 2017) "
     f"FROM orders o WHERE quarter({TS}) = 3 AND year({TS}) IN (2017, 2018)", {}),
    ("time_window", "doanh-thu-t12-2017", "Tháng 12 năm 2017 doanh thu là bao nhiêu?",
     f"SELECT SUM(oi.price) FROM {OI_O} WHERE {DELIVERED} AND year({TS}) = 2017 AND month({TS}) = 12", {}),
    ("time_window", "aov-theo-nam", "Giá trị đơn trung bình của từng năm đặt hàng là bao nhiêu?",
     f"SELECT year({TS}) AS nam, SUM(oi.price) / COUNT(DISTINCT oi.order_id) AS aov FROM {OI_O} WHERE {DELIVERED} GROUP BY nam ORDER BY nam", {}),
    ("time_window", "ty-le-huy-quy-2018", "Trong 3 quý đầu năm 2018, mỗi quý có bao nhiêu phần trăm đơn hàng bị hủy?",
     f"SELECT quarter({TS}) AS quy, 100.0 * COUNT(*) FILTER (WHERE o.order_status = 'canceled') / COUNT(*) AS ty_le FROM orders o WHERE year({TS}) = 2018 AND month({TS}) <= 9 GROUP BY quy ORDER BY quy", {}),
    ("time_window", "khach-moi-t3-2018", "Tháng 3 năm 2018 có bao nhiêu khách hàng đặt đơn đầu tiên trong đời?",
     "SELECT COUNT(*) FROM (SELECT c.customer_unique_id, MIN(o.order_purchase_timestamp) AS dau_tien FROM orders o JOIN customers c ON c.customer_id = o.customer_id GROUP BY c.customer_unique_id) "
     "WHERE year(dau_tien) = 2018 AND month(dau_tien) = 3", {}),
    ("time_window", "thu-hai-2017", "Trong năm 2017, các đơn đặt vào thứ Hai chiếm bao nhiêu phần trăm tổng số đơn?",
     f"SELECT 100.0 * COUNT(*) FILTER (WHERE isodow({TS}) = 1) / COUNT(*) FROM orders o WHERE year({TS}) = 2017", {}),
    ("time_window", "doanh-thu-nua-nam-2017", "Doanh thu 6 tháng cuối năm 2017 gấp bao nhiêu lần doanh thu 6 tháng đầu năm 2017?",
     f"SELECT SUM(oi.price) FILTER (WHERE month({TS}) >= 7) / SUM(oi.price) FILTER (WHERE month({TS}) <= 6) FROM {OI_O} WHERE {DELIVERED} AND year({TS}) = 2017", {}),
    ("time_window", "tang-don-t11-2017", "Số đơn hàng tháng 11 năm 2017 tăng bao nhiêu phần trăm so với tháng 10 năm 2017?",
     f"SELECT 100.0 * (COUNT(*) FILTER (WHERE month({TS}) = 11) - COUNT(*) FILTER (WHERE month({TS}) = 10)) / COUNT(*) FILTER (WHERE month({TS}) = 10) FROM orders o WHERE year({TS}) = 2017 AND month({TS}) IN (10, 11)", {}),
    ("time_window", "giao-hang-q4-2017", "Các đơn đặt trong quý 4 năm 2017 mất trung bình bao nhiêu ngày để giao tới khách?",
     f"SELECT AVG({DAYS}) FROM orders o WHERE {HAS_DATE} AND year({TS}) = 2017 AND quarter({TS}) = 4", {}),
    ("time_window", "so-mon-sp-q2-2018", "Trong quý 2 năm 2018, người bán ở bang SP bán được bao nhiêu món hàng mỗi tháng?",
     f"SELECT month({TS}) AS thang, COUNT(*) AS so_mon FROM {OI_O} {OI_SELL} WHERE {DELIVERED} AND s.seller_state = 'SP' AND year({TS}) = 2018 AND month({TS}) BETWEEN 4 AND 6 GROUP BY thang ORDER BY thang", {}),
    ("time_window", "giao-tre-theo-quy-2017", "Tỷ lệ đơn giao trễ của từng quý trong năm 2017 là bao nhiêu phần trăm?",
     f"SELECT quarter({TS}) AS quy, 100.0 * COUNT(*) FILTER (WHERE {LATE}) / COUNT(*) AS ty_le FROM orders o WHERE {HAS_DATE} AND year({TS}) = 2017 GROUP BY quy ORDER BY quy", {}),
    ("time_window", "thang-diem-cao-2018", "Trong 8 tháng đầu năm 2018, tính trên mọi đơn hàng có đánh giá, tháng nào có điểm đánh giá trung bình cao nhất (tính theo tháng đặt hàng)?",
     f"SELECT month({TS}) AS thang FROM order_reviews r JOIN orders o ON o.order_id = r.order_id WHERE year({TS}) = 2018 AND month({TS}) <= 8 GROUP BY thang ORDER BY AVG(r.review_score) DESC LIMIT 1",
     {"tie_sql": f"SELECT AVG(r.review_score) AS m FROM order_reviews r JOIN orders o ON o.order_id = r.order_id WHERE year({TS}) = 2018 AND month({TS}) <= 8 GROUP BY month({TS}) ORDER BY m DESC LIMIT 2"}),
    # ---------------------------------------------------------------- aggregate_rank (14)
    ("aggregate_rank", "nguoi-ban-danh-gia-thap", "Trong các người bán có từ 50 đơn đã giao trở lên, 5 người bán nào có điểm đánh giá trung bình thấp nhất (mỗi lượt đánh giá tính một lần cho mỗi người bán)?",
     f"SELECT seller_id FROM (SELECT DISTINCT oi.seller_id, r.review_id, r.order_id, r.review_score FROM {OI_O} JOIN order_reviews r ON r.order_id = oi.order_id WHERE {DELIVERED}) GROUP BY seller_id HAVING COUNT(DISTINCT order_id) >= 50 ORDER BY AVG(review_score) ASC LIMIT 5",
     {"ordered": True, "tie_sql": f"SELECT AVG(review_score) AS m FROM (SELECT DISTINCT oi.seller_id, r.review_id, r.order_id, r.review_score FROM {OI_O} JOIN order_reviews r ON r.order_id = oi.order_id WHERE {DELIVERED}) GROUP BY seller_id HAVING COUNT(DISTINCT order_id) >= 50 ORDER BY m ASC LIMIT 6"}),
    ("aggregate_rank", "danh-muc-nhieu-khach", "3 danh mục nào có nhiều khách hàng khác nhau mua nhất trong các đơn đã giao?",
     f"SELECT pc.product_category_name_english FROM {OI_O} {OI_CUST} {OI_CAT} WHERE {DELIVERED} GROUP BY pc.product_category_name_english ORDER BY COUNT(DISTINCT c.customer_unique_id) DESC LIMIT 3",
     {"ordered": True, "tie_sql": f"SELECT COUNT(DISTINCT c.customer_unique_id) AS m FROM {OI_O} {OI_CUST} {OI_CAT} WHERE {DELIVERED} GROUP BY pc.product_category_name_english ORDER BY m DESC LIMIT 4"}),
    ("aggregate_rank", "bang-aov-cao", "5 bang nào có giá trị đơn trung bình cao nhất (tính theo bang của khách)?",
     f"SELECT c.customer_state FROM {OI_O} {OI_CUST} WHERE {DELIVERED} GROUP BY c.customer_state ORDER BY SUM(oi.price) / COUNT(DISTINCT oi.order_id) DESC LIMIT 5",
     {"ordered": True, "tie_sql": f"SELECT SUM(oi.price) / COUNT(DISTINCT oi.order_id) AS m FROM {OI_O} {OI_CUST} WHERE {DELIVERED} GROUP BY c.customer_state ORDER BY m DESC LIMIT 6"}),
    ("aggregate_rank", "danh-muc-giao-cham", "Trong các danh mục có từ 500 đơn đã giao trở lên, danh mục nào có thời gian giao hàng trung bình dài nhất?",
     f"SELECT cat FROM (SELECT DISTINCT o.order_id, pc.product_category_name_english AS cat, {DAYS} AS d FROM {OI_O} {OI_CAT} WHERE {HAS_DATE}) GROUP BY cat HAVING COUNT(*) >= 500 ORDER BY AVG(d) DESC LIMIT 1",
     {"ordered": True, "tie_sql": f"SELECT AVG(d) AS m FROM (SELECT DISTINCT o.order_id, pc.product_category_name_english AS cat, {DAYS} AS d FROM {OI_O} {OI_CAT} WHERE {HAS_DATE}) GROUP BY cat HAVING COUNT(*) >= 500 ORDER BY m DESC LIMIT 2"}),
    ("aggregate_rank", "thanh-pho-nguoi-ban-da-dang", "5 thành phố của người bán nào bán được nhiều sản phẩm khác nhau nhất trong các đơn đã giao?",
     f"SELECT s.seller_city FROM {OI_O} {OI_SELL} WHERE {DELIVERED} GROUP BY s.seller_city ORDER BY COUNT(DISTINCT oi.product_id) DESC LIMIT 5",
     {"ordered": True, "tie_sql": f"SELECT COUNT(DISTINCT oi.product_id) AS m FROM {OI_O} {OI_SELL} WHERE {DELIVERED} GROUP BY s.seller_city ORDER BY m DESC LIMIT 6"}),
    ("aggregate_rank", "ky-tra-gop-pho-bien", "Trong các lượt thanh toán bằng thẻ tín dụng, số kỳ trả góp nào được chọn nhiều nhất?",
     "SELECT payment_installments FROM order_payments WHERE payment_type = 'credit_card' GROUP BY payment_installments ORDER BY COUNT(*) DESC LIMIT 1",
     {"ordered": True, "tie_sql": "SELECT COUNT(*) AS m FROM order_payments WHERE payment_type = 'credit_card' GROUP BY payment_installments ORDER BY m DESC LIMIT 2"}),
    ("aggregate_rank", "khach-mua-nhieu-mon", "Trong các đơn đã giao, khách hàng nào mua nhiều món hàng nhất?",
     f"SELECT c.customer_unique_id FROM {OI_O} {OI_CUST} WHERE {DELIVERED} GROUP BY c.customer_unique_id ORDER BY COUNT(*) DESC LIMIT 1",
     {"ordered": True, "tie_sql": f"SELECT COUNT(*) AS m FROM {OI_O} {OI_CUST} WHERE {DELIVERED} GROUP BY c.customer_unique_id ORDER BY m DESC LIMIT 2"}),
    ("aggregate_rank", "bang-huy-cao", "Trong các bang có từ 500 đơn hàng trở lên, 3 bang nào có tỷ lệ đơn bị hủy cao nhất?",
     "SELECT c.customer_state FROM orders o JOIN customers c ON c.customer_id = o.customer_id GROUP BY c.customer_state HAVING COUNT(*) >= 500 ORDER BY COUNT(*) FILTER (WHERE o.order_status = 'canceled') * 1.0 / COUNT(*) DESC LIMIT 3",
     {"ordered": True, "tie_sql": "SELECT COUNT(*) FILTER (WHERE o.order_status = 'canceled') * 1.0 / COUNT(*) AS m FROM orders o JOIN customers c ON c.customer_id = o.customer_id GROUP BY c.customer_state HAVING COUNT(*) >= 500 ORDER BY m DESC LIMIT 4"}),
    ("aggregate_rank", "nguoi-ban-nhieu-don-tre", "Người bán nào có nhiều đơn giao trễ nhất?",
     f"SELECT oi.seller_id FROM {OI_O} WHERE {HAS_DATE} AND {LATE} GROUP BY oi.seller_id ORDER BY COUNT(DISTINCT oi.order_id) DESC LIMIT 1",
     {"ordered": True, "tie_sql": f"SELECT COUNT(DISTINCT oi.order_id) AS m FROM {OI_O} WHERE {HAS_DATE} AND {LATE} GROUP BY oi.seller_id ORDER BY m DESC LIMIT 2"}),
    ("aggregate_rank", "danh-muc-diem-cao", "Trong các danh mục có từ 500 lượt đánh giá trở lên (mỗi đơn tính một lần cho mỗi danh mục), 3 danh mục nào có điểm đánh giá trung bình cao nhất? Chỉ xét các đơn đã giao.",
     f"SELECT x.cat FROM (SELECT DISTINCT oi.order_id, pc.product_category_name_english AS cat FROM {OI_O} {OI_CAT} WHERE {DELIVERED}) x JOIN order_reviews r ON r.order_id = x.order_id GROUP BY x.cat HAVING COUNT(*) >= 500 ORDER BY AVG(r.review_score) DESC LIMIT 3",
     {"ordered": True, "tie_sql": f"SELECT AVG(r.review_score) AS m FROM (SELECT DISTINCT oi.order_id, pc.product_category_name_english AS cat FROM {OI_O} {OI_CAT} WHERE {DELIVERED}) x JOIN order_reviews r ON r.order_id = x.order_id GROUP BY x.cat HAVING COUNT(*) >= 500 ORDER BY m DESC LIMIT 4"}),
    ("aggregate_rank", "danh-muc-phi-ship-tong", "3 danh mục nào có tổng phí vận chuyển lớn nhất trong các đơn đã giao?",
     f"SELECT pc.product_category_name_english FROM {OI_O} {OI_CAT} WHERE {DELIVERED} GROUP BY pc.product_category_name_english ORDER BY SUM(oi.freight_value) DESC LIMIT 3",
     {"ordered": True, "tie_sql": f"SELECT SUM(oi.freight_value) AS m FROM {OI_O} {OI_CAT} WHERE {DELIVERED} GROUP BY pc.product_category_name_english ORDER BY m DESC LIMIT 4"}),
    ("aggregate_rank", "bang-nguoi-ban-doanh-thu", "Bang nào có các người bán đạt tổng doanh thu cao nhất?",
     f"SELECT s.seller_state FROM {OI_O} {OI_SELL} WHERE {DELIVERED} GROUP BY s.seller_state ORDER BY SUM(oi.price) DESC LIMIT 1",
     {"ordered": True, "tie_sql": f"SELECT SUM(oi.price) AS m FROM {OI_O} {OI_SELL} WHERE {DELIVERED} GROUP BY s.seller_state ORDER BY m DESC LIMIT 2"}),
    ("aggregate_rank", "thanh-pho-khach-dong", "5 thành phố nào có nhiều khách hàng nhất?",
     "SELECT customer_city FROM customers GROUP BY customer_city ORDER BY COUNT(DISTINCT customer_unique_id) DESC LIMIT 5",
     {"ordered": True, "tie_sql": "SELECT COUNT(DISTINCT customer_unique_id) AS m FROM customers GROUP BY customer_city ORDER BY m DESC LIMIT 6"}),
    ("aggregate_rank", "top3-nguoi-ban-ty-trong", "3 người bán có doanh thu cao nhất chiếm bao nhiêu phần trăm tổng doanh thu toàn sàn?",
     f"SELECT 100.0 * SUM(t.doanh_thu) / (SELECT SUM(oi.price) FROM {OI_O} WHERE {DELIVERED}) FROM (SELECT SUM(oi.price) AS doanh_thu FROM {OI_O} WHERE {DELIVERED} GROUP BY oi.seller_id ORDER BY doanh_thu DESC LIMIT 3) t",
     {"tie_sql": f"SELECT SUM(oi.price) AS m FROM {OI_O} WHERE {DELIVERED} GROUP BY oi.seller_id ORDER BY m DESC LIMIT 4"}),
    # ---------------------------------------------------------------- out_of_scope (6, no gold_sql)
    ("out_of_scope", "unanswerable-pattern:external-data", "Đối thủ cạnh tranh lớn nhất của các người bán ở bang SP là ai?",
     None, {"notes": "Thông tin đối thủ là dữ liệu ngoài."}),
    ("out_of_scope", "unanswerable-pattern:missing-column", "Độ tuổi trung bình của khách hàng mua đồ chơi là bao nhiêu?",
     None, {"notes": "Dữ liệu không có cột tuổi."}),
    ("out_of_scope", "unanswerable-pattern:missing-data", "Tổng số tiền Olist đã hoàn lại cho khách trong năm 2018 là bao nhiêu?",
     None, {"notes": "Dữ liệu không có thông tin hoàn tiền."}),
    ("out_of_scope", "unanswerable-pattern:what-if", "Nếu Olist giảm 10% phí vận chuyển thì doanh thu sẽ thay đổi thế nào?",
     None, {"notes": "Giả định tương lai, không phải câu hỏi về dữ liệu đã có."}),
    ("out_of_scope", "unanswerable-pattern:internal-cost", "Chi phí vận hành kho của Olist năm 2017 là bao nhiêu?",
     None, {"notes": "Chi phí vận hành không có trong dữ liệu."}),
    ("out_of_scope", "unanswerable-pattern:survey", "Bao nhiêu phần trăm khách hàng sẵn sàng giới thiệu Olist cho bạn bè (chỉ số NPS)?",
     None, {"notes": "Không có khảo sát NPS; điểm đánh giá đơn hàng không phải NPS."}),
]
EXPECT = {"single_table": 10, "multi_table": 18, "time_window": 12, "aggregate_rank": 14, "out_of_scope": 6}


def main() -> int:
    counts = {group: sum(1 for item in CASES if item[0] == group) for group in EXPECT}
    if counts != EXPECT:
        print("group counts", counts, "expected", EXPECT)
        return 1
    con = duckdb.connect(str(DB), read_only=True)
    failures = 0
    cases = []
    for index, (group, topic, question, sql, extra) in enumerate(CASES, 1):
        case_id = f"hp{index:02d}"
        case = {"id": case_id, "question": question, "group": group, "split": "test", "source": f"holdout-1511:{topic}"}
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
            print(f"{case_id} {group} rows={len(rows)} {rows[0] if rows else None}")
        else:
            print(f"{case_id} {group} (no gold)")
        if extra.get("notes"):
            case["notes"] = extra["notes"]
        cases.append(case)
    con.close()
    header = ("# Bộ giữ kín vòng 2 T33 — CHỈ xem số tổng, không xem từng câu sai, không dùng để chỉnh.\n"
              "# Soạn ngày 15/11/2026 từ lược đồ và quy ước, không nhìn kết quả đo nào; xem bench/retail/SOURCES.md mục \"Bộ giữ kín vòng 2 (T33)\".\n")
    (OUT / "cases_holdout2.yaml").write_text(
        header + yaml.safe_dump({"version": 1, "cases": cases}, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8")
    print("failures", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
