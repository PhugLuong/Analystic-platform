import csv
import hashlib
import os
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

from viqa.catalog import Catalog

CSV_ROWS: dict[str, tuple[list[str], list[list[str]]]] = {
    "olist_customers_dataset.csv": (
        ["customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city", "customer_state"],
        [["c1", "u1", "01037", "sao paulo", "SP"]],
    ),
    "olist_geolocation_dataset.csv": (
        ["geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng", "geolocation_city", "geolocation_state"],
        [["01037", "-23.5", "-46.6", "sao paulo", "SP"]],
    ),
    "olist_order_items_dataset.csv": (
        ["order_id", "order_item_id", "product_id", "seller_id", "shipping_limit_date", "price", "freight_value"],
        [["o1", "1", "p3", "s1", "2018-01-03 10:00:00", "12.30", "2.00"]],
    ),
    "olist_order_payments_dataset.csv": (
        ["order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"],
        [["o1", "1", "credit_card", "1", "14.30"]],
    ),
    "olist_order_reviews_dataset.csv": (
        [
            "review_id",
            "order_id",
            "review_score",
            "review_comment_title",
            "review_comment_message",
            "review_creation_date",
            "review_answer_timestamp",
        ],
        [["r1", "o1", "5", "Otimo", "Produto otimo", "2018-01-05 00:00:00", "2018-01-06 12:00:00"]],
    ),
    "olist_orders_dataset.csv": (
        [
            "order_id",
            "customer_id",
            "order_status",
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ],
        [
            [
                "o1",
                "c1",
                "delivered",
                "2018-01-01 10:00:00",
                "",
                "2018-01-02 10:00:00",
                "2018-01-04 10:00:00",
                "2018-01-05 00:00:00",
            ]
        ],
    ),
    "olist_products_dataset.csv": (
        [
            "product_id",
            "product_category_name",
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_weight_g",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ],
        [
            ["p1", "beleza", "10", "20", "1", "100", "10", "5", "8"],
            ["p2", "", "", "", "", "", "", "", ""],
            ["p3", "pc_gamer", "12", "24", "2", "200", "20", "10", "16"],
        ],
    ),
    "olist_sellers_dataset.csv": (
        ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"],
        [["s1", "01037", "sao paulo", "SP"]],
    ),
    "product_category_name_translation.csv": (
        ["product_category_name", "product_category_name_english"],
        [["beleza", "beauty"]],
    ),
}


def write_tiny_olist(src_dir: Path) -> dict[str, str]:
    src_dir.mkdir()
    for filename, (header, rows) in CSV_ROWS.items():
        with (src_dir / filename).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(rows)
    return {filename: hashlib.sha256((src_dir / filename).read_bytes()).hexdigest() for filename in CSV_ROWS}


def build_tiny_database(tmp_path: Path) -> Path:
    from viqa.datasets.olist import build_database

    src_dir = tmp_path / "raw"
    hashes = write_tiny_olist(src_dir)
    db_path = tmp_path / "olist.duckdb"
    build_database(src_dir, db_path, expected_sha256=hashes, expected_rows=None)
    return db_path


EXPECTED_SCHEMA = {
    "customers": [
        ("customer_id", "VARCHAR"),
        ("customer_unique_id", "VARCHAR"),
        ("customer_zip_code_prefix", "VARCHAR"),
        ("customer_city", "VARCHAR"),
        ("customer_state", "VARCHAR"),
    ],
    "sellers": [
        ("seller_id", "VARCHAR"),
        ("seller_zip_code_prefix", "VARCHAR"),
        ("seller_city", "VARCHAR"),
        ("seller_state", "VARCHAR"),
    ],
    "product_categories": [
        ("product_category_name", "VARCHAR"),
        ("product_category_name_english", "VARCHAR"),
    ],
    "products": [
        ("product_id", "VARCHAR"),
        ("product_category_name", "VARCHAR"),
        ("product_name_length", "INTEGER"),
        ("product_description_length", "INTEGER"),
        ("product_photos_qty", "INTEGER"),
        ("product_weight_g", "INTEGER"),
        ("product_length_cm", "INTEGER"),
        ("product_height_cm", "INTEGER"),
        ("product_width_cm", "INTEGER"),
    ],
    "orders": [
        ("order_id", "VARCHAR"),
        ("customer_id", "VARCHAR"),
        ("order_status", "VARCHAR"),
        ("order_purchase_timestamp", "TIMESTAMP"),
        ("order_approved_at", "TIMESTAMP"),
        ("order_delivered_carrier_date", "TIMESTAMP"),
        ("order_delivered_customer_date", "TIMESTAMP"),
        ("order_estimated_delivery_date", "TIMESTAMP"),
    ],
    "order_items": [
        ("order_id", "VARCHAR"),
        ("order_item_id", "INTEGER"),
        ("product_id", "VARCHAR"),
        ("seller_id", "VARCHAR"),
        ("shipping_limit_date", "TIMESTAMP"),
        ("price", "DECIMAL(10,2)"),
        ("freight_value", "DECIMAL(10,2)"),
    ],
    "order_payments": [
        ("order_id", "VARCHAR"),
        ("payment_sequential", "INTEGER"),
        ("payment_type", "VARCHAR"),
        ("payment_installments", "INTEGER"),
        ("payment_value", "DECIMAL(10,2)"),
    ],
    "order_reviews": [
        ("review_id", "VARCHAR"),
        ("order_id", "VARCHAR"),
        ("review_score", "INTEGER"),
        ("review_comment_title", "VARCHAR"),
        ("review_comment_message", "VARCHAR"),
        ("review_creation_date", "TIMESTAMP"),
        ("review_answer_timestamp", "TIMESTAMP"),
    ],
}


def test_01_build_creates_exact_schema_and_excludes_geolocation(tmp_path):
    db_path = build_tiny_database(tmp_path)
    with duckdb.connect(str(db_path), read_only=True) as con:
        tables = [
            row[0]
            for row in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY 1"
            ).fetchall()
        ]
        assert tables == sorted(EXPECTED_SCHEMA)
        for table, expected in EXPECTED_SCHEMA.items():
            described = [(row[0], row[1]) for row in con.execute(f'DESCRIBE "{table}"').fetchall()]
            assert described == expected


def test_02_build_preserves_values_nulls_and_renames_columns(tmp_path):
    from decimal import Decimal

    db_path = build_tiny_database(tmp_path)
    with duckdb.connect(str(db_path), read_only=True) as con:
        assert con.execute("SELECT customer_zip_code_prefix FROM customers").fetchone()[0] == "01037"
        assert con.execute("SELECT price FROM order_items").fetchone()[0] == Decimal("12.30")
        assert con.execute("SELECT order_approved_at FROM orders").fetchone()[0] is None
        product_columns = [row[0] for row in con.execute("DESCRIBE products").fetchall()]
        assert "product_name_length" in product_columns
        assert "product_description_length" in product_columns
        assert "product_name_lenght" not in product_columns
        assert "product_description_lenght" not in product_columns


def test_03_category_fixes_remove_product_fk_orphans(tmp_path):
    from viqa.manifest import check_manifest, load_manifest

    db_path = build_tiny_database(tmp_path)
    manifest_path = Path(__file__).parents[1] / "bench" / "retail" / "manifest.yaml"
    manifest = load_manifest(manifest_path)

    with duckdb.connect(str(db_path), read_only=True) as con:
        categories = dict(con.execute("SELECT * FROM product_categories").fetchall())
        assert categories["pc_gamer"] == "pc_gamer"
        assert categories["portateis_cozinha_e_preparadores_de_alimentos"] == "portable_kitchen_and_food_preparers"
        assert check_manifest(manifest, con) == []


def test_04_hash_and_row_count_failures_leave_no_database(tmp_path):
    from viqa.datasets.olist import BuildError, build_database

    src_dir = tmp_path / "raw"
    hashes = write_tiny_olist(src_dir)
    db_path = tmp_path / "olist.duckdb"

    bad_hashes = dict(hashes)
    bad_hashes["olist_orders_dataset.csv"] = "0" * 64
    with pytest.raises(BuildError, match="olist_orders_dataset.csv"):
        build_database(src_dir, db_path, expected_sha256=bad_hashes, expected_rows=None)
    assert not db_path.exists()
    assert not Path(f"{db_path}.tmp").exists()

    with pytest.raises(BuildError, match="customers"):
        build_database(src_dir, db_path, expected_sha256=hashes, expected_rows={"customers": 999})
    assert not db_path.exists()
    assert not Path(f"{db_path}.tmp").exists()


def test_05_existing_output_requires_force_and_is_atomically_replaced(tmp_path):
    from viqa.datasets.olist import BuildError, build_database

    src_dir = tmp_path / "raw"
    hashes = write_tiny_olist(src_dir)
    db_path = tmp_path / "olist.duckdb"
    db_path.write_bytes(b"old database")

    with pytest.raises(BuildError, match="đã tồn tại"):
        build_database(src_dir, db_path, expected_sha256=hashes, expected_rows=None)
    assert db_path.read_bytes() == b"old database"

    build_database(src_dir, db_path, force=True, expected_sha256=hashes, expected_rows=None)
    with duckdb.connect(str(db_path), read_only=True) as con:
        assert con.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 1

    previous_database = db_path.read_bytes()
    with pytest.raises(BuildError, match="customers"):
        build_database(
            src_dir,
            db_path,
            force=True,
            expected_sha256=hashes,
            expected_rows={"customers": 999},
        )
    assert db_path.read_bytes() == previous_database


def test_06_missing_source_and_bad_header_are_rejected(tmp_path):
    from viqa.datasets.olist import BuildError, build_database

    missing_src = tmp_path / "missing"
    hashes = write_tiny_olist(missing_src)
    missing_name = "olist_sellers_dataset.csv"
    (missing_src / missing_name).unlink()
    hashes.pop(missing_name)
    with pytest.raises(BuildError, match=missing_name):
        build_database(missing_src, tmp_path / "missing.duckdb", expected_sha256=hashes, expected_rows=None)

    bad_src = tmp_path / "bad_header"
    hashes = write_tiny_olist(bad_src)
    orders_path = bad_src / "olist_orders_dataset.csv"
    rows = list(csv.reader(orders_path.open(encoding="utf-8", newline="")))
    with orders_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerows([row[:-1] for row in rows])
    hashes[orders_path.name] = hashlib.sha256(orders_path.read_bytes()).hexdigest()
    with pytest.raises(BuildError, match="Header"):
        build_database(bad_src, tmp_path / "bad.duckdb", expected_sha256=hashes, expected_rows=None)


def test_06b_utf8_bom_in_source_header_is_accepted(tmp_path):
    from viqa.datasets.olist import build_database

    src_dir = tmp_path / "bom"
    hashes = write_tiny_olist(src_dir)
    categories_path = src_dir / "product_category_name_translation.csv"
    categories_path.write_bytes(b"\xef\xbb\xbf" + categories_path.read_bytes())
    hashes[categories_path.name] = hashlib.sha256(categories_path.read_bytes()).hexdigest()

    db_path = tmp_path / "bom.duckdb"
    build_database(src_dir, db_path, expected_sha256=hashes, expected_rows=None)
    with duckdb.connect(str(db_path), read_only=True) as con:
        assert con.execute("SELECT COUNT(*) FROM product_categories").fetchone()[0] == 3


def test_07_build_report_and_catalog_are_usable(tmp_path):
    from viqa.datasets.olist import DATA_FIXES, build_database

    src_dir = tmp_path / "raw"
    hashes = write_tiny_olist(src_dir)
    db_path = tmp_path / "olist.duckdb"
    report = build_database(src_dir, db_path, expected_sha256=hashes, expected_rows=None)

    import json

    on_disk = json.loads(Path(f"{db_path}.build.json").read_text(encoding="utf-8"))
    assert on_disk == report
    assert report["row_counts"] == {
        "customers": 1,
        "sellers": 1,
        "product_categories": 3,
        "products": 3,
        "orders": 1,
        "order_items": 1,
        "order_payments": 1,
        "order_reviews": 1,
    }
    assert report["data_fixes"] == DATA_FIXES
    assert report["excluded_files"] == ["olist_geolocation_dataset.csv"]
    catalog = Catalog(db_path)
    try:
        assert catalog.table_names() == sorted(EXPECTED_SCHEMA)
    finally:
        catalog.close()


def test_cli_uses_utf8_output_on_legacy_windows_code_page(tmp_path):
    db_path = build_tiny_database(tmp_path)
    manifest_path = Path(__file__).parents[1] / "bench" / "retail" / "manifest.yaml"
    script = (
        "import sys; from viqa.datasets.olist import main; "
        f"sys.exit(main(['check', '--db', r'{db_path}', '--manifest', r'{manifest_path}']))"
    )
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "cp1252"
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, env=env, check=False)
    assert result.returncode == 0
    assert "Số bảng: 8" in result.stdout.decode("utf-8")
