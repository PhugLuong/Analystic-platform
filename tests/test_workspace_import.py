from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import duckdb
import pytest
import yaml
from openpyxl import Workbook

from viqa.bench.__main__ import main as bench_main
from viqa.catalog import Catalog
from viqa.executor import execute
from viqa.manifest import check_manifest, load_manifest
from viqa.workspaces import ImportLimits, SourceFile, WorkspaceImportError, import_workspace, paste_to_source
from viqa.workspaces.__main__ import main as workspace_main
from viqa.workspaces.importer import infer_foreign_keys, safe_identifier


def source(tmp_path: Path, name: str, content: str | bytes) -> SourceFile:
    path = tmp_path / f"src_{len(list(tmp_path.glob('src_*')))}{Path(name).suffix}"
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return SourceFile(path, name)


@pytest.mark.parametrize(
    ("raw", "fallback", "expected"),
    [
        ("Ngày đặt hàng", "cot_1", "ngay_dat_hang"),
        ("Đơn giá (VNĐ)", "cot_2", "don_gia_vnd"),
        ("order", "cot_1", "order_"),
        ("2019", "cot_1", "c_2019"),
        ("", "cot_3", "cot_3"),
        ("CustomerID", "cot_1", "customer_id"),
        ("OrderDetailID", "cot_1", "order_detail_id"),
        ("PostalCode", "cot_1", "postal_code"),
        ("SKU", "cot_1", "sku"),
        ("Customer ID", "cot_1", "customer_id"),
    ],
)
def test_safe_identifier_examples(raw, fallback, expected):
    assert safe_identifier(raw, set(), {"order"}, fallback) == expected


def test_safe_identifier_deduplicates_and_limits_length():
    first = safe_identifier("Bán hàng", set(), set(), "bang_1")
    second = safe_identifier("ban_hang", {first}, set(), "bang_2")
    long = safe_identifier("a" * 80, set(), set(), "bang_1")
    assert (first, second) == ("ban_hang", "ban_hang_2")
    assert len(long) == 63


def test_import_two_csvs_infers_types_keys_and_manifest(tmp_path):
    customers = source(
        tmp_path, "customers.csv", "customer_id,Tên khách,Ngày đăng ký\n1,An,2018-01-05\n2,Bình,2019-02-06\n"
    )
    orders = source(tmp_path, "orders.csv", "order_id,customer_id,Số tiền\n10,1,1.5\n11,2,2.75\n")
    root = tmp_path / "workspaces"

    workspace = import_workspace([customers, orders], root, "Thử")
    directory = root / workspace["id"]
    manifest = load_manifest(directory / "manifest.yaml")
    con = duckdb.connect(str(directory / "data.duckdb"), read_only=True)
    try:
        assert con.execute("DESCRIBE customers").fetchall()[0][1] == "BIGINT"
        assert dict((row[0], row[1]) for row in con.execute("DESCRIBE customers").fetchall())["ngay_dang_ky"] == "DATE"
        assert dict((row[0], row[1]) for row in con.execute("DESCRIBE orders").fetchall())["so_tien"] == "DOUBLE"
        assert check_manifest(manifest, con) == []
    finally:
        con.close()
    assert manifest["tables"]["customers"]["primary_key"] == ["customer_id"]
    assert manifest["tables"]["orders"]["primary_key"] == ["order_id"]
    assert manifest["foreign_keys"] == [
        {"table": "orders", "column": "customer_id", "ref_table": "customers", "ref_column": "customer_id"}
    ]


def test_foreign_key_requires_95_percent_coverage(tmp_path):
    parent = source(tmp_path, "customers.csv", "customer_id,name\n1,A\n2,B\n")
    child = source(tmp_path, "orders.csv", "order_id,customer_id\n10,1\n11,999\n")
    workspace = import_workspace([parent, child], tmp_path / "root", "Half")
    assert workspace["foreign_keys"] == []


def test_bom_semicolon_and_tsv_are_supported(tmp_path):
    sources = [
        source(tmp_path, "bom.csv", b"\xef\xbb\xbfid,name\n1,A\n"),
        source(tmp_path, "semi.csv", "id;name\n1;A\n"),
        source(tmp_path, "tab.tsv", "id\tname\n1\tA\n"),
    ]
    workspace = import_workspace(sources, tmp_path / "root", "Formats")
    catalog = Catalog(tmp_path / "root" / workspace["id"] / "data.duckdb")
    try:
        contexts = {table.name: table for table in catalog.schema_context().tables}
    finally:
        catalog.close()
    assert contexts["bom"].columns[0].name == "id"
    assert {item.name for item in contexts.values()} == {"bom", "semi", "tab"}


@pytest.mark.parametrize("payload", ["đ\nx\n".encode("cp1258"), "café\nété\n".encode("latin-1")])
def test_non_utf8_is_rejected(tmp_path, payload):
    with pytest.raises(WorkspaceImportError, match="không phải UTF-8"):
        import_workspace([source(tmp_path, "bad.csv", payload)], tmp_path / "root", "Bad")


def test_json_nested_value_becomes_varchar_and_object_is_rejected(tmp_path):
    nested = source(tmp_path, "nested.json", json.dumps([{"id": 1, "a": {"b": 1}}]))
    workspace = import_workspace([nested], tmp_path / "root", "JSON")
    con = duckdb.connect(str(tmp_path / "root" / workspace["id"] / "data.duckdb"), read_only=True)
    try:
        assert dict((row[0], row[1]) for row in con.execute("DESCRIBE nested").fetchall())["a"] == "VARCHAR"
        assert json.loads(con.execute("SELECT a FROM nested").fetchone()[0]) == {"b": 1}
    finally:
        con.close()
    with pytest.raises(WorkspaceImportError, match="JSON phải là mảng các đối tượng"):
        import_workspace([source(tmp_path, "object.json", '{"id": 1}')], tmp_path / "other", "Bad")


def test_xlsx_multiple_sheets_datetime_and_empty_workbook(tmp_path):
    path = tmp_path / "src.xlsx"
    book = Workbook()
    first = book.active
    first.title = "Bán hàng"
    first.append(["id", "created_at"])
    first.append([1, datetime(2024, 1, 2, 3, 4, 5)])
    second = book.create_sheet("Chi tiết")
    second.append(["id", "name"])
    second.append([2, "B"])
    book.create_sheet("Rỗng")
    book.save(path)
    workspace = import_workspace([SourceFile(path, "report.xlsx")], tmp_path / "root", "XLSX")
    assert [table["name"] for table in workspace["tables"]] == ["ban_hang", "chi_tiet"]
    con = duckdb.connect(str(tmp_path / "root" / workspace["id"] / "data.duckdb"), read_only=True)
    try:
        columns = dict((row[0], row[1]) for row in con.execute("DESCRIBE ban_hang").fetchall())
        assert columns["created_at"] == "TIMESTAMP"
    finally:
        con.close()

    empty = tmp_path / "empty.xlsx"
    empty_book = Workbook()
    empty_book.save(empty)
    with pytest.raises(WorkspaceImportError, match="không có dòng dữ liệu"):
        import_workspace([SourceFile(empty, "empty.xlsx")], tmp_path / "empty-root", "Empty")


@pytest.mark.parametrize(
    ("text", "suffix"),
    [("a\tb\n1\t2", ".tsv"), ('[{"a": 1}]', ".json"), ("a,b\n1,2", ".csv")],
)
def test_paste_to_source_detects_format(tmp_path, text, suffix):
    value = paste_to_source(text, "Dữ liệu", tmp_path, 2)
    assert value.path.name == f"src_2{suffix}"
    assert value.original_name.endswith(suffix)


def test_paste_to_source_rejects_empty_text(tmp_path):
    with pytest.raises(WorkspaceImportError, match="Chưa có dữ liệu"):
        paste_to_source("  ", "x", tmp_path, 0)


def test_input_limits_and_extensions(tmp_path):
    with pytest.raises(WorkspaceImportError, match="từ 1 đến 10 file"):
        import_workspace([], tmp_path / "a", "x")
    many = [source(tmp_path, f"f{i}.csv", "id\n1\n") for i in range(11)]
    with pytest.raises(WorkspaceImportError, match="từ 1 đến 10 file"):
        import_workspace(many, tmp_path / "b", "x")
    with pytest.raises(WorkspaceImportError, match="chỉ nhận CSV, TSV, JSON hoặc XLSX"):
        import_workspace([source(tmp_path, "bad.txt", "x")], tmp_path / "c", "x")
    too_big = source(tmp_path, "big.csv", "id\n12345\n")
    with pytest.raises(WorkspaceImportError, match="vượt quá"):
        import_workspace([too_big], tmp_path / "d", "x", ImportLimits(max_file_bytes=3))


def test_vietnamese_keys_and_relationships_from_xlsx_sheets(tmp_path):
    path = tmp_path / "sales.xlsx"
    book = Workbook()
    orders = book.active
    orders.title = "Đơn hàng"
    orders.append(["Mã đơn", "Mã KH", "Ngày đặt", "Thành tiền"])
    orders.append(["D01", "KH01", "2026-01-01", 100])
    orders.append(["D02", "KH02", "2026-01-02", 200])
    customers = book.create_sheet("Khách hàng")
    customers.append(["Mã KH", "Tên KH"])
    customers.append(["KH01", "An"])
    customers.append(["KH02", "Bình"])
    book.save(path)

    workspace = import_workspace([SourceFile(path, "sales.xlsx")], tmp_path / "root", "Bán hàng")
    manifest = load_manifest(tmp_path / "root" / workspace["id"] / "manifest.yaml")

    assert manifest["tables"]["don_hang"]["primary_key"] == ["ma_don"]
    assert manifest["tables"]["khach_hang"]["primary_key"] == ["ma_kh"]
    assert manifest["foreign_keys"] == [{
        "table": "don_hang", "column": "ma_kh", "ref_table": "khach_hang", "ref_column": "ma_kh",
    }]


def test_foreign_key_requires_matching_type_family(tmp_path):
    con = duckdb.connect()
    try:
        con.execute("CREATE TABLE customers(id BIGINT); INSERT INTO customers VALUES (1), (2)")
        con.execute("CREATE TABLE orders(id VARCHAR); INSERT INTO orders VALUES ('1'), ('2')")
        tables = {
            "customers": {"primary_key": ["id"], "columns": {"id": "Mã"}},
            "orders": {"primary_key": [], "columns": {"id": "Mã"}},
        }
        assert infer_foreign_keys(con, tables) == []
    finally:
        con.close()


def test_primary_key_rejects_null_and_header_only_csv(tmp_path):
    nullable = source(tmp_path, "items.csv", "id,name\n1,A\n,B\n")
    workspace = import_workspace([nullable], tmp_path / "root", "Nullable")
    manifest = load_manifest(tmp_path / "root" / workspace["id"] / "manifest.yaml")
    assert manifest["tables"]["items"]["primary_key"] == []

    with pytest.raises(WorkspaceImportError, match="không có dòng dữ liệu"):
        import_workspace([source(tmp_path, "empty.csv", "id,name\n")], tmp_path / "empty", "Empty")


@pytest.mark.parametrize(
    ("name", "content", "workspace_name"),
    [
        ("bad.txt", "x", "Valid"),
        ("empty.csv", "id\n", "Valid"),
        ("valid.csv", "id\n1\n", ""),
    ],
)
def test_import_errors_do_not_contain_markdown_emphasis(tmp_path, name, content, workspace_name):
    with pytest.raises(WorkspaceImportError) as caught:
        import_workspace([source(tmp_path, name, content)], tmp_path / "root", workspace_name)
    assert "**" not in str(caught.value)


def test_failed_second_source_is_atomic(tmp_path):
    good = source(tmp_path, "good.csv", "id\n1\n")
    bad = source(tmp_path, "bad.csv", "id\n1\n2\n")
    root = tmp_path / "root"
    with pytest.raises(WorkspaceImportError):
        import_workspace([good, bad], root, "Atomic", ImportLimits(max_rows_per_table=1))
    assert not root.exists() or not [path for path in root.iterdir() if path.name.startswith("ws_")]
    assert not list(root.glob(".tmp-*"))


def test_original_name_cannot_escape_root(tmp_path):
    item = source(tmp_path, "safe.csv", "id\n1\n")
    item = SourceFile(item.path, "../../evil.csv")
    workspace = import_workspace([item], tmp_path / "root", "Safe")
    assert workspace["tables"][0]["name"] == "evil"
    assert not (tmp_path / "evil.csv").exists()


def test_imported_catalog_blocks_file_reads(tmp_path):
    item = source(tmp_path, "safe.csv", "id\n1\n")
    workspace = import_workspace([item], tmp_path / "root", "Safe")
    catalog = Catalog(tmp_path / "root" / workspace["id"] / "data.duckdb")
    try:
        result = execute(catalog, f"SELECT * FROM read_csv('{item.path.as_posix()}')", 10, 2)
        assert result.error
    finally:
        catalog.close()


def test_cli_import_is_compatible_with_benchmark_and_sample_refuses_existing(tmp_path, capsys):
    customers = tmp_path / "customers.csv"
    customers.write_text("customer_id,name\n1,A\n", encoding="utf-8")
    orders = tmp_path / "orders.csv"
    orders.write_text("order_id,customer_id\n10,1\n", encoding="utf-8")
    root = tmp_path / "root"
    assert workspace_main(["import", "--root", str(root), "--name", "Thử", str(customers), str(orders)]) == 0
    workspace = json.loads(capsys.readouterr().out)
    directory = root / workspace["id"]
    cases = tmp_path / "cases.yaml"
    cases.write_text(
        yaml.safe_dump({
            "version": 1,
            "cases": [{
                "id": "count_orders",
                "question": "Có bao nhiêu đơn?",
                "group": "single_table",
                "split": "dev",
                "gold_sql": "SELECT COUNT(*) FROM orders",
            }],
        }, allow_unicode=True),
        encoding="utf-8",
    )
    assert bench_main([
        "check-gold", "--db", str(directory / "data.duckdb"),
        "--manifest", str(directory / "manifest.yaml"), "--cases", str(cases),
    ]) == 0
    destination = tmp_path / "sample"
    destination.mkdir()
    assert workspace_main(["import-sample", "--dest", str(destination), "--name", "S", str(customers)]) == 2


def test_camel_case_and_number_keys_are_inferred(tmp_path):
    """T15d: Northwind/classicmodels-style headers (BIRD retail_world, car_retails) get keys and joins."""
    customers = source(tmp_path, "Customers.csv", "CustomerNumber,CustomerName\n1,A\n2,B\n")
    orders = source(tmp_path, "Orders.csv", "OrderNumber,CustomerNumber,OrderDate\n10,1,2024-01-01\n11,2,2024-01-02\n")
    details = source(tmp_path, "OrderDetails.csv", "OrderDetailID,OrderNumber,Qty\n1,10,3\n2,11,1\n")
    workspace = import_workspace([customers, orders, details], tmp_path / "root", "Camel")
    joins = {(fk["table"], fk["column"], fk["ref_table"]) for fk in workspace["foreign_keys"]}
    assert joins == {("orders", "customer_number", "customers"), ("order_details", "order_number", "orders")}
