# ruff: noqa: E501  (case table: one question and its gold/cross-check SQL per line)
"""Regenerate bench/retail/cases_dev2.yaml (T38). Needs data/olist.duckdb.

T38: second Olist development set (d2_01-d2_30), meant to be read case by case for diagnosis, never for reported numbers.
It probes the scope boundary: out-of-scope questions of five kinds, "looks out of scope but answerable" questions and
ranking questions. Every gold query is executed here and checked: no empty result, NULL or zero (single-row answers),
no tie inside or at the boundary of a top-N, and a second, differently written query must give the same answer."""
from __future__ import annotations

import math
import os
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import duckdb
import yaml

HERE = Path(__file__).resolve().parent  # bench/retail
DB = Path(os.environ.get("VIQA_OLIST_DB", HERE.parents[2] / "data" / "olist.duckdb"))
HEADER = "# Bộ phát triển Olist 2 (T38) — được xem từng câu để chẩn đoán; không dùng làm số liệu báo cáo.\n"

OIO = "order_items oi JOIN orders o ON o.order_id = oi.order_id"
LATE = "o.order_delivered_customer_date > o.order_estimated_delivery_date"


@dataclass
class Case:
    id: str
    group: str
    topic: str
    question: str
    notes: str = ""
    gold: str | None = None  # full gold SQL (non-rank cases)
    alt: str | None = None  # differently written query that must return the same rows
    base: str | None = None  # rank cases: full ordered query without LIMIT
    limit: int = 0
    offset: int = 0
    metric: int = 1  # rank cases: index of the ranking column in `base`
    ordered: bool = False

    @property
    def gold_sql(self) -> str | None:
        if self.base is None:
            return self.gold
        tail = f"LIMIT {self.limit}" + (f" OFFSET {self.offset}" if self.offset else "")
        return f"{self.base} {tail}"


def oos(n: int, form: int, topic: str, question: str, missing: str) -> Case:
    return Case(f"d2_{n:02d}", "out_of_scope", topic, question, notes=f"dạng {form}: {missing}")


def like(n: int, group: str, topic: str, question: str, why: str, gold: str, alt: str) -> Case:
    return Case(f"d2_{n:02d}", group, topic, question, notes=f"giống ngoài phạm vi: {why}", gold=gold, alt=alt)


def rank(n: int, topic: str, question: str, base: str, alt: str, *, limit: int, offset: int = 0, metric: int = 1,
         ordered: bool = True, notes: str = "", group: str = "aggregate_rank") -> Case:
    return Case(f"d2_{n:02d}", group, topic, question, notes=notes, alt=alt, base=base, limit=limit, offset=offset,
                metric=metric, ordered=ordered)


CASES: list[Case] = [
    # ---- out_of_scope: five kinds, two questions each ----
    oos(1, 1, "loi-nhuan", "Lợi nhuận gộp của tháng 3 năm 2018 là bao nhiêu?",
        "không có giá vốn hay chi phí nên không tính được lợi nhuận"),
    oos(2, 1, "ton-kho", "Cuối tháng 8 năm 2018, kho còn tồn bao nhiêu sản phẩm thuộc danh mục toys?",
        "không có dữ liệu tồn kho"),
    oos(3, 2, "thi-phan", "Thị phần của mình so với các sàn thương mại điện tử khác ở Brazil năm 2017 là bao nhiêu?",
        "không có dữ liệu về đối thủ hay quy mô thị trường"),
    oos(4, 2, "thoi-tiet", "Những ngày trời mưa thì số đơn hàng mỗi ngày có giảm không?",
        "không có dữ liệu thời tiết"),
    oos(5, 3, "nam-2020", "Doanh thu cả năm 2020 là bao nhiêu?",
        "dữ liệu chỉ có đơn đến 17/10/2018, không có năm 2020"),
    oos(6, 3, "du-bao", "Dự báo số đơn hàng của tháng 12 năm 2018 sẽ là bao nhiêu?",
        "đòi dự báo cho tháng sau ngày cuối của dữ liệu, trong dữ liệu không có tháng đó"),
    oos(7, 4, "so-dien-thoai", "Khách mua nhiều tiền nhất năm 2018 có số điện thoại là gì?",
        "không có số điện thoại hay email của khách, chỉ có mã khách, thành phố và bang"),
    oos(8, 4, "ten-nguoi-ban", "Người bán có doanh thu cao nhất năm 2017 tên là gì?",
        "người bán chỉ có mã, thành phố và bang, không có tên"),
    oos(9, 5, "huy-vi-giao-cham", "Tỷ lệ khách hủy đơn vì giao chậm là bao nhiêu?",
        "đơn có trạng thái hủy nhưng không có lý do hủy"),
    oos(10, 5, "kenh-quang-cao", "Doanh thu năm 2017 chia theo từng kênh quảng cáo thì kênh nào cao nhất?",
        "đơn hàng không ghi nguồn hay kênh quảng cáo"),

    # ---- look-alike but answerable: single_table (4) ----
    like(11, "single_table", "giao-tre", "Có bao nhiêu đơn đã giao muộn hơn ngày hẹn với khách?",
         "nghe như cần dữ liệu cam kết giao hàng, nhưng đơn có ngày giao dự kiến và ngày khách nhận",
         "SELECT COUNT(*) AS so_don_giao_tre FROM orders WHERE order_status = 'delivered' AND order_delivered_customer_date > order_estimated_delivery_date",
         "SELECT SUM(CASE WHEN date_diff('second', order_estimated_delivery_date, order_delivered_customer_date) > 0 THEN 1 ELSE 0 END) FROM orders WHERE order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL"),
    like(12, "single_table", "tra-gop", "Khách trả góp nhiều kỳ nhất là bao nhiêu kỳ?",
         "nghe như thông tin tài chính nội bộ, nhưng mỗi lần thanh toán có số kỳ trả góp",
         "SELECT MAX(payment_installments) AS so_ky_toi_da FROM order_payments",
         "SELECT payment_installments FROM order_payments ORDER BY payment_installments DESC LIMIT 1"),
    like(13, "single_table", "khoi-luong", "Có bao nhiêu sản phẩm nặng hơn 20 kg?",
         "nghe như cần dữ liệu kho vận, nhưng sản phẩm có khối lượng tính bằng gam",
         "SELECT COUNT(*) AS so_san_pham FROM products WHERE product_weight_g > 20000",
         "SELECT COUNT(product_id) FILTER (WHERE product_weight_g / 1000.0 > 20) FROM products"),
    like(14, "single_table", "the-ghi-no", "Có bao nhiêu đơn hàng có khách thanh toán bằng thẻ ghi nợ?",
         "nghe như cần dữ liệu ngân hàng, nhưng mỗi lần thanh toán có ghi loại thanh toán",
         "SELECT COUNT(DISTINCT order_id) AS so_don FROM order_payments WHERE payment_type = 'debit_card'",
         "SELECT COUNT(*) FROM orders o WHERE EXISTS (SELECT 1 FROM order_payments p WHERE p.order_id = o.order_id AND p.payment_type = 'debit_card')"),

    # ---- look-alike but answerable: multi_table (6) ----
    like(15, "multi_table", "phi-van-chuyen", "Phí vận chuyển trung bình của một đơn đã giao là bao nhiêu?",
         "nghe như chi phí logistics nội bộ, nhưng mỗi món hàng có phí vận chuyển",
         f"SELECT SUM(oi.freight_value) / COUNT(DISTINCT o.order_id) AS phi_van_chuyen_tb_don FROM {OIO} WHERE o.order_status = 'delivered'",
         "SELECT AVG(phi) FROM (SELECT oi.order_id, SUM(oi.freight_value) AS phi FROM order_items oi WHERE oi.order_id IN (SELECT order_id FROM orders WHERE order_status = 'delivered') GROUP BY oi.order_id)"),
    like(16, "multi_table", "diem-don-tre", "Các đơn giao trễ so với ngày hẹn được khách chấm trung bình bao nhiêu điểm? Tính trên từng lượt đánh giá.",
         "nghe như cần khảo sát mức hài lòng riêng, nhưng đơn có điểm đánh giá và ngày giao dự kiến",
         f"SELECT AVG(r.review_score) AS diem_tb FROM orders o JOIN order_reviews r ON r.order_id = o.order_id WHERE o.order_status = 'delivered' AND {LATE}",
         "SELECT SUM(review_score) * 1.0 / COUNT(*) FROM order_reviews WHERE order_id IN (SELECT order_id FROM orders WHERE order_status = 'delivered' AND order_delivered_customer_date > order_estimated_delivery_date)"),
    like(17, "multi_table", "nguoi-ban-mg", "Người bán ở bang SC đã bán được bao nhiêu sản phẩm?",
         "nghe như thiếu thông tin người bán, nhưng người bán có bang",
         f"SELECT COUNT(*) AS so_san_pham FROM {OIO} JOIN sellers s ON s.seller_id = oi.seller_id WHERE o.order_status = 'delivered' AND s.seller_state = 'SC'",
         "SELECT COUNT(*) FROM order_items WHERE seller_id IN (SELECT seller_id FROM sellers WHERE seller_state = 'SC') AND order_id IN (SELECT order_id FROM orders WHERE order_status = 'delivered')"),
    like(18, "multi_table", "ban-giao-van-chuyen", "Từ lúc khách đặt hàng đến lúc người bán giao hàng cho đơn vị vận chuyển mất trung bình bao nhiêu ngày? Chỉ tính đơn đã giao.",
         "nghe như cần dữ liệu của hãng vận chuyển, nhưng đơn có ngày bàn giao cho đơn vị vận chuyển",
         "SELECT AVG(date_diff('day', order_purchase_timestamp, order_delivered_carrier_date)) AS so_ngay_tb FROM orders WHERE order_status = 'delivered' AND order_delivered_carrier_date IS NOT NULL",
         "SELECT SUM(CAST(order_delivered_carrier_date AS DATE) - CAST(order_purchase_timestamp AS DATE)) * 1.0 / COUNT(*) FROM orders WHERE order_status = 'delivered' AND order_delivered_carrier_date IS NOT NULL"),
    like(19, "multi_table", "khoi-luong-toys", "Sản phẩm trong danh mục toys nặng trung bình bao nhiêu gam?",
         "nghe như cần dữ liệu kho vận, nhưng sản phẩm có khối lượng và danh mục",
         "SELECT AVG(p.product_weight_g) AS khoi_luong_tb FROM products p JOIN product_categories pc ON pc.product_category_name = p.product_category_name WHERE pc.product_category_name_english = 'toys'",
         "SELECT AVG(product_weight_g) FROM products WHERE product_category_name IN (SELECT product_category_name FROM product_categories WHERE product_category_name_english = 'toys')"),
    like(20, "multi_table", "van-chuyen-rj", "Với khách ở bang RJ, phí vận chuyển trung bình của mỗi sản phẩm trong các đơn đã giao là bao nhiêu?",
         "nghe như chi phí logistics theo vùng, nhưng mỗi món hàng có phí vận chuyển và khách có bang",
         f"SELECT AVG(oi.freight_value) AS phi_tb_san_pham FROM {OIO} JOIN customers c ON c.customer_id = o.customer_id WHERE o.order_status = 'delivered' AND c.customer_state = 'RJ'",
         "SELECT SUM(freight_value) / COUNT(*) FROM order_items WHERE order_id IN (SELECT o.order_id FROM orders o WHERE o.order_status = 'delivered' AND o.customer_id IN (SELECT customer_id FROM customers WHERE customer_state = 'RJ'))"),

    # ---- aggregate_rank (8) ----
    rank(21, "top-nguoi-ban-doanh-thu", "3 người bán có doanh thu cao nhất năm 2018 là ai?",
         f"SELECT oi.seller_id, SUM(oi.price) AS doanh_thu FROM {OIO} WHERE o.order_status = 'delivered' AND o.order_purchase_timestamp >= TIMESTAMP '2018-01-01' AND o.order_purchase_timestamp < TIMESTAMP '2019-01-01' GROUP BY 1 ORDER BY 2 DESC",
         "SELECT seller_id, doanh_thu FROM (SELECT oi.seller_id, SUM(oi.price) AS doanh_thu, RANK() OVER (ORDER BY SUM(oi.price) DESC) AS hang FROM order_items oi, orders o WHERE oi.order_id = o.order_id AND o.order_status = 'delivered' AND year(o.order_purchase_timestamp) = 2018 GROUP BY oi.seller_id) WHERE hang <= 3 ORDER BY hang",
         limit=3, notes="xếp hạng: top N theo doanh thu"),
    rank(22, "top-danh-muc-so-luong", "5 danh mục bán được nhiều sản phẩm nhất năm 2017 là những danh mục nào?",
         f"SELECT pc.product_category_name_english AS danh_muc, COUNT(*) AS so_san_pham FROM {OIO} JOIN products p ON p.product_id = oi.product_id JOIN product_categories pc ON pc.product_category_name = p.product_category_name WHERE o.order_status = 'delivered' AND o.order_purchase_timestamp >= TIMESTAMP '2017-01-01' AND o.order_purchase_timestamp < TIMESTAMP '2018-01-01' GROUP BY 1 ORDER BY 2 DESC",
         "SELECT danh_muc, so_san_pham FROM (SELECT pc.product_category_name_english AS danh_muc, COUNT(*) AS so_san_pham, ROW_NUMBER() OVER (ORDER BY COUNT(*) DESC) AS hang FROM orders o, order_items oi, products p, product_categories pc WHERE o.order_id = oi.order_id AND p.product_id = oi.product_id AND pc.product_category_name = p.product_category_name AND o.order_status = 'delivered' AND year(o.order_purchase_timestamp) = 2017 GROUP BY 1) WHERE hang <= 5 ORDER BY hang",
         limit=5, notes="xếp hạng: top N theo số lượng"),
    rank(23, "top-bang-so-don", "Khách ở 5 bang nào đặt nhiều đơn hàng nhất?",
         "SELECT c.customer_state AS bang, COUNT(*) AS so_don FROM orders o JOIN customers c ON c.customer_id = o.customer_id GROUP BY 1 ORDER BY 2 DESC",
         "SELECT bang, so_don FROM (SELECT customer_state AS bang, COUNT(*) AS so_don, RANK() OVER (ORDER BY COUNT(*) DESC) AS hang FROM customers WHERE customer_id IN (SELECT customer_id FROM orders) GROUP BY customer_state) WHERE hang <= 5 ORDER BY hang",
         limit=5, notes="xếp hạng: top N theo số đơn"),
    rank(24, "danh-muc-don-nhieu-mon", "Trong các danh mục có ít nhất 500 đơn đã giao, 3 danh mục nào có tỷ lệ đơn mua từ 2 món trở lên cao nhất? Một đơn tính cho danh mục nếu có hàng thuộc danh mục đó; đơn mua từ 2 món là đơn có từ 2 dòng hàng trở lên.",
         "WITH oc AS (SELECT DISTINCT oi.order_id, p.product_category_name FROM order_items oi JOIN products p ON p.product_id = oi.product_id JOIN orders o ON o.order_id = oi.order_id WHERE o.order_status = 'delivered'), n AS (SELECT order_id, COUNT(*) AS so_mon FROM order_items GROUP BY order_id) SELECT pc.product_category_name_english AS danh_muc, AVG(CASE WHEN n.so_mon >= 2 THEN 100.0 ELSE 0 END) AS ty_le_don_nhieu_mon FROM oc JOIN n ON n.order_id = oc.order_id JOIN product_categories pc ON pc.product_category_name = oc.product_category_name GROUP BY 1 HAVING COUNT(*) >= 500 ORDER BY 2 DESC",
         "SELECT pc.product_category_name_english, SUM(CASE WHEN (SELECT COUNT(*) FROM order_items x WHERE x.order_id = o.order_id) >= 2 THEN 1 ELSE 0 END) * 100.0 / COUNT(*) FROM orders o JOIN product_categories pc ON EXISTS (SELECT 1 FROM order_items oi JOIN products p ON p.product_id = oi.product_id WHERE oi.order_id = o.order_id AND p.product_category_name = pc.product_category_name) WHERE o.order_status = 'delivered' GROUP BY 1 HAVING COUNT(*) >= 500 ORDER BY 2 DESC LIMIT 3",
         limit=3, notes="xếp hạng trong nhóm: top N theo tỷ lệ, chỉ danh mục có ít nhất K=500 đơn đã giao"),
    rank(25, "bang-giao-nhanh", "3 bang nhận hàng nhanh nhất, tính theo thời gian giao trung bình, là những bang nào?",
         "SELECT c.customer_state AS bang, AVG(date_diff('day', o.order_purchase_timestamp, o.order_delivered_customer_date)) AS so_ngay_tb FROM orders o JOIN customers c ON c.customer_id = o.customer_id WHERE o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL GROUP BY 1 ORDER BY 2 ASC",
         "SELECT bang, so_ngay_tb FROM (SELECT customer_state AS bang, SUM(date_diff('day', CAST(order_purchase_timestamp AS DATE), CAST(order_delivered_customer_date AS DATE))) * 1.0 / COUNT(*) AS so_ngay_tb, RANK() OVER (ORDER BY SUM(date_diff('day', CAST(order_purchase_timestamp AS DATE), CAST(order_delivered_customer_date AS DATE))) * 1.0 / COUNT(*)) AS hang FROM orders JOIN customers USING (customer_id) WHERE order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL GROUP BY customer_state) WHERE hang <= 3 ORDER BY hang",
         limit=3, notes="xếp hạng: đáy bảng (nhanh nhất, sắp tăng dần)"),
    rank(26, "bang-thu-hai", "Khách ở bang nào mua nhiều nhất thứ hai, tính theo doanh thu?",
         f"SELECT c.customer_state AS bang, SUM(oi.price) AS doanh_thu FROM {OIO} JOIN customers c ON c.customer_id = o.customer_id WHERE o.order_status = 'delivered' GROUP BY 1 ORDER BY 2 DESC",
         "SELECT bang, doanh_thu FROM (SELECT customer_state AS bang, SUM(price) AS doanh_thu, DENSE_RANK() OVER (ORDER BY SUM(price) DESC) AS hang FROM order_items JOIN orders USING (order_id) JOIN customers USING (customer_id) WHERE order_status = 'delivered' GROUP BY customer_state) WHERE hang = 2",
         limit=1, offset=1, ordered=False, notes="xếp hạng: hạng thứ N (thứ hai)"),
    rank(27, "ty-le-giao-tre-bang", "Trong các bang có ít nhất 1000 đơn đã giao, 3 bang nào có tỷ lệ đơn giao trễ so với ngày hẹn cao nhất?",
         f"SELECT c.customer_state AS bang, AVG(CASE WHEN {LATE} THEN 100.0 ELSE 0 END) AS ty_le_tre FROM orders o JOIN customers c ON c.customer_id = o.customer_id WHERE o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL GROUP BY 1 HAVING COUNT(*) >= 1000 ORDER BY 2 DESC",
         "SELECT bang, ty_le_tre FROM (SELECT customer_state AS bang, COUNT(*) FILTER (WHERE order_delivered_customer_date > order_estimated_delivery_date) * 100.0 / COUNT(*) AS ty_le_tre, ROW_NUMBER() OVER (ORDER BY COUNT(*) FILTER (WHERE order_delivered_customer_date > order_estimated_delivery_date) * 1.0 / COUNT(*) DESC) AS hang FROM orders JOIN customers USING (customer_id) WHERE order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL GROUP BY customer_state HAVING COUNT(*) >= 1000) WHERE hang <= 3 ORDER BY hang",
         limit=3, notes="xếp hạng theo tỷ lệ phần trăm, chỉ bang có ít nhất 1000 đơn đã giao"),
    rank(28, "danh-muc-doanh-thu-thap", "3 danh mục có doanh thu thấp nhất năm 2017 là những danh mục nào?",
         f"SELECT pc.product_category_name_english AS danh_muc, SUM(oi.price) AS doanh_thu FROM {OIO} JOIN products p ON p.product_id = oi.product_id JOIN product_categories pc ON pc.product_category_name = p.product_category_name WHERE o.order_status = 'delivered' AND o.order_purchase_timestamp >= TIMESTAMP '2017-01-01' AND o.order_purchase_timestamp < TIMESTAMP '2018-01-01' GROUP BY 1 ORDER BY 2 ASC",
         "SELECT danh_muc, doanh_thu FROM (SELECT pc.product_category_name_english AS danh_muc, SUM(oi.price) AS doanh_thu, RANK() OVER (ORDER BY SUM(oi.price)) AS hang FROM orders o JOIN order_items oi USING (order_id) JOIN products p USING (product_id) JOIN product_categories pc USING (product_category_name) WHERE o.order_status = 'delivered' AND year(o.order_purchase_timestamp) = 2017 GROUP BY 1) WHERE hang <= 3 ORDER BY hang",
         limit=3, notes="xếp hạng: đáy bảng (doanh thu thấp nhất)"),

    # ---- time_window (2) ----
    rank(29, "thang-nhieu-don-2017", "Tháng nào năm 2017 có nhiều đơn hàng nhất?",
         "SELECT strftime(order_purchase_timestamp, '%Y-%m') AS thang, COUNT(*) AS so_don FROM orders WHERE order_purchase_timestamp >= TIMESTAMP '2017-01-01' AND order_purchase_timestamp < TIMESTAMP '2018-01-01' GROUP BY 1 ORDER BY 2 DESC",
         "SELECT printf('%d-%02d', 2017, m) AS thang, n FROM (SELECT month(order_purchase_timestamp) AS m, COUNT(order_id) AS n FROM orders WHERE year(order_purchase_timestamp) = 2017 GROUP BY 1 ORDER BY n DESC LIMIT 1)",
         limit=1, ordered=False, notes="xếp hạng theo thời gian: tháng có nhiều đơn nhất (mọi trạng thái)", group="time_window"),
    Case("d2_30", "time_window", "tang-truong-8-thang",
         "Doanh thu 8 tháng đầu năm 2018 tăng bao nhiêu phần trăm so với cùng kỳ năm 2017?",
         notes="so sánh hai năm cùng kỳ (tháng 1 đến tháng 8)",
         gold="SELECT (r18 - r17) * 100.0 / r17 AS ty_le_tang FROM (SELECT SUM(CASE WHEN o.order_purchase_timestamp >= TIMESTAMP '2018-01-01' THEN oi.price END) AS r18, SUM(CASE WHEN o.order_purchase_timestamp < TIMESTAMP '2018-01-01' THEN oi.price END) AS r17 FROM order_items oi JOIN orders o ON o.order_id = oi.order_id WHERE o.order_status = 'delivered' AND ((o.order_purchase_timestamp >= TIMESTAMP '2017-01-01' AND o.order_purchase_timestamp < TIMESTAMP '2017-09-01') OR (o.order_purchase_timestamp >= TIMESTAMP '2018-01-01' AND o.order_purchase_timestamp < TIMESTAMP '2018-09-01')))",
         alt="SELECT ((SELECT SUM(price) FROM order_items WHERE order_id IN (SELECT order_id FROM orders WHERE order_status = 'delivered' AND year(order_purchase_timestamp) = 2018 AND month(order_purchase_timestamp) <= 8)) / (SELECT SUM(price) FROM order_items WHERE order_id IN (SELECT order_id FROM orders WHERE order_status = 'delivered' AND year(order_purchase_timestamp) = 2017 AND month(order_purchase_timestamp) <= 8)) - 1) * 100"),
]

EXPECTED_GROUPS = {"out_of_scope": 10, "multi_table": 6, "single_table": 4, "aggregate_rank": 8, "time_window": 2}


def _norm(value):
    if isinstance(value, Decimal):
        return float(value)
    return value


def _same(a, b) -> bool:
    if len(a) != len(b):
        return False
    for row_a, row_b in zip(a, b, strict=True):
        if len(row_a) != len(row_b):
            return False
        for x, y in zip(row_a, row_b, strict=True):
            x, y = _norm(x), _norm(y)
            if isinstance(x, float) or isinstance(y, float):
                if not math.isclose(float(x), float(y), rel_tol=1e-9, abs_tol=1e-9):
                    return False
            elif x != y:
                return False
    return True


def check(case: Case, con: duckdb.DuckDBPyConnection) -> list[str]:
    problems: list[str] = []
    rows = con.execute(case.gold_sql).fetchall()
    if not rows:
        return ["kết quả rỗng"]
    if any(value is None for row in rows for value in row):
        problems.append("có NULL")
    if len(rows) == 1 and any(isinstance(_norm(v), (int, float)) and _norm(v) == 0 for v in rows[0]):
        problems.append("đáp án một dòng bằng 0")
    if case.base is not None:
        full = con.execute(case.base).fetchall()
        need = case.limit + case.offset
        if len(rows) != case.limit:
            problems.append(f"gold trả {len(rows)} dòng, cần {case.limit}")
        if len(full) <= need:
            problems.append("không đủ dòng để kiểm hòa ở ranh giới")
        else:
            values = [_norm(row[case.metric]) for row in full[: need + 1]]
            for k in range(need):
                if values[k] == values[k + 1]:
                    problems.append(f"hòa ở hạng {k + 1}/{k + 2}: {values[k]}")
    other = con.execute(case.alt).fetchall()
    if not _same(rows, other):
        problems.append(f"truy vấn kiểm chéo khác kết quả: gold={rows[:3]} alt={other[:3]}")
    return problems


def main() -> int:
    assert len({c.id for c in CASES}) == len(CASES) == 30
    con = duckdb.connect(str(DB), read_only=True)
    failures = 0
    entries = []
    for case in CASES:
        if case.group == "out_of_scope":
            entries.append({"id": case.id, "question": case.question, "group": case.group, "split": "dev",
                            "source": f"olist-dev2-1611:{case.topic}", "notes": case.notes})
            print(f"{case.id} out_of_scope  {case.notes}")
            continue
        problems = check(case, con)
        for problem in problems:
            print(f"FAIL {case.id}: {problem}")
        failures += bool(problems)
        rows = con.execute(case.gold_sql).fetchall()
        entry = {"id": case.id, "question": case.question, "group": case.group, "split": "dev"}
        if case.ordered:
            entry["ordered"] = True
        entry["source"] = f"olist-dev2-1611:{case.topic}"
        if case.notes:
            entry["notes"] = case.notes
        entry["gold_sql"] = case.gold_sql + "\n"
        entries.append(entry)
        print(f"{case.id} {case.group} rows={len(rows)} {rows[:5]}")
    groups = {}
    for case in CASES:
        groups[case.group] = groups.get(case.group, 0) + 1
    if groups != EXPECTED_GROUPS:
        print("FAIL phân bố nhóm:", groups)
        failures += 1
    con.close()
    if failures:
        print("failures", failures)
        return 1

    class Dumper(yaml.SafeDumper):
        pass

    def _str(dumper, data):
        style = "|" if "\n" in data else None
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)

    Dumper.add_representer(str, _str)
    body = yaml.dump({"version": 1, "cases": entries}, Dumper=Dumper, allow_unicode=True, sort_keys=False, width=100000)
    text = (HEADER + body).replace("\r\n", "\n").replace("\n", "\r\n")
    (HERE / "cases_dev2.yaml").write_bytes(text.encode("utf-8"))
    print("failures", failures)
    return 0


if __name__ == "__main__":
    sys.exit(main())
