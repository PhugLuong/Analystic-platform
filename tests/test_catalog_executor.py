import duckdb
import pytest

from viqa.executor import execute


def test_schema_context_reads_tables_samples_and_manifest(catalog):
    schema = catalog.schema_context()
    assert schema.table_names() == {"aisles", "departments", "order_products", "orders", "products"}
    products = next(t for t in schema.tables if t.name == "products")
    assert products.row_count == 3
    assert products.primary_key == ["product_id"]
    name_col = next(c for c in products.columns if c.name == "product_name")
    assert name_col.description_vi == "Tên sản phẩm"
    assert name_col.samples == ["Banana", "Organic Strawberries", "Whole Milk"]
    text = schema.to_prompt()
    assert "order_products.product_id -> products.product_id" in text
    assert "Bảng products (3 dòng), khóa chính: product_id — Sản phẩm" in text


def test_execute_returns_rows(catalog):
    result = execute(catalog, "SELECT product_id, COUNT(*) AS n FROM order_products GROUP BY 1 ORDER BY 2 DESC, 1",
                     row_limit=100, timeout_s=5)
    assert result.error is None
    assert result.columns == ["product_id", "n"]
    assert result.rows[0] == [100, 3]
    assert not result.truncated


def test_execute_caps_rows(catalog):
    result = execute(catalog, "SELECT * FROM order_products", row_limit=2, timeout_s=5)
    assert result.row_count == 2 and result.truncated


def test_execute_returns_error_instead_of_raising(catalog):
    result = execute(catalog, "SELECT no_such_column FROM orders", row_limit=10, timeout_s=5)
    assert result.error and "no_such_column" in result.error


def test_execute_times_out(catalog):
    slow = "SELECT COUNT(*) FROM range(1000000000) a, range(1000) b"
    result = execute(catalog, slow, row_limit=10, timeout_s=0.5)
    assert result.error is not None
    assert result.elapsed_ms < 5000


def test_database_connection_cannot_write_or_read_files(catalog, tmp_path):
    """Second safety layer works even if the SQL guard were bypassed."""
    cur = catalog.cursor()
    with pytest.raises(duckdb.Error):
        cur.execute("CREATE TABLE hacked (x INTEGER)")
    outside = tmp_path / "outside.csv"
    outside.write_text("a\n1\n", encoding="utf-8")
    with pytest.raises(duckdb.Error):
        cur.execute(f"SELECT * FROM read_csv('{outside.as_posix()}')").fetchall()
    with pytest.raises(duckdb.Error):
        cur.execute("SET enable_external_access = true")
