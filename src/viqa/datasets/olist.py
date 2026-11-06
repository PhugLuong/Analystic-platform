"""Build and validate the Olist retail DuckDB database."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from viqa.catalog import Catalog
from viqa.manifest import check_manifest, load_manifest

SOURCE_SHA256: dict[str, str] = {
    "olist_customers_dataset.csv": "983a422239e1712ded753b3bf9ecf47dc73f144d306029dcfa99e70a226883d2",
    "olist_geolocation_dataset.csv": "b514f6fc991b9566aeba02aa5d67e2c3630f034b60a0e05aa0d082a3b66d88d6",
    "olist_order_items_dataset.csv": "0bc4d068c4fe38cbb01bd90e8746e3c613fe7b4baef75fab7b0e329701c3e279",
    "olist_order_payments_dataset.csv": "4f713964f2815dbbaa40b9488268c55aac3627bfce5aa96cf58d1f3616de3cc0",
    "olist_order_reviews_dataset.csv": "012b61c7593e34f51fa614efdf802b9c7056ce6aae5307ddb93236e7cfc797d7",
    "olist_orders_dataset.csv": "8df58ef3d2d7e9944010f7beecd9b75367f5588ec6e3c91cec19ae3345ef9ecf",
    "olist_products_dataset.csv": "3e6569628a17fbc75fd206ee357b59e20364b9afa90f5b6cd5b4d624c58aa9cc",
    "olist_sellers_dataset.csv": "1f643d2b950373b85735e7794b20986f528d7a000432e7c6f9bcbb44d0846a0e",
    "product_category_name_translation.csv": "a81f0d1f27b27e7293f761bc79e3ce8f348ee39c4b3ed3e49bde38f478586278",
}

EXPECTED_ROWS: dict[str, int] = {
    "customers": 99_441,
    "sellers": 3_095,
    "product_categories": 73,
    "products": 32_951,
    "orders": 99_441,
    "order_items": 112_650,
    "order_payments": 103_886,
    "order_reviews": 99_224,
}

DATA_FIXES = [
    "Đổi tên product_name_lenght thành product_name_length và "
    "product_description_lenght thành product_description_length.",
    "Thêm 2 danh mục còn thiếu (pc_gamer và portateis_cozinha_e_preparadores_de_alimentos) vào product_categories.",
]

_TABLES: dict[str, tuple[str, list[tuple[str, str, str]]]] = {
    "customers": (
        "olist_customers_dataset.csv",
        [
            ("customer_id", "customer_id", "VARCHAR"),
            ("customer_unique_id", "customer_unique_id", "VARCHAR"),
            ("customer_zip_code_prefix", "customer_zip_code_prefix", "VARCHAR"),
            ("customer_city", "customer_city", "VARCHAR"),
            ("customer_state", "customer_state", "VARCHAR"),
        ],
    ),
    "sellers": (
        "olist_sellers_dataset.csv",
        [
            ("seller_id", "seller_id", "VARCHAR"),
            ("seller_zip_code_prefix", "seller_zip_code_prefix", "VARCHAR"),
            ("seller_city", "seller_city", "VARCHAR"),
            ("seller_state", "seller_state", "VARCHAR"),
        ],
    ),
    "product_categories": (
        "product_category_name_translation.csv",
        [
            ("product_category_name", "product_category_name", "VARCHAR"),
            ("product_category_name_english", "product_category_name_english", "VARCHAR"),
        ],
    ),
    "products": (
        "olist_products_dataset.csv",
        [
            ("product_id", "product_id", "VARCHAR"),
            ("product_category_name", "product_category_name", "VARCHAR"),
            ("product_name_lenght", "product_name_length", "INTEGER"),
            ("product_description_lenght", "product_description_length", "INTEGER"),
            ("product_photos_qty", "product_photos_qty", "INTEGER"),
            ("product_weight_g", "product_weight_g", "INTEGER"),
            ("product_length_cm", "product_length_cm", "INTEGER"),
            ("product_height_cm", "product_height_cm", "INTEGER"),
            ("product_width_cm", "product_width_cm", "INTEGER"),
        ],
    ),
    "orders": (
        "olist_orders_dataset.csv",
        [
            ("order_id", "order_id", "VARCHAR"),
            ("customer_id", "customer_id", "VARCHAR"),
            ("order_status", "order_status", "VARCHAR"),
            ("order_purchase_timestamp", "order_purchase_timestamp", "TIMESTAMP"),
            ("order_approved_at", "order_approved_at", "TIMESTAMP"),
            ("order_delivered_carrier_date", "order_delivered_carrier_date", "TIMESTAMP"),
            ("order_delivered_customer_date", "order_delivered_customer_date", "TIMESTAMP"),
            ("order_estimated_delivery_date", "order_estimated_delivery_date", "TIMESTAMP"),
        ],
    ),
    "order_items": (
        "olist_order_items_dataset.csv",
        [
            ("order_id", "order_id", "VARCHAR"),
            ("order_item_id", "order_item_id", "INTEGER"),
            ("product_id", "product_id", "VARCHAR"),
            ("seller_id", "seller_id", "VARCHAR"),
            ("shipping_limit_date", "shipping_limit_date", "TIMESTAMP"),
            ("price", "price", "DECIMAL(10,2)"),
            ("freight_value", "freight_value", "DECIMAL(10,2)"),
        ],
    ),
    "order_payments": (
        "olist_order_payments_dataset.csv",
        [
            ("order_id", "order_id", "VARCHAR"),
            ("payment_sequential", "payment_sequential", "INTEGER"),
            ("payment_type", "payment_type", "VARCHAR"),
            ("payment_installments", "payment_installments", "INTEGER"),
            ("payment_value", "payment_value", "DECIMAL(10,2)"),
        ],
    ),
    "order_reviews": (
        "olist_order_reviews_dataset.csv",
        [
            ("review_id", "review_id", "VARCHAR"),
            ("order_id", "order_id", "VARCHAR"),
            ("review_score", "review_score", "INTEGER"),
            ("review_comment_title", "review_comment_title", "VARCHAR"),
            ("review_comment_message", "review_comment_message", "VARCHAR"),
            ("review_creation_date", "review_creation_date", "TIMESTAMP"),
            ("review_answer_timestamp", "review_answer_timestamp", "TIMESTAMP"),
        ],
    ),
}


class BuildError(RuntimeError):
    """Raised when Olist source validation or database creation fails."""


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_sources(src_dir: Path, expected_sha256: Mapping[str, str] | None) -> dict[str, str]:
    for filename, columns in ((value[0], value[1]) for value in _TABLES.values()):
        path = src_dir / filename
        if not path.is_file():
            raise BuildError(f"Thiếu file nguồn: {filename}")
        with path.open(encoding="utf-8-sig", newline="") as handle:
            header = next(csv.reader(handle), None)
        expected_header = [source for source, _, _ in columns]
        if header != expected_header:
            raise BuildError(f"Header không hợp lệ trong {filename}: cần {expected_header}, nhận {header}")

    calculated: dict[str, str] = {}
    if expected_sha256 is not None:
        mismatches: list[str] = []
        for filename, expected in expected_sha256.items():
            path = src_dir / filename
            if not path.is_file():
                mismatches.append(f"{filename} (thiếu file)")
                continue
            actual = _hash_file(path)
            calculated[filename] = actual
            if actual.lower() != expected.lower():
                mismatches.append(filename)
        if mismatches:
            raise BuildError(f"SHA-256 không khớp: {', '.join(mismatches)}")
    return calculated


def _create_table(con: duckdb.DuckDBPyConnection, src_dir: Path, table: str) -> None:
    filename, columns = _TABLES[table]
    column_types = ", ".join(f"'{source}': '{dtype}'" for source, _, dtype in columns)
    selection = ", ".join(
        f'"{source}" AS "{target}"' if source != target else f'"{source}"' for source, target, _ in columns
    )
    source_path = (src_dir / filename).as_posix().replace("'", "''")
    con.execute(
        f'CREATE TABLE "{table}" AS SELECT {selection} FROM read_csv('
        f"'{source_path}', header=true, columns={{{column_types}}}, "
        "timestampformat='%Y-%m-%d %H:%M:%S', nullstr='')"
    )


def build_database(
    src_dir: Path,
    out_path: Path,
    *,
    force: bool = False,
    expected_sha256: Mapping[str, str] | None = SOURCE_SHA256,
    expected_rows: Mapping[str, int] | None = EXPECTED_ROWS,
) -> dict[str, Any]:
    """Build Olist atomically, return its report, and write `<out_path>.build.json`."""
    src_dir = Path(src_dir)
    out_path = Path(out_path)
    source_hashes = _validate_sources(src_dir, expected_sha256)
    if out_path.exists() and not force:
        raise BuildError(f"File đích đã tồn tại: {out_path}")

    temporary_path = Path(f"{out_path}.tmp")
    if temporary_path.exists():
        temporary_path.unlink()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    row_counts: dict[str, int] = {}
    try:
        con = duckdb.connect(str(temporary_path))
        try:
            for table in _TABLES:
                _create_table(con, src_dir, table)
            con.execute(
                "INSERT INTO product_categories VALUES "
                "('pc_gamer', 'pc_gamer'), "
                "('portateis_cozinha_e_preparadores_de_alimentos', "
                "'portable_kitchen_and_food_preparers')"
            )
            row_counts = {table: con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] for table in _TABLES}
            if expected_rows is not None:
                mismatches = [
                    f"{table}: cần {expected}, nhận {row_counts.get(table)}"
                    for table, expected in expected_rows.items()
                    if row_counts.get(table) != expected
                ]
                if mismatches:
                    raise BuildError(f"Số dòng không khớp: {'; '.join(mismatches)}")
            con.execute("CHECKPOINT")
        finally:
            con.close()
        os.replace(temporary_path, out_path)
    except Exception as exc:
        if temporary_path.exists():
            temporary_path.unlink()
        if isinstance(exc, BuildError):
            raise
        raise BuildError(f"Không thể tạo CSDL Olist: {exc}") from exc

    report = {
        "dataset": "olist",
        "source": "kaggle:olistbr/brazilian-ecommerce@2",
        "license": "CC BY-NC-SA 4.0",
        "built_at": datetime.now(UTC).isoformat(),
        "duckdb_version": duckdb.__version__,
        "source_sha256": source_hashes,
        "row_counts": row_counts,
        "data_fixes": DATA_FIXES,
        "excluded_files": ["olist_geolocation_dataset.csv"],
    }
    Path(f"{out_path}.build.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def _build_command(args: argparse.Namespace) -> int:
    report = build_database(args.src, args.out, force=args.force)
    print(f"Đã tạo CSDL Olist: {args.out}")
    for table, count in report["row_counts"].items():
        print(f"- {table}: {count} dòng")
    print(f"Báo cáo build: {args.out}.build.json")
    return 0


def _check_command(args: argparse.Namespace) -> int:
    manifest = load_manifest(args.manifest)
    catalog = Catalog(args.db, manifest=manifest)
    try:
        problems = check_manifest(manifest, catalog.cursor())
        for problem in problems:
            print(f"- {problem}")
        schema = catalog.schema_context()
        print(f"Số bảng: {len(schema.tables)}")
        print(f"Tổng số dòng: {sum(table.row_count for table in schema.tables)}")
        print(f"Số ký tự prompt lược đồ: {len(schema.to_prompt())}")
        print(f"Số vấn đề: {len(problems)}")
        return 1 if problems else 0
    finally:
        catalog.close()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Xây dựng và kiểm tra dữ liệu Olist")
    subparsers = parser.add_subparsers(dest="command", required=True)
    build = subparsers.add_parser("build", help="Tạo CSDL DuckDB")
    build.add_argument("--src", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--force", action="store_true")
    build.set_defaults(handler=_build_command)
    check = subparsers.add_parser("check", help="Kiểm manifest với CSDL")
    check.add_argument("--db", type=Path, required=True)
    check.add_argument("--manifest", type=Path, required=True)
    check.set_defaults(handler=_check_command)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the Olist CLI without exposing tracebacks for expected failures."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        args = _parser().parse_args(argv)
        return args.handler(args)
    except (BuildError, OSError, ValueError, duckdb.Error) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
