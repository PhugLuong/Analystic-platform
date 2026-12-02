# ruff: noqa: E501  (case table: one question and its gold SQL per line)
"""Regenerate bench/bird/<db>/cases.yaml (T03b). Needs data/bird/<db>.duckdb from `python -m viqa.datasets.bird`.

T03b/T30/T33: Vietnamese BIRD-derived test cases for superstore, car_retails, regional_sales and retail_world, gold SQL written for the
normalized names of the upload path (DuckDB). Every gold query is executed here; empty/NULL results fail."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import duckdb
import yaml

OUT = Path(__file__).resolve().parent  # bench/bird
BIRD = Path(os.environ.get("VIQA_BIRD_DIR", OUT.parents[2] / "data" / "bird"))  # ../data/bird next to the repo

ALL = ("(SELECT * FROM central_superstore UNION ALL SELECT * FROM east_superstore "
       "UNION ALL SELECT * FROM south_superstore UNION ALL SELECT * FROM west_superstore)")
P = "JOIN people p ON p.customer_id = s.customer_id AND p.region = s.region"
PR = "JOIN product pr ON pr.product_id = s.product_id AND pr.region = s.region"

SUPERSTORE = [
    ("bird:3", "Khách hàng Aimee Bixby đã đặt bao nhiêu đơn hàng?",
     f"SELECT COUNT(DISTINCT s.order_id) FROM {ALL} s {P} WHERE p.customer_name = 'Aimee Bixby'"),
    ("bird:2", "Trong các đơn của Aimee Bixby, có bao nhiêu đơn giao bằng hình thức Standard Class?",
     f"SELECT COUNT(DISTINCT s.order_id) FROM {ALL} s {P} WHERE p.customer_name = 'Aimee Bixby' AND s.ship_mode = 'Standard Class'"),
    ("bird:5", "Có bao nhiêu đơn của Aimee Bixby chứa ít nhất một sản phẩm thuộc danh mục Furniture?",
     f"SELECT COUNT(DISTINCT s.order_id) FROM {ALL} s {P} {PR} WHERE p.customer_name = 'Aimee Bixby' AND pr.category = 'Furniture'"),
    ("bird:7", "Vùng Central đã bán tổng cộng bao nhiêu chiếc Telescoping Adjustable Floor Lamp?",
     f"SELECT SUM(s.quantity) FROM central_superstore s {PR} WHERE pr.product_name = 'Telescoping Adjustable Floor Lamp'"),
    ("bird:9", "Trong số khách đã mua Telescoping Adjustable Floor Lamp, bao nhiêu khách thuộc phân khúc Consumer?",
     f"SELECT COUNT(DISTINCT s.customer_id) FROM {ALL} s {P} {PR} WHERE pr.product_name = 'Telescoping Adjustable Floor Lamp' AND p.segment = 'Consumer'"),
    ("bird:11", "Aimee Bixby đã mua sản phẩm Xerox 1952 trong bao nhiêu đơn hàng?",
     f"SELECT COUNT(DISTINCT s.order_id) FROM {ALL} s {P} {PR} WHERE p.customer_name = 'Aimee Bixby' AND pr.product_name = 'Xerox 1952'"),
    ("bird:14", "Năm 2013 vùng East bán được bao nhiêu sản phẩm khác nhau thuộc nhóm hàng Art?",
     f"SELECT COUNT(DISTINCT s.product_id) FROM east_superstore s {PR} WHERE pr.sub_category = 'Art' AND year(s.order_date) = 2013"),
    ("bird:26", "Tổng lợi nhuận thu được từ khách hàng Patrick Gardner ở vùng Central là bao nhiêu?",
     f"SELECT SUM(s.profit) FROM central_superstore s {P} WHERE p.customer_name = 'Patrick Gardner'"),
    ("bird:48", "Năm 2015 khách hàng Maxwell Schwartz đặt bao nhiêu đơn hàng?",
     f"SELECT COUNT(DISTINCT s.order_id) FROM {ALL} s {P} WHERE p.customer_name = 'Maxwell Schwartz' AND year(s.order_date) = 2015"),
    ("bird:50", "Tổng lợi nhuận của sản phẩm Cisco SPA301 trên tất cả các vùng là bao nhiêu?",
     f"SELECT SUM(s.profit) FROM {ALL} s {PR} WHERE pr.product_name = 'Cisco SPA301'"),
    ("bird:58", "Ở vùng South, có bao nhiêu đơn hàng giao bằng First Class có sản phẩm thuộc danh mục Furniture?",
     f"SELECT COUNT(DISTINCT s.order_id) FROM south_superstore s {PR} WHERE s.ship_mode = 'First Class' AND pr.category = 'Furniture'"),
    ("bird:68", "Doanh số của danh mục Furniture ở vùng East trong năm 2016 là bao nhiêu?",
     f"SELECT SUM(s.sales) FROM east_superstore s {PR} WHERE pr.category = 'Furniture' AND year(s.order_date) = 2016"),
    ("bird:71", "Số khách hàng ở bang Texas gấp bao nhiêu phần trăm số khách hàng ở bang Indiana?",
     "SELECT COUNT(DISTINCT customer_id) FILTER (WHERE state = 'Texas') * 100.0 / "
     "COUNT(DISTINCT customer_id) FILTER (WHERE state = 'Indiana') FROM people"),
    ("bird:76", "Tổng doanh số vùng East trừ đi tổng doanh số vùng West thì được bao nhiêu?",
     "SELECT (SELECT SUM(sales) FROM east_superstore) - (SELECT SUM(sales) FROM west_superstore)"),
    ("bird:80", "Năm 2016, khách hàng doanh nghiệp (Corporate) nào ở bang Rhode Island đặt nhiều đơn nhất tại vùng East?",
     f"SELECT p.customer_name FROM east_superstore s {P} WHERE p.segment = 'Corporate' AND p.state = 'Rhode Island' "
     "AND year(s.order_date) = 2016 GROUP BY p.customer_name ORDER BY COUNT(DISTINCT s.order_id) DESC LIMIT 1"),
    ("bird:84", "Có bao nhiêu đơn hàng có dòng hàng số lượng lớn hơn 5 và được giao bằng First Class?",
     f"SELECT COUNT(DISTINCT order_id) FROM {ALL} s WHERE quantity > 5 AND ship_mode = 'First Class'"),
    ("bird:94", "Ở vùng East có bao nhiêu dòng hàng thuộc danh mục Furniture được giao bằng Standard Class?",
     f"SELECT COUNT(*) FROM east_superstore s {PR} WHERE pr.category = 'Furniture' AND s.ship_mode = 'Standard Class'"),
    ("bird:98", "Vùng Central có bao nhiêu đơn hàng do khách sống ở bang Texas đặt?",
     f"SELECT COUNT(DISTINCT s.order_id) FROM central_superstore s {P} WHERE p.state = 'Texas'"),
    ("bird:102", "Trong các dòng hàng Furniture của vùng Central được giao năm 2013, bao nhiêu phần trăm giao bằng First Class?",
     f"SELECT AVG(CASE WHEN s.ship_mode = 'First Class' THEN 100.0 ELSE 0 END) FROM central_superstore s {PR} "
     "WHERE pr.category = 'Furniture' AND year(s.ship_date) = 2013"),
    ("bird:107", "Tổng lợi nhuận từ các khách hàng ở thành phố Houston, bang Texas trong vùng Central là bao nhiêu?",
     f"SELECT SUM(s.profit) FROM central_superstore s {P} WHERE p.city = 'Houston' AND p.state = 'Texas'"),
    ("bird:115", "Với các khách hàng ở bang Indiana, bao nhiêu phần trăm dòng hàng của họ ở vùng Central không được giảm giá?",
     f"SELECT AVG(CASE WHEN s.discount = 0 THEN 100.0 ELSE 0 END) FROM central_superstore s {P} WHERE p.state = 'Indiana'"),
    ("pattern:group", "Tổng doanh số của từng vùng, xếp từ cao xuống thấp.",
     f"SELECT region, SUM(sales) AS doanh_so FROM {ALL} s GROUP BY region ORDER BY doanh_so DESC"),
    ("pattern:group", "Lợi nhuận theo từng danh mục sản phẩm trên toàn bộ các vùng.",
     f"SELECT pr.category, SUM(s.profit) AS loi_nhuan FROM {ALL} s {PR} GROUP BY pr.category ORDER BY loi_nhuan DESC"),
    ("pattern:topn", "5 sản phẩm có doanh số cao nhất trên toàn hệ thống là những sản phẩm nào?",
     f"SELECT pr.product_name, SUM(s.sales) AS doanh_so FROM {ALL} s {PR} GROUP BY pr.product_name ORDER BY doanh_so DESC LIMIT 5"),
    ("pattern:trend", "Số đơn hàng theo từng năm (theo ngày đặt hàng).",
     f"SELECT year(order_date) AS nam, COUNT(DISTINCT order_id) AS so_don FROM {ALL} s GROUP BY nam ORDER BY nam"),
    ("pattern:topn", "Phân khúc khách hàng nào mang lại lợi nhuận cao nhất?",
     f"SELECT p.segment FROM {ALL} s {P} GROUP BY p.segment ORDER BY SUM(s.profit) DESC LIMIT 1"),
    ("pattern:topn", "Hình thức vận chuyển nào được dùng cho nhiều đơn hàng nhất?",
     f"SELECT ship_mode FROM {ALL} s GROUP BY ship_mode ORDER BY COUNT(DISTINCT order_id) DESC LIMIT 1"),
    ("pattern:ratio", "Tỷ suất lợi nhuận (lợi nhuận chia doanh số, tính theo %) của từng danh mục sản phẩm.",
     f"SELECT pr.category, SUM(s.profit) * 100.0 / SUM(s.sales) AS ty_suat FROM {ALL} s {PR} GROUP BY pr.category ORDER BY ty_suat DESC"),
    ("pattern:topn", "Ở vùng West, 6 nhóm hàng (sub-category) nào có mức giảm giá trung bình cao nhất?",
     f"SELECT pr.sub_category, AVG(s.discount) AS giam_gia_tb FROM west_superstore s {PR} GROUP BY pr.sub_category "
     "ORDER BY giam_gia_tb DESC LIMIT 6"),
    ("pattern:group", "Số khách hàng khác nhau của từng phân khúc.",
     "SELECT segment, COUNT(DISTINCT customer_id) AS so_khach FROM people GROUP BY segment ORDER BY so_khach DESC"),
]

OD = "JOIN orders o ON o.order_number = d.order_number"
PD = "JOIN products pr ON pr.product_code = d.product_code"
CAR = [
    ("bird:0", "Mỗi quốc gia có bao nhiêu khách hàng?",
     "SELECT country, COUNT(*) AS so_khach FROM customers GROUP BY country ORDER BY so_khach DESC, country"),
    ("bird:4", "Văn phòng ở Sydney có bao nhiêu nhân viên?",
     "SELECT COUNT(*) FROM employees e JOIN offices f ON f.office_code = e.office_code WHERE f.city = 'Sydney'"),
    ("bird:6", "Từ năm 2003 đến hết năm 2005, số tiền thanh toán trung bình mỗi năm, khoản thanh toán lớn nhất và nhỏ nhất là bao nhiêu?",
     "SELECT SUM(amount) / 3, MAX(amount), MIN(amount) FROM payments WHERE payment_date BETWEEN '2003-01-01' AND '2005-12-31'"),
    ("bird:8", "Năm 2004 khách hàng Euro+ Shopping Channel đã thanh toán bao nhiêu lần?",
     "SELECT COUNT(*) FROM payments p JOIN customers c ON c.customer_number = p.customer_number "
     "WHERE c.customer_name = 'Euro+ Shopping Channel' AND year(p.payment_date) = 2004"),
    ("bird:13", "Có bao nhiêu đơn hàng bị hủy (Cancelled) có ít nhất một dòng hàng trị giá trên 4000?",
     f"SELECT COUNT(DISTINCT d.order_number) FROM orderdetails d {OD} WHERE d.quantity_ordered * d.price_each > 4000 AND o.status = 'Cancelled'"),
    ("bird:15", "Tổng giá trị của các đơn hàng bị hủy là bao nhiêu?",
     f"SELECT SUM(d.quantity_ordered * d.price_each) FROM orderdetails d {OD} WHERE o.status = 'Cancelled'"),
    ("bird:16", "Tổng giá trị (số lượng nhân đơn giá) của mọi dòng hàng thuộc dòng sản phẩm Motorcycles, tính cả đơn đã hủy, là bao nhiêu?",
     f"SELECT SUM(d.quantity_ordered * d.price_each) FROM orderdetails d {PD} WHERE pr.product_line = 'Motorcycles'"),
    ("bird:17", "Có bao nhiêu đơn hàng có mua sản phẩm thuộc dòng Planes?",
     f"SELECT COUNT(DISTINCT d.order_number) FROM orderdetails d {PD} WHERE pr.product_line = 'Planes'"),
    ("bird:19", "Trong năm 2005, tính riêng phần hàng của nhà cung cấp Exoto Designs, giá trị trung bình mỗi đơn có hàng của nhà cung cấp này là bao nhiêu?",
     f"SELECT SUM(d.quantity_ordered * d.price_each) / COUNT(DISTINCT d.order_number) FROM orderdetails d {PD} {OD} "
     "WHERE pr.product_vendor = 'Exoto Designs' AND year(o.order_date) = 2005"),
    ("bird:22", "Tổng số tiền mà các khách hàng ở Mỹ (USA) đã thanh toán là bao nhiêu?",
     "SELECT SUM(p.amount) FROM payments p JOIN customers c ON c.customer_number = p.customer_number WHERE c.country = 'USA'"),
    ("bird:26", "Giá trị trung bình của một đơn hàng đã giao (Shipped) của khách hàng ở Đức (Germany) là bao nhiêu?",
     "SELECT SUM(d.quantity_ordered * d.price_each) / COUNT(DISTINCT o.order_number) FROM customers c "
     "JOIN orders o ON o.customer_number = c.customer_number JOIN orderdetails d ON d.order_number = o.order_number "
     "WHERE o.status = 'Shipped' AND c.country = 'Germany'"),
    ("bird:43", "Trong hai năm 2003 và 2004, có bao nhiêu khách hàng thanh toán nhiều hơn 3 lần?",
     "SELECT COUNT(*) FROM (SELECT customer_number FROM payments WHERE year(payment_date) BETWEEN 2003 AND 2004 "
     "GROUP BY customer_number HAVING COUNT(*) > 3)"),
    ("bird:44", "Lợi nhuận thực tế trung bình trên mỗi dòng hàng của mẫu 1937 Lincoln Berline là bao nhiêu (giá bán trừ giá nhập)?",
     f"SELECT AVG(d.price_each - pr.buy_price) FROM orderdetails d {PD} WHERE pr.product_name = '1937 Lincoln Berline'"),
    ("bird:48", "Tổng giá trị các đơn hàng đã giao (Shipped) đặt trong hai năm 2003 và 2004 là bao nhiêu?",
     f"SELECT SUM(d.price_each * d.quantity_ordered) FROM orderdetails d {OD} "
     "WHERE o.status = 'Shipped' AND o.order_date BETWEEN '2003-01-01' AND '2004-12-31'"),
    ("bird:54", "Số tiền trung bình mỗi lần thanh toán trong nửa đầu năm 2004 là bao nhiêu?",
     "SELECT AVG(amount) FROM payments WHERE payment_date BETWEEN '2004-01-01' AND '2004-06-30'"),
    ("bird:64", "Mẫu 18th Century Vintage Horse Carriage đã bán tổng cộng bao nhiêu chiếc, và giá bán bình quân mỗi chiếc (tổng tiền bán chia tổng số chiếc) là bao nhiêu?",
     f"SELECT SUM(d.quantity_ordered), SUM(d.quantity_ordered * d.price_each) / SUM(d.quantity_ordered) "
     f"FROM orderdetails d {PD} WHERE pr.product_name = '18th Century Vintage Horse Carriage'"),
    ("bird:65", "Đơn hàng số 10252 có bao nhiêu loại sản phẩm?",
     "SELECT COUNT(DISTINCT product_code) FROM orderdetails WHERE order_number = 10252"),
    ("bird:76", "Nhân viên Gerard Hernandez phụ trách bao nhiêu khách hàng ở Pháp (France)?",
     "SELECT COUNT(*) FROM customers c JOIN employees e ON e.employee_number = c.sales_rep_employee_number "
     "WHERE c.country = 'France' AND e.first_name = 'Gerard' AND e.last_name = 'Hernandez'"),
    ("bird:86", "Có bao nhiêu nhân viên bán hàng (Sales Rep) làm việc tại các văn phòng ở Mỹ (USA)?",
     "SELECT COUNT(*) FROM employees e JOIN offices f ON f.office_code = e.office_code WHERE f.country = 'USA' AND e.job_title = 'Sales Rep'"),
    ("bird:97", "Khách hàng nào có tổng số tiền thanh toán lớn nhất trong năm 2005?",
     "SELECT c.customer_name FROM payments p JOIN customers c ON c.customer_number = p.customer_number "
     "WHERE year(p.payment_date) = 2005 GROUP BY c.customer_name ORDER BY SUM(p.amount) DESC LIMIT 1"),
    ("bird:101", "Văn phòng Paris chiếm bao nhiêu phần trăm tổng số nhân viên?",
     "SELECT AVG(CASE WHEN f.city = 'Paris' THEN 100.0 ELSE 0 END) FROM employees e JOIN offices f ON f.office_code = e.office_code"),
    ("bird:107", "Khách hàng số 103 đã thanh toán tổng cộng bao nhiêu tiền?",
     "SELECT SUM(amount) FROM payments WHERE customer_number = 103"),
    ("bird:108", "Tổng giá trị của đơn hàng số 10100 là bao nhiêu?",
     "SELECT SUM(price_each * quantity_ordered) FROM orderdetails WHERE order_number = 10100"),
    ("bird:111", "Mẫu 2003 Harley-Davidson Eagle Drag Bike đã được đặt mua tổng cộng bao nhiêu chiếc?",
     f"SELECT SUM(d.quantity_ordered) FROM orderdetails d {PD} WHERE pr.product_name = '2003 Harley-Davidson Eagle Drag Bike'"),
    ("bird:113", "Năm 2004 đã bán được bao nhiêu chiếc thuộc dòng Motorcycles?",
     f"SELECT SUM(d.quantity_ordered) FROM orderdetails d {OD} {PD} WHERE pr.product_line = 'Motorcycles' AND year(o.order_date) = 2004"),
    ("bird:116", "Mỗi năm có bao nhiêu khoản thanh toán dưới 10000?",
     "SELECT year(payment_date) AS nam, COUNT(*) AS so_lan FROM payments WHERE amount < 10000 GROUP BY nam ORDER BY nam"),
    ("bird:117", "3 sản phẩm bán chạy nhất năm 2003 (theo số lượng) là gì và bán được bao nhiêu chiếc?",
     f"SELECT pr.product_name, SUM(d.quantity_ordered) AS so_luong FROM orderdetails d {OD} {PD} "
     "WHERE year(o.order_date) = 2003 GROUP BY pr.product_name ORDER BY so_luong DESC LIMIT 3"),
    ("pattern:group", "Doanh thu (số lượng nhân đơn giá, tính mọi đơn kể cả đơn đã hủy) theo từng dòng sản phẩm, xếp từ cao xuống thấp.",
     f"SELECT pr.product_line, SUM(d.quantity_ordered * d.price_each) AS doanh_thu FROM orderdetails d {PD} "
     "GROUP BY pr.product_line ORDER BY doanh_thu DESC"),
    ("pattern:trend", "Số đơn hàng theo từng năm đặt hàng.",
     "SELECT year(order_date) AS nam, COUNT(*) AS so_don FROM orders GROUP BY nam ORDER BY nam"),
    ("pattern:group", "Số đơn hàng theo từng trạng thái.",
     "SELECT status, COUNT(*) AS so_don FROM orders GROUP BY status ORDER BY so_don DESC"),
    ("pattern:topn", "5 khách hàng có tổng giá trị đặt hàng lớn nhất là ai?",
     "SELECT c.customer_name, SUM(d.quantity_ordered * d.price_each) AS gia_tri FROM customers c "
     "JOIN orders o ON o.customer_number = c.customer_number JOIN orderdetails d ON d.order_number = o.order_number "
     "GROUP BY c.customer_name ORDER BY gia_tri DESC LIMIT 5"),
]


# T30: held-out set on regional_sales (never used to tune the system; see SOURCES.md).
SO = "sales_orders s"
UP = "CAST(REPLACE(s.unit_price, ',', '') AS DOUBLE)"
UC = "CAST(REPLACE(s.unit_cost, ',', '') AS DOUBLE)"
NET = f"({UP} - {UC})"
TM = "JOIN sales_team t ON t.sales_team_id = s.sales_team_id"
CU = "JOIN customers c ON c.customer_id = s.customer_id"
PRD = "JOIN products p ON p.product_id = s.product_id"
ST = "JOIN store_locations l ON l.store_id = s.store_id"
REV = f"{UP} * s.order_quantity * (1 - s.discount_applied)"

REGIONAL_SALES = [
    # single_table
    ("bird:2", "Thu nhập trung vị (median income) trung bình của các cửa hàng loại City là bao nhiêu?",
     "SELECT AVG(median_income) FROM store_locations WHERE type = 'City'"),
    ("bird:34", "Có bao nhiêu bang thuộc khu vực Midwest?",
     "SELECT COUNT(*) FROM regions WHERE region = 'Midwest'"),
    ("bird:51", "Ở bang California có bao nhiêu cửa hàng loại CDP?",
     "SELECT COUNT(*) FROM store_locations WHERE state = 'California' AND type = 'CDP'"),
    ("bird:86", "Số đơn hàng xuất từ kho WARE-MKL1006 nhiều hơn số đơn hàng xuất từ kho WARE-NBV1002 bao nhiêu đơn?",
     "SELECT COUNT(*) FILTER (WHERE warehouse_code = 'WARE-MKL1006') - COUNT(*) FILTER (WHERE warehouse_code = 'WARE-NBV1002') FROM sales_orders"),
    # multi_table
    ("bird:3", "Đơn hàng SO - 000137 do đội bán hàng nào phụ trách, và đội đó thuộc khu vực nào?",
     f"SELECT t.sales_team, t.region FROM {SO} {TM} WHERE s.order_number = 'SO - 000137'"),
    ("bird:11", "Lợi nhuận ròng trung bình mỗi đơn của sản phẩm Bakeware là bao nhiêu? (Lợi nhuận ròng của một đơn là đơn giá trừ giá vốn.)",
     f"SELECT AVG({NET}) FROM {SO} {PRD} WHERE p.product_name = 'Bakeware'"),
    ("bird:22", "Trong các đơn của khách hàng Medline, bao nhiêu phần trăm đơn được bán qua kênh In-Store?",
     f"SELECT AVG(CASE WHEN s.sales_channel = 'In-Store' THEN 100.0 ELSE 0 END) FROM {SO} {CU} WHERE TRIM(c.customer_names) = 'Medline'"),
    ("bird:26", "Đội bán hàng Carlos Miller phụ trách bao nhiêu phần trăm tổng số đơn hàng?",
     f"SELECT AVG(CASE WHEN t.sales_team = 'Carlos Miller' THEN 100.0 ELSE 0 END) FROM {SO} {TM}"),
    ("bird:27", "So sánh số đơn hàng của hai sản phẩm Platters và Serveware: mỗi sản phẩm có bao nhiêu đơn?",
     f"SELECT COUNT(*) FILTER (WHERE p.product_name = 'Platters'), COUNT(*) FILTER (WHERE p.product_name = 'Serveware') FROM {SO} {PRD}"),
    ("bird:39", "Lợi nhuận ròng trung bình mỗi đơn của sản phẩm Phones bán qua kênh Distributor là bao nhiêu? (Lợi nhuận ròng của một đơn là đơn giá trừ giá vốn.)",
     f"SELECT AVG({NET}) FROM {SO} {PRD} WHERE p.product_name = 'Phones' AND s.sales_channel = 'Distributor'"),
    ("bird:43", "Khách hàng Medsep Group đã đặt bao nhiêu đơn hàng?",
     f"SELECT COUNT(*) FROM {SO} {CU} WHERE c.customer_names = 'Medsep Group'"),
    ("bird:75", "Đội bán hàng Adam Hernandez đã bán được tổng cộng bao nhiêu sản phẩm (cộng số lượng đặt của các đơn)?",
     f"SELECT SUM(s.order_quantity) FROM {SO} {TM} WHERE t.sales_team = 'Adam Hernandez'"),
    ("bird:47", "Trong các đơn của khách hàng Pacific Ltd, có bao nhiêu đơn được giảm giá 5%?",
     f"SELECT COUNT(*) FROM {SO} {CU} WHERE c.customer_names = 'Pacific Ltd' AND s.discount_applied = 0.05"),
    ("bird:68", "Trong các đơn của đội bán hàng Stephen Payne, bao nhiêu phần trăm đơn có lợi nhuận ròng trên 1000? (Lợi nhuận ròng của một đơn là đơn giá trừ giá vốn.)",
     f"SELECT AVG(CASE WHEN {NET} > 1000 THEN 100.0 ELSE 0 END) FROM {SO} {TM} WHERE t.sales_team = 'Stephen Payne'"),
    ("bird:29", "Trong các đội bán hàng thuộc khu vực South, những đội có mã từ 1 đến 9 đã nhận tổng cộng bao nhiêu đơn hàng?",
     f"SELECT COUNT(*) FROM {SO} {TM} WHERE t.region = 'South' AND t.sales_team_id BETWEEN 1 AND 9"),
    ("bird:76", "Có bao nhiêu đơn hàng được xuất từ các cửa hàng ở thành phố Daly City?",
     f"SELECT COUNT(*) FROM {SO} {ST} WHERE l.city_name = 'Daly City'"),
    # aggregate_rank
    ("bird:0", "Khu vực nào có nhiều đội bán hàng nhất?",
     "SELECT region FROM sales_team GROUP BY region ORDER BY COUNT(*) DESC LIMIT 1"),
    ("bird:18", "Thành phố đông dân nhất trong các cửa hàng ở bang Florida là thành phố nào, và thu nhập trung vị ở đó là bao nhiêu?",
     "SELECT city_name, median_income FROM store_locations WHERE state = 'Florida' ORDER BY population DESC LIMIT 1"),
    ("bird:50", "Thành phố nào có dân số lớn nhất trong các cửa hàng?",
     "SELECT city_name FROM store_locations ORDER BY population DESC LIMIT 1"),
    ("bird:81", "Trong các sản phẩm bán tại các cửa hàng ở Maricopa County, sản phẩm nào có tổng số lượng bán ra thấp nhất?",
     f"SELECT p.product_name FROM {SO} {PRD} {ST} WHERE l.county = 'Maricopa County' GROUP BY p.product_name ORDER BY SUM(s.order_quantity), p.product_name LIMIT 1"),
    ("pattern:topn", "Sản phẩm nào mang lại tổng lợi nhuận ròng cao nhất? (Lợi nhuận ròng của một đơn là đơn giá trừ giá vốn.)",
     f"SELECT p.product_name FROM {SO} {PRD} GROUP BY p.product_name ORDER BY SUM({NET}) DESC LIMIT 1"),
    ("pattern:group", "Doanh thu theo từng kênh bán hàng, xếp từ cao xuống thấp. (Doanh thu của một đơn là đơn giá nhân số lượng nhân (1 trừ mức giảm giá).)",
     f"SELECT s.sales_channel, SUM({REV}) AS doanh_thu FROM {SO} GROUP BY s.sales_channel ORDER BY doanh_thu DESC"),
    ("pattern:topn", "5 khách hàng có tổng số lượng đặt hàng lớn nhất là ai?",
     f"SELECT c.customer_names, SUM(s.order_quantity) AS so_luong FROM {SO} {CU} GROUP BY c.customer_names ORDER BY so_luong DESC LIMIT 5"),
    ("pattern:group", "Số đơn hàng theo từng khu vực (Region) của bang nơi đặt cửa hàng, xếp từ nhiều xuống ít.",
     f"SELECT r.region, COUNT(*) AS so_don FROM {SO} {ST} JOIN regions r ON r.state_code = l.state_code GROUP BY r.region ORDER BY so_don DESC"),
    # time_window
    ("bird:83", "Trong tháng 12 năm 2018 có bao nhiêu đơn hàng sản phẩm Baseball?",
     f"SELECT COUNT(*) FROM {SO} {PRD} WHERE p.product_name = 'Baseball' AND year(s.order_date) = 2018 AND month(s.order_date) = 12"),
    ("bird:84", "Trung bình mỗi tháng của năm 2018 bán được bao nhiêu sản phẩm Ornaments? (Lấy tổng số lượng đặt của năm 2018 chia cho 12.)",
     f"SELECT SUM(s.order_quantity) / 12.0 FROM {SO} {PRD} WHERE p.product_name = 'Ornaments' AND year(s.order_date) = 2018"),
    ("bird:58", "Trong năm 2018, các đơn hàng từ cửa hàng ở Orange County chiếm bao nhiêu phần trăm tổng số đơn của năm đó?",
     f"SELECT AVG(CASE WHEN l.county = 'Orange County' THEN 100.0 ELSE 0 END) FROM {SO} {ST} WHERE year(s.order_date) = 2018"),
    ("bird:56", "Trong năm 2019, đội bán hàng nào có ít đơn hàng nhất?",
     f"SELECT t.sales_team FROM {SO} {TM} WHERE year(s.order_date) = 2019 GROUP BY t.sales_team ORDER BY COUNT(*), t.sales_team LIMIT 1"),
    ("pattern:ratio", "Tỷ lệ phần trăm đơn hàng bán qua kênh Online của từng năm đặt hàng.",
     f"SELECT year(s.order_date) AS nam, AVG(CASE WHEN s.sales_channel = 'Online' THEN 100.0 ELSE 0 END) AS ty_le FROM {SO} GROUP BY nam ORDER BY nam"),
    ("pattern:trend", "Số đơn hàng và tổng số lượng đặt theo từng năm đặt hàng.",
     f"SELECT year(s.order_date) AS nam, COUNT(*) AS so_don, SUM(s.order_quantity) AS so_luong FROM {SO} GROUP BY nam ORDER BY nam"),
]


# T33: BIRD retail_world (Northwind-lite). The data has no unit price per order line: revenue uses the list price of products.
OD = "order_details od"
OD_P = "order_details od JOIN products p ON p.product_id = od.product_id"
OD_O = "order_details od JOIN orders o ON o.order_id = od.order_id"
OD_PO = f"{OD_P} JOIN orders o ON o.order_id = od.order_id"
P_S = "products p JOIN suppliers s ON s.supplier_id = p.supplier_id"
P_C = "products p JOIN categories c ON c.category_id = p.category_id"
O_C = "orders o JOIN customers c ON c.customer_id = o.customer_id"
O_E = "orders o JOIN employees e ON e.employee_id = o.employee_id"
O_SH = "orders o JOIN shippers sh ON sh.shipper_id = o.shipper_id"
LINE_REV = "od.quantity * p.price"
REV_NOTE = "(Doanh thu của một dòng đơn hàng là số lượng nhân giá niêm yết của sản phẩm.)"

RETAIL_WORLD = [
    # single_table
    ("bird:62", "Có bao nhiêu nhà cung cấp ở Mỹ (Country là 'USA')?",
     "SELECT COUNT(*) FROM suppliers WHERE country = 'USA'"),
    ("bird:356", "Có bao nhiêu khách hàng ở thành phố London?",
     "SELECT COUNT(*) FROM customers WHERE city = 'London'"),
    ("bird:35", "Nhân viên trẻ nhất (ngày sinh muộn nhất) tên đầy đủ là gì?",
     "SELECT first_name, last_name FROM employees WHERE birth_date = (SELECT MAX(birth_date) FROM employees)"),
    ("bird:340", "Sản phẩm có mã số 77 tên là gì?",
     "SELECT product_name FROM products WHERE product_id = 77"),
    ("bird:237", "Danh mục Condiments có mã số nào và mô tả ra sao?",
     "SELECT category_id, description FROM categories WHERE category_name = 'Condiments'"),
    ("bird:288", "Danh mục nào có mô tả là 'Soft drinks, coffees, teas, beers, and ales'?",
     "SELECT category_name FROM categories WHERE description = 'Soft drinks, coffees, teas, beers, and ales'"),
    ("bird:358", "Nhân viên nào sinh ngày 4 tháng 3 năm 1955? Cho biết họ tên đầy đủ.",
     "SELECT first_name, last_name FROM employees WHERE birth_date = DATE '1955-03-04'"),
    ("pattern:filter", "Có bao nhiêu sản phẩm có giá niêm yết từ 30 trở lên?",
     "SELECT COUNT(*) FROM products WHERE price >= 30"),
    # multi_table
    ("bird:27", "Liệt kê tên các sản phẩm do nhà cung cấp ở Nhật (Country là 'Japan') cung cấp.",
     f"SELECT p.product_name FROM {P_S} WHERE s.country = 'Japan'"),
    ("bird:37", "Nhân viên Michael Suyama đã xử lý bao nhiêu đơn hàng?",
     f"SELECT COUNT(*) FROM {O_E} WHERE e.first_name = 'Michael' AND e.last_name = 'Suyama'"),
    ("bird:46", "Danh mục Dairy Products có bao nhiêu sản phẩm?",
     f"SELECT COUNT(*) FROM {P_C} WHERE c.category_name = 'Dairy Products'"),
    ("bird:47", "Sản phẩm Tofu thuộc danh mục nào?",
     f"SELECT c.category_name FROM {P_C} WHERE p.product_name = 'Tofu'"),
    ("bird:51", "Người liên hệ (contact) của nhà cung cấp sản phẩm Gudbrandsdalsost là ai?",
     f"SELECT s.contact_name FROM {P_S} WHERE p.product_name = 'Gudbrandsdalsost'"),
    ("bird:255", "Các khách hàng ở Ireland đã đặt tổng cộng bao nhiêu đơn hàng?",
     f"SELECT COUNT(*) FROM {O_C} WHERE c.country = 'Ireland'"),
    ("bird:277", "Ai là nhân viên xử lý đơn hàng số 10274? Cho biết họ tên đầy đủ.",
     f"SELECT e.first_name, e.last_name FROM {O_E} WHERE o.order_id = 10274"),
    ("bird:316", "Nêu tên các sản phẩm của những nhà cung cấp ở Phần Lan (Country là 'Finland').",
     f"SELECT p.product_name FROM {P_S} WHERE s.country = 'Finland'"),
    ("bird:317", "Sản phẩm Mozzarella di Giovanni thuộc danh mục nào? Cho biết cả mô tả của danh mục đó.",
     f"SELECT c.category_name, c.description FROM {P_C} WHERE p.product_name = 'Mozzarella di Giovanni'"),
    ("bird:18", "Đơn hàng số 10248 có những sản phẩm nào?",
     f"SELECT p.product_name FROM {OD_P} WHERE od.order_id = 10248"),
    ("bird:20", f"Dòng hàng Ikura trong đơn số 10273 trị giá bao nhiêu? {REV_NOTE}",
     f"SELECT {LINE_REV} FROM {OD_P} WHERE od.order_id = 10273 AND p.product_name = 'Ikura'"),
    ("bird:23", "Có bao nhiêu đơn hàng có đặt sản phẩm Tofu?",
     f"SELECT COUNT(DISTINCT od.order_id) FROM {OD_P} WHERE p.product_name = 'Tofu'"),
    ("bird:344", "Có bao nhiêu đơn hàng do hãng vận chuyển Federal Shipping giao?",
     f"SELECT COUNT(*) FROM {O_SH} WHERE sh.shipper_name = 'Federal Shipping'"),
    ("bird:372", "Số điện thoại của hãng vận chuyển giao đơn hàng số 10296 là gì?",
     f"SELECT sh.phone FROM {O_SH} WHERE o.order_id = 10296"),
    ("bird:153", "Khách hàng Ernst Handel đã đặt bao nhiêu đơn hàng?",
     f"SELECT COUNT(*) FROM {O_C} WHERE c.customer_name = 'Ernst Handel'"),
    ("bird:149", "Trong một dòng đơn hàng, số lượng Manjimup Dried Apples lớn nhất từng được đặt là bao nhiêu?",
     f"SELECT MAX(od.quantity) FROM {OD_P} WHERE p.product_name = 'Manjimup Dried Apples'"),
    ("bird:184", "Tổng số lượng Uncle Bob's Organic Dried Pears đã được đặt từ trước đến nay là bao nhiêu?",
     f"SELECT SUM(od.quantity) FROM {OD_P} WHERE p.product_name = 'Uncle Bob''s Organic Dried Pears'"),
    ("bird:185", "Trong nhóm hàng Seafood, có bao nhiêu dòng đơn hàng đặt số lượng trên 50?",
     f"SELECT COUNT(*) FROM {OD_P} JOIN categories c ON c.category_id = p.category_id WHERE c.category_name = 'Seafood' AND od.quantity > 50"),
    ("bird:301", "Giá niêm yết của Chef Anton's Cajun Seasoning cao hơn Chef Anton's Gumbo Mix bao nhiêu? (Hai sản phẩm cùng của nhà cung cấp New Orleans Cajun Delights.)",
     f"SELECT ROUND(MAX(CASE WHEN p.product_name = 'Chef Anton''s Cajun Seasoning' THEN p.price END) - MAX(CASE WHEN p.product_name = 'Chef Anton''s Gumbo Mix' THEN p.price END), 2) FROM {P_S} WHERE s.supplier_name = 'New Orleans Cajun Delights'"),
    ("bird:312", "Sir Rodney's Marmalade do nhà cung cấp nào cung cấp, và người liên hệ của nhà cung cấp đó là ai?",
     f"SELECT s.supplier_name, s.contact_name FROM {P_S} WHERE p.product_name = 'Sir Rodney''s Marmalade'"),
    ("bird:318", "Nêu tên các nhà cung cấp có sản phẩm thuộc danh mục có mô tả là 'Cheeses'.",
     f"SELECT DISTINCT s.supplier_name FROM {P_S} JOIN categories c ON c.category_id = p.category_id WHERE c.description = 'Cheeses'"),
    ("bird:272", "Sản phẩm đắt nhất và sản phẩm rẻ nhất (theo giá niêm yết) là gì? Cho biết tên sản phẩm và danh mục của từng sản phẩm.",
     f"SELECT p.product_name, c.category_name FROM {P_C} WHERE p.price IN ((SELECT MAX(price) FROM products), (SELECT MIN(price) FROM products))"),
    ("pattern:distinct", "Có bao nhiêu khách hàng khác nhau từng đặt đơn hàng do Speedy Express giao?",
     f"SELECT COUNT(DISTINCT o.customer_id) FROM {O_SH} WHERE sh.shipper_name = 'Speedy Express'"),
    ("pattern:anti", "Có bao nhiêu khách hàng chưa từng đặt đơn hàng nào?",
     "SELECT COUNT(*) FROM customers c LEFT JOIN orders o ON o.customer_id = c.customer_id WHERE o.order_id IS NULL"),
    # aggregate_rank
    ("bird:58", "Nước nào có nhiều khách hàng nhất? Nước đó có bao nhiêu khách hàng?",
     "SELECT country, COUNT(*) AS so_khach FROM customers GROUP BY country ORDER BY so_khach DESC LIMIT 1"),
    ("bird:217", "Các nhà cung cấp tập trung nhiều nhất ở nước nào?",
     "SELECT country FROM suppliers GROUP BY country ORDER BY COUNT(*) DESC LIMIT 1"),
    ("bird:82", "Nhân viên nào xử lý nhiều đơn hàng nhất? Cho biết họ tên đầy đủ.",
     f"SELECT e.first_name, e.last_name FROM {O_E} GROUP BY e.employee_id, e.first_name, e.last_name ORDER BY COUNT(*) DESC LIMIT 1"),
    ("bird:98", "10 sản phẩm bán được nhiều nhất (tính theo tổng số lượng đặt) là những sản phẩm nào? Xếp từ nhiều xuống ít.",
     f"SELECT p.product_name FROM {OD_P} GROUP BY p.product_id, p.product_name ORDER BY SUM(od.quantity) DESC LIMIT 10"),
    ("bird:91", "Sản phẩm nào có tổng số lượng bán ra lớn nhất?",
     f"SELECT p.product_name FROM {OD_P} GROUP BY p.product_id, p.product_name ORDER BY SUM(od.quantity) DESC LIMIT 1"),
    ("bird:339", f"Trong danh mục Confections, sản phẩm nào bán được nhiều nhất (theo tổng số lượng đặt) và doanh thu của sản phẩm đó là bao nhiêu? {REV_NOTE}",
     f"SELECT p.product_name, SUM({LINE_REV}) AS doanh_thu FROM {OD_P} JOIN categories c ON c.category_id = p.category_id WHERE c.category_name = 'Confections' GROUP BY p.product_id, p.product_name ORDER BY SUM(od.quantity) DESC LIMIT 1"),
    ("bird:229", "Nhà cung cấp của sản phẩm có giá niêm yết cao nhất tên là gì?",
     f"SELECT s.supplier_name FROM {P_S} ORDER BY p.price DESC LIMIT 1"),
    ("bird:200", "Sản phẩm có giá niêm yết thấp nhất là gì, và do nhà cung cấp nào cung cấp?",
     f"SELECT p.product_name, s.supplier_name FROM {P_S} ORDER BY p.price ASC LIMIT 1"),
    ("bird:67", "Trong các đơn của khách hàng ở Mỹ (Country là 'USA'), hãng vận chuyển nào được dùng nhiều nhất (tính theo số đơn)?",
     "SELECT sh.shipper_name FROM orders o JOIN customers c ON c.customer_id = o.customer_id JOIN shippers sh ON sh.shipper_id = o.shipper_id WHERE c.country = 'USA' GROUP BY sh.shipper_id, sh.shipper_name ORDER BY COUNT(*) DESC LIMIT 1"),
    ("bird:330", "Sản phẩm có giá niêm yết cao nhất đã được bán với tổng số lượng bao nhiêu?",
     f"SELECT SUM(od.quantity) FROM {OD_P} WHERE p.price = (SELECT MAX(price) FROM products) GROUP BY p.product_id"),
    ("bird:338", "Khách ruột của cửa hàng (khách đặt nhiều đơn nhất) là ai, và họ mua nhiều nhất thuộc danh mục nào (tính theo tổng số lượng)?",
     f"SELECT c.customer_name, cat.category_name FROM {OD_PO} JOIN customers c ON c.customer_id = o.customer_id JOIN categories cat ON cat.category_id = p.category_id WHERE o.customer_id = (SELECT customer_id FROM orders GROUP BY customer_id ORDER BY COUNT(*) DESC LIMIT 1) GROUP BY c.customer_name, cat.category_id, cat.category_name ORDER BY SUM(od.quantity) DESC LIMIT 1"),
    ("bird:116", "Với các khách hàng có mã bưu chính (postal code) 28023, sản phẩm nào có tổng số lượng đặt ít nhất?",
     f"SELECT p.product_name FROM {OD_PO} JOIN customers c ON c.customer_id = o.customer_id WHERE c.postal_code = '28023' GROUP BY p.product_id, p.product_name ORDER BY SUM(od.quantity) ASC, p.product_name LIMIT 1"),
    ("pattern:topn", f"5 khách hàng có doanh thu cao nhất là ai? {REV_NOTE}",
     f"SELECT c.customer_name, SUM({LINE_REV}) AS doanh_thu FROM {OD_PO} JOIN customers c ON c.customer_id = o.customer_id GROUP BY c.customer_id, c.customer_name ORDER BY doanh_thu DESC LIMIT 5"),
    ("pattern:group", f"Doanh thu theo từng danh mục sản phẩm, xếp từ cao xuống thấp. {REV_NOTE}",
     f"SELECT c.category_name, SUM({LINE_REV}) AS doanh_thu FROM {OD_P} JOIN categories c ON c.category_id = p.category_id GROUP BY c.category_id, c.category_name ORDER BY doanh_thu DESC"),
    ("pattern:group", "Số lượng sản phẩm của từng danh mục, xếp từ nhiều xuống ít (bằng nhau thì xếp theo tên danh mục).",
     f"SELECT c.category_name, COUNT(*) AS so_san_pham FROM {P_C} GROUP BY c.category_id, c.category_name ORDER BY so_san_pham DESC, c.category_name"),
    ("pattern:topn", "3 nhà cung cấp có giá niêm yết trung bình của sản phẩm cao nhất là những nhà nào?",
     f"SELECT s.supplier_name, AVG(p.price) AS gia_tb FROM {P_S} GROUP BY s.supplier_id, s.supplier_name ORDER BY gia_tb DESC LIMIT 3"),
    # time_window
    ("bird:209", "Năm 1996 có bao nhiêu đơn hàng của các khách hàng ở Anh (Country là 'UK')?",
     f"SELECT COUNT(*) FROM {O_C} WHERE year(o.order_date) = 1996 AND c.country = 'UK'"),
    ("bird:211", "Số đơn hàng năm 1996 của từng nước (theo nước của khách hàng), xếp theo tên nước.",
     f"SELECT c.country, COUNT(*) AS so_don FROM {O_C} WHERE year(o.order_date) = 1996 GROUP BY c.country ORDER BY c.country"),
    ("bird:219", "Trong tháng 8 năm 1996, khách hàng đặt nhiều đơn nhất đã đặt bao nhiêu đơn?",
     "SELECT COUNT(*) FROM orders WHERE year(order_date) = 1996 AND month(order_date) = 8 GROUP BY customer_id ORDER BY COUNT(*) DESC LIMIT 1"),
    ("bird:205", "Năm 1996, các đơn hàng của khách hàng ở thành phố Madrid chiếm bao nhiêu phần trăm tổng số đơn?",
     f"SELECT AVG(CASE WHEN c.city = 'Madrid' THEN 100.0 ELSE 0 END) FROM {O_C} WHERE year(o.order_date) = 1996"),
    ("bird:210", "Khách hàng nào có tổng số lượng đặt hàng lớn nhất trong năm 1996?",
     f"SELECT c.customer_name FROM {OD_PO} JOIN customers c ON c.customer_id = o.customer_id WHERE year(o.order_date) = 1996 GROUP BY c.customer_id, c.customer_name ORDER BY SUM(od.quantity) DESC LIMIT 1"),
    ("bird:215", "Khách hàng Ernst Handel đặt nhiều đơn nhất vào năm nào?",
     f"SELECT year(o.order_date) FROM {O_C} WHERE c.customer_name = 'Ernst Handel' GROUP BY year(o.order_date) ORDER BY COUNT(*) DESC LIMIT 1"),
    ("bird:224", "Năm 1997, danh mục Condiments bán được tổng cộng bao nhiêu sản phẩm (cộng số lượng đặt)?",
     f"SELECT SUM(od.quantity) FROM {OD_PO} JOIN categories c ON c.category_id = p.category_id WHERE c.category_name = 'Condiments' AND year(o.order_date) = 1997"),
    ("bird:101", "Nhân viên nào xử lý nhiều đơn hàng nhất trong năm 1996? Cho biết họ tên đầy đủ.",
     f"SELECT e.first_name, e.last_name FROM {O_E} WHERE year(o.order_date) = 1996 GROUP BY e.employee_id, e.first_name, e.last_name ORDER BY COUNT(*) DESC LIMIT 1"),
    ("bird:102", "Trong năm 1997, giá niêm yết trung bình của các sản phẩm trong những dòng hàng thuộc đơn do United Package giao là bao nhiêu? (Tính trung bình trên từng dòng đơn hàng.)",
     f"SELECT AVG(p.price) FROM {OD_PO} JOIN shippers sh ON sh.shipper_id = o.shipper_id WHERE year(o.order_date) = 1997 AND sh.shipper_name = 'United Package'"),
    ("pattern:trend", f"Số đơn hàng và doanh thu theo từng tháng của năm 1996. {REV_NOTE}",
     f"SELECT month(o.order_date) AS thang, COUNT(DISTINCT o.order_id) AS so_don, SUM({LINE_REV}) AS doanh_thu FROM {OD_PO} WHERE year(o.order_date) = 1996 GROUP BY thang ORDER BY thang"),
    ("pattern:ratio", "Trong năm 1996, mỗi hãng vận chuyển giao bao nhiêu phần trăm tổng số đơn hàng?",
     f"SELECT sh.shipper_name, COUNT(*) * 100.0 / (SELECT COUNT(*) FROM orders WHERE year(order_date) = 1996) AS ty_le FROM {O_SH} WHERE year(o.order_date) = 1996 GROUP BY sh.shipper_id, sh.shipper_name ORDER BY ty_le DESC"),
    ("pattern:compare", "Số đơn hàng tháng 12 năm 1996 nhiều hơn tháng 11 năm 1996 bao nhiêu đơn?",
     "SELECT (SELECT COUNT(*) FROM orders WHERE order_date BETWEEN '1996-12-01' AND '1996-12-31') - (SELECT COUNT(*) FROM orders WHERE order_date BETWEEN '1996-11-01' AND '1996-11-30')"),
]


def db_path(name: str) -> Path:
    return BIRD / f"{name}.duckdb"


failures = 0
for name, items, prefix in [("superstore", SUPERSTORE, "ss"), ("car_retails", CAR, "cr"),
                            ("regional_sales", REGIONAL_SALES, "rs"),
                            ("retail_world", RETAIL_WORLD, "rw")]:
    con = duckdb.connect(str(db_path(name)), read_only=True)
    cases = []
    for index, (source, question, sql) in enumerate(items, 1):
        try:
            rows = con.execute(sql).fetchall()
        except Exception as error:  # noqa: BLE001
            print(f"FAIL {prefix}{index:02d} {source}: {error}")
            failures += 1
            continue
        if not rows or all(v is None for v in rows[0]):
            print(f"EMPTY {prefix}{index:02d} {source}")
            failures += 1
        upper = sql.upper()
        if "YEAR(" in upper or "BETWEEN '" in upper:
            group = "time_window"
        elif "GROUP BY" in upper or "ORDER BY" in upper:
            group = "aggregate_rank"
        elif "JOIN" in upper or "UNION" in upper:
            group = "multi_table"
        else:
            group = "single_table"
        bird_ref = f"bird-train/{name}/{source.split(':')[1]}" if source.startswith("bird") else "bird-pattern"
        cases.append({"id": f"{prefix}{index:02d}", "question": question, "group": group, "split": "test",
                      "source": bird_ref, "gold_sql": sql + "\n"})
        print(f"{prefix}{index:02d} rows={len(rows)} {rows[0]}")
    target = OUT / name
    target.mkdir(parents=True, exist_ok=True)
    header = (f"# Bộ câu hỏi BIRD (train, CC BY-SA 4.0) Việt hóa cho CSDL {name}, task T03b. CHỈ dùng làm test.\n"
              "# SQL chuẩn viết lại trên tên cột đã chuẩn hóa của đường tải lên; câu gốc sai đã sửa (xem SOURCES.md).\n")
    (target / "cases.yaml").write_text(header + yaml.safe_dump({"version": 1, "cases": cases}, allow_unicode=True,
                                                                 sort_keys=False, width=200), encoding="utf-8")
    con.close()
print("failures", failures)
sys.exit(1 if failures else 0)
