"""T62: column roles measured from the data (running number, unit price, inferred key) in the schema text."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import duckdb
import pytest

from viqa import profile
from viqa.catalog import Catalog
from viqa.contracts import ColumnInfo, ForeignKey, SchemaContext, TableInfo
from viqa.manifest import load_manifest
from viqa.profile import profile_schema

ROOT = Path(__file__).resolve().parents[1]
OLIST_DB = Path(os.environ.get("VIQA_OLIST_DB", ROOT.parent / "data" / "olist.duckdb"))
VNSTORE_DB = Path(os.environ.get("VIQA_VNSTORE_DB", ROOT.parent / "data" / "vnstore.duckdb"))
WORKSPACE = Path("D:/DoAnTotNghiep/viqa/workspaces/ws_ccf7ddb71e4b")

NO_QUANTITY = "Không có cột số lượng"


def make_catalog(tmp_path: Path, statements: list[str], manifest: dict[str, Any]) -> Catalog:
    path = tmp_path / "t62.duckdb"
    con = duckdb.connect(str(path))
    for statement in statements:
        con.execute(statement)
    con.close()
    return Catalog(path, manifest=manifest)


def fk(table: str, column: str, ref_table: str, ref_column: str) -> dict[str, str]:
    return {"table": table, "column": column, "ref_table": ref_table, "ref_column": ref_column}


def instacart_statements(quantity: bool = False) -> list[str]:
    extra = ", 2 AS quantity" if quantity else ""
    return [
        "CREATE TABLE orders AS SELECT range AS order_id FROM range(1, 21)",
        "CREATE TABLE prices AS SELECT range AS product_id, 1.5 * range AS price, 1.0 * range AS cost "
        "FROM range(1, 31)",
        # 20 orders, order k holds products 1..(k % 5 + 1); add_to_cart_order runs 1..n per order
        "CREATE TABLE lines AS SELECT o.order_id, p.product_id, "
        "CAST(ROW_NUMBER() OVER (PARTITION BY o.order_id ORDER BY p.product_id) AS INTEGER) "
        f"AS add_to_cart_order{extra} "
        "FROM orders o JOIN prices p ON p.product_id <= o.order_id % 5 + 1",
    ]


INSTACART_MANIFEST = {
    "tables": {
        "orders": {"primary_key": ["order_id"]},
        "lines": {"primary_key": ["order_id", "product_id"]},
        "prices": {"primary_key": ["product_id"]},
    },
    "foreign_keys": [fk("lines", "order_id", "orders", "order_id"), fk("lines", "product_id", "prices", "product_id")],
}


def column(schema: SchemaContext, table: str, name: str) -> ColumnInfo:
    return next(c for t in schema.tables if t.name == table for c in t.columns if c.name == name)


def table_of(schema: SchemaContext, name: str) -> TableInfo:
    return next(t for t in schema.tables if t.name == name)


def test_instacart_like_roles(tmp_path: Path) -> None:
    catalog = make_catalog(tmp_path, instacart_statements(), INSTACART_MANIFEST)
    try:
        schema = catalog.schema_context()
    finally:
        catalog.close()
    assert column(schema, "lines", "add_to_cart_order").role_vi == (
        "số thứ tự 1, 2, 3… trong mỗi order_id, không phải số lượng; không dùng để cộng hay nhân"
    )
    assert column(schema, "prices", "price").role_vi == (
        "đơn giá của mỗi product_id; giá trị bán = cộng price trên các dòng của lines "
        "(mỗi dòng của lines là 1 đơn vị)"
    )
    assert column(schema, "prices", "cost").role_vi == ""
    assert column(schema, "lines", "order_id").role_vi == ""
    assert table_of(schema, "lines").notes_vi == [
        "Không có cột số lượng: mỗi dòng là 1 đơn vị đã bán; đếm số lượng bằng COUNT(*)."
    ]
    assert table_of(schema, "orders").notes_vi == [] and table_of(schema, "prices").notes_vi == []
    prompt = schema.to_prompt()
    assert "add_to_cart_order INTEGER [số thứ tự 1, 2, 3… trong mỗi order_id" in prompt
    assert "\n  * Không có cột số lượng: mỗi dòng là 1 đơn vị đã bán; đếm số lượng bằng COUNT(*)." in prompt


def test_quantity_column_changes_tail(tmp_path: Path) -> None:
    catalog = make_catalog(tmp_path, instacart_statements(quantity=True), INSTACART_MANIFEST)
    try:
        schema = catalog.schema_context()
    finally:
        catalog.close()
    assert column(schema, "prices", "price").role_vi == (
        "đơn giá của mỗi product_id; giá trị bán = cộng price trên các dòng của lines × lines.quantity"
    )
    assert table_of(schema, "lines").notes_vi == []
    assert NO_QUANTITY not in schema.to_prompt()


def test_cost_and_discount_columns_are_not_prices(tmp_path: Path) -> None:
    statements = instacart_statements()
    statements.append("ALTER TABLE prices ADD COLUMN buy_price DOUBLE")
    statements.append("ALTER TABLE prices ADD COLUMN giam_gia DOUBLE")
    catalog = make_catalog(tmp_path, statements, INSTACART_MANIFEST)
    try:
        schema = catalog.schema_context()
    finally:
        catalog.close()
    assert column(schema, "prices", "price").role_vi.startswith("đơn giá")
    assert column(schema, "prices", "buy_price").role_vi == ""
    assert column(schema, "prices", "giam_gia").role_vi == ""


def test_event_table_with_own_money_column_gets_no_price_role(tmp_path: Path) -> None:
    statements = instacart_statements()
    statements.append("ALTER TABLE lines ADD COLUMN thanh_tien DOUBLE")
    catalog = make_catalog(tmp_path, statements, INSTACART_MANIFEST)
    try:
        schema = catalog.schema_context()
    finally:
        catalog.close()
    assert column(schema, "prices", "price").role_vi == ""
    assert table_of(schema, "lines").notes_vi == []
    assert column(schema, "lines", "add_to_cart_order").role_vi.startswith("số thứ tự")


@pytest.mark.skipif(not VNSTORE_DB.is_file(), reason="chưa có data/vnstore.duckdb")
def test_vnstore_has_no_price_role() -> None:
    catalog = Catalog(VNSTORE_DB, manifest=load_manifest(ROOT / "bench" / "vnstore" / "manifest.yaml"))
    try:
        schema = catalog.schema_context()
    finally:
        catalog.close()
    assert not [c.name for t in schema.tables for c in t.columns if c.role_vi]
    assert not [t.name for t in schema.tables if t.notes_vi]


def test_not_a_running_number(tmp_path: Path) -> None:
    statements = [
        "CREATE TABLE orders AS SELECT range AS order_id FROM range(1, 41)",
        # 40 orders of 3 lines; reordered 0/1, rnd random-ish, one always 1, owner_id a foreign key
        "CREATE TABLE lines AS SELECT (range // 3) + 1 AS order_id, range AS line_id, "
        "CAST(range % 2 AS INTEGER) AS reordered, CAST((range * 7919) % 13 AS INTEGER) AS rnd, "
        "CAST(1 AS INTEGER) AS always_one, CAST((range % 3) + 1 AS INTEGER) AS owner_id FROM range(0, 120)",
        "CREATE TABLE owners AS SELECT range AS owner_id FROM range(1, 4)",
    ]
    manifest = {
        "tables": {"orders": {"primary_key": ["order_id"]}, "lines": {"primary_key": ["line_id"]},
                   "owners": {"primary_key": ["owner_id"]}},
        "foreign_keys": [fk("lines", "order_id", "orders", "order_id"), fk("lines", "owner_id", "owners", "owner_id")],
    }
    catalog = make_catalog(tmp_path, statements, manifest)
    try:
        schema = catalog.schema_context()
    finally:
        catalog.close()
    for name in ("reordered", "rnd", "always_one", "owner_id", "order_id", "line_id"):
        assert column(schema, "lines", name).role_vi == "", name


def test_inferred_key_not_written_to_primary_key(tmp_path: Path) -> None:
    statements = ["CREATE TABLE items AS SELECT range AS item_id, range % 3 AS grp, 'x' AS label FROM range(0, 10)"]
    catalog = make_catalog(tmp_path, statements, {})
    try:
        schema = catalog.schema_context()
    finally:
        catalog.close()
    items = table_of(schema, "items")
    assert items.inferred_key == ["item_id"]
    assert items.primary_key == []
    assert "Bảng items (10 dòng), mỗi dòng là một (item_id) không trùng (dò từ dữ liệu)" in schema.to_prompt()


def test_inferred_key_pair_of_foreign_keys(tmp_path: Path) -> None:
    statements = [
        "CREATE TABLE a AS SELECT range AS a_id FROM range(0, 3)",
        "CREATE TABLE b AS SELECT range AS b_id FROM range(0, 3)",
        "CREATE TABLE link AS SELECT x AS a_id, y AS b_id FROM range(0, 3) t(x) CROSS JOIN range(0, 3) u(y)",
    ]
    manifest = {"tables": {"a": {"primary_key": ["a_id"]}, "b": {"primary_key": ["b_id"]}},
                "foreign_keys": [fk("link", "a_id", "a", "a_id"), fk("link", "b_id", "b", "b_id")]}
    catalog = make_catalog(tmp_path, statements, manifest)
    try:
        schema = catalog.schema_context()
    finally:
        catalog.close()
    assert table_of(schema, "link").inferred_key == ["a_id", "b_id"]


def test_switch_off_is_byte_identical(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog = make_catalog(tmp_path, instacart_statements(), INSTACART_MANIFEST)
    try:
        on = catalog.schema_context()
        cur = catalog.cursor()
        monkeypatch.setenv("VIQA_DATA_PROFILE", "0")
        raw = catalog._build_schema_with(cur)
        cur.close()
    finally:
        catalog.close()
    assert raw.to_prompt() != on.to_prompt()
    assert raw.to_prompt() == profile_schema(None, raw).to_prompt()  # type: ignore[arg-type]
    assert all(not c.role_vi for t in raw.tables for c in t.columns)
    assert all(not t.notes_vi and not t.inferred_key for t in raw.tables)


def test_prompt_without_new_fields_is_unchanged() -> None:
    schema = SchemaContext(
        tables=[TableInfo(name="a", columns=[ColumnInfo(name="x", dtype="INTEGER", samples=[1, 2],
                                                         description_vi="Mã")],
                          row_count=2, primary_key=["x"], description_vi="Bảng a")],
        foreign_keys=[ForeignKey(table="a", column="x", ref_table="a", ref_column="x")],
    )
    assert schema.to_prompt() == (
        "Bảng a (2 dòng), khóa chính: x — Bảng a\n  - x INTEGER: Mã | ví dụ: 1, 2\nKhóa ngoại:\n  - a.x -> a.x"
    )


def test_never_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    schema = SchemaContext(
        tables=[
            TableInfo(name='we"ird', columns=[ColumnInfo(name="x_id", dtype="INTEGER")], row_count=5),
            TableInfo(name="ghost", columns=[ColumnInfo(name="y_id", dtype="INTEGER")], row_count=5),
        ],
        foreign_keys=[ForeignKey(table="ghost", column="y_id", ref_table="we\"ird", ref_column="x_id")],
    )
    con = duckdb.connect(":memory:")
    assert profile_schema(con, schema).to_prompt() == schema.to_prompt()

    def boom(*_: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(profile, "_profile", boom)
    assert profile_schema(con, schema) is schema


def test_big_tables_are_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog = make_catalog(tmp_path, instacart_statements(), INSTACART_MANIFEST)
    try:
        monkeypatch.setattr(profile, "PROFILE_MAX_ROWS", 5)
        cur = catalog.cursor()
        schema = profile_schema(cur, catalog.schema_context())
        cur.close()
    finally:
        catalog.close()
    assert table_of(schema, "lines").notes_vi == []
    assert column(schema, "prices", "price").role_vi == ""


@pytest.mark.skipif(not OLIST_DB.is_file(), reason="chưa có data/olist.duckdb")
def test_olist_real_data() -> None:
    manifest = load_manifest(ROOT / "bench" / "retail" / "manifest.yaml")
    catalog = Catalog(OLIST_DB, manifest=manifest)
    try:
        schema = catalog.schema_context()
    finally:
        catalog.close()
    assert "số thứ tự" in column(schema, "order_items", "order_item_id").role_vi
    assert "trong mỗi order_id" in column(schema, "order_items", "order_item_id").role_vi
    assert "trong mỗi order_id" in column(schema, "order_payments", "payment_sequential").role_vi
    assert not [c.name for t in schema.tables for c in t.columns if "đơn giá" in c.role_vi]


@pytest.mark.skipif(not (WORKSPACE / "data.duckdb").is_file(), reason="chưa có workspace ws_ccf7ddb71e4b")
def test_real_workspace_three_notes() -> None:
    catalog = Catalog(WORKSPACE / "data.duckdb", manifest=load_manifest(WORKSPACE / "manifest.yaml"))
    try:
        schema = catalog.schema_context()
    finally:
        catalog.close()
    roles = [(t.name, c.name) for t in schema.tables for c in t.columns if c.role_vi]
    notes = [(t.name, n) for t in schema.tables for n in t.notes_vi]
    assert ("sampled_order_products", "add_to_cart_order") in roles
    assert any(name == "products_prices" and "đơn giá" in column(schema, name, col).role_vi for name, col in roles)
    assert any(name == "sampled_order_products" and NO_QUANTITY in note for name, note in notes)
    assert len(roles) + len(notes) == 3
