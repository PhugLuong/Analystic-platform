import pytest

from viqa.safety import check_read_only

TABLES = {"orders", "products", "order_products", "aisles", "departments"}


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM orders",
    "select p.product_name, count(*) as n from order_products op join products p using (product_id) "
    "group by 1 order by n desc limit 5",
    "WITH t AS (SELECT product_id FROM order_products) SELECT COUNT(*) FROM t",
    "SELECT aisle FROM aisles UNION SELECT department FROM departments",
    "SELECT * FROM ORDERS",
    "SELECT * FROM main.orders",
    "SELECT order_dow, AVG(days_since_prior_order) FROM orders GROUP BY order_dow",
])
def test_accepts_read_only_queries(sql):
    verdict = check_read_only(sql, TABLES)
    assert verdict.ok, verdict.reason


@pytest.mark.parametrize("sql, fragment", [
    ("", "rỗng"),
    ("DELETE FROM orders", "truy vấn đọc"),
    ("DROP TABLE orders", "truy vấn đọc"),
    ("INSERT INTO orders VALUES (1)", "truy vấn đọc"),
    ("UPDATE orders SET user_id = 1", "truy vấn đọc"),
    ("CREATE TABLE x AS SELECT 1", "truy vấn đọc"),
    ("SELECT 1; DROP TABLE orders", "một câu lệnh"),
    ("SELECT * FROM read_csv('C:/secret.csv')", "Hàm bị cấm"),
    ("SELECT * FROM read_parquet('x.parquet')", "Hàm bị cấm"),
    ("SELECT * FROM 'data.csv'", "Bảng không có"),
    ("SELECT getenv('HOME')", "Hàm bị cấm"),
    ("SELECT * FROM duckdb_settings()", "Hàm bị cấm"),
    ("SELECT * FROM customers", "Bảng không có"),
    ("SELECT * FROM information_schema.tables", "schema khác"),
    ("SELECT * INTO new_t FROM orders", "bị cấm"),
    ("PRAGMA table_info('orders')", ""),
    ("ATTACH 'other.db'", ""),
    ("COPY orders TO 'out.csv'", ""),
])
def test_rejects_unsafe_queries(sql, fragment):
    verdict = check_read_only(sql, TABLES)
    assert not verdict.ok
    assert fragment in verdict.reason


def test_cte_name_is_not_a_real_table_but_allowed():
    assert check_read_only("WITH best AS (SELECT 1 AS x) SELECT x FROM best", TABLES).ok
