from pathlib import Path

import duckdb
import pytest
import yaml
from test_olist_build import build_tiny_database

from viqa.catalog import Catalog

MANIFEST_PATH = Path(__file__).parents[1] / "bench" / "retail" / "manifest.yaml"


def test_08_real_manifest_has_required_counts():
    from viqa.manifest import load_manifest

    manifest = load_manifest(MANIFEST_PATH)
    assert set(manifest) == {"dataset", "conventions_vi", "tables", "foreign_keys"}
    assert len(manifest["tables"]) == 8
    assert len(manifest["foreign_keys"]) == 7
    # T03 (06/11/2026): 12 quy ước nghiệp vụ + 4 quy ước biểu diễn (tháng, tỷ lệ %, top N, bang/thành phố).
    assert len(manifest["conventions_vi"]) == 16


def test_09_real_manifest_matches_tiny_database(tmp_path):
    from viqa.manifest import check_manifest, load_manifest

    manifest = load_manifest(MANIFEST_PATH)
    db_path = build_tiny_database(tmp_path)

    with duckdb.connect(str(db_path), read_only=True) as con:
        assert check_manifest(manifest, con) == []


def _valid_manifest() -> dict:
    return {
        "dataset": {
            "name": "tiny",
            "source": "test",
            "license": "test",
            "period_vi": "Một ngày",
            "description_vi": "Dữ liệu thử nghiệm.",
        },
        "conventions_vi": ["Quy ước thử nghiệm."],
        "tables": {
            "parent": {
                "description_vi": "Bảng cha",
                "primary_key": ["id"],
                "columns": {"id": "Mã cha"},
            },
            "child": {
                "description_vi": "Bảng con",
                "primary_key": ["id"],
                "columns": {"id": "Mã con", "parent_id": "Mã cha"},
            },
        },
        "foreign_keys": [{"table": "child", "column": "parent_id", "ref_table": "parent", "ref_column": "id"}],
    }


@pytest.mark.parametrize("mutation", ["extra", "empty", "bad_pk", "bad_fk"])
def test_10_load_manifest_rejects_invalid_contract(tmp_path, mutation):
    from viqa.manifest import ManifestError, load_manifest

    manifest = _valid_manifest()
    if mutation == "extra":
        manifest["tables"]["parent"]["primary_keys"] = ["id"]
    elif mutation == "empty":
        manifest["tables"]["parent"]["description_vi"] = "   "
    elif mutation == "bad_pk":
        manifest["tables"]["parent"]["primary_key"] = ["missing"]
    else:
        manifest["foreign_keys"][0]["ref_table"] = "missing"
    path = tmp_path / f"{mutation}.yaml"
    path.write_text(yaml.safe_dump(manifest, allow_unicode=True), encoding="utf-8")

    with pytest.raises(ManifestError):
        load_manifest(path)


def test_11_check_manifest_reports_all_schema_and_integrity_problems():
    from viqa.manifest import check_manifest

    manifest = _valid_manifest()
    con = duckdb.connect(":memory:")
    try:
        con.execute("CREATE TABLE parent (id INTEGER)")
        con.execute("CREATE TABLE child (id INTEGER, parent_id INTEGER, extra INTEGER)")
        con.execute("CREATE TABLE database_only (id INTEGER)")
        con.execute("INSERT INTO parent VALUES (1), (1), (NULL)")
        con.execute("INSERT INTO child VALUES (1, 999, 0)")
        problems = check_manifest(manifest, con)
    finally:
        con.close()

    combined = "\n".join(problems)
    assert "database_only" in combined and "manifest" in combined
    assert "extra" in combined and "mô tả" in combined
    assert "trùng" in combined
    assert "NULL" in combined
    assert "mồ côi" in combined and "1" in combined

    manifest_only = _valid_manifest()
    manifest_only["tables"]["manifest_only"] = {
        "description_vi": "Chỉ có trong manifest",
        "primary_key": [],
        "columns": {"id": "Mã"},
    }
    manifest_only["tables"]["child"]["columns"]["ghost"] = "Cột không có trong CSDL"
    con = duckdb.connect(":memory:")
    try:
        con.execute("CREATE TABLE parent (id INTEGER)")
        con.execute("CREATE TABLE child (id INTEGER, parent_id INTEGER)")
        combined = "\n".join(check_manifest(manifest_only, con))
    finally:
        con.close()
    assert "manifest_only" in combined and "CSDL" in combined
    assert "ghost" in combined and "CSDL" in combined


def test_12_catalog_prompt_contains_descriptions_and_foreign_keys(tmp_path):
    from viqa.manifest import load_manifest

    db_path = build_tiny_database(tmp_path)
    catalog = Catalog(db_path, manifest=load_manifest(MANIFEST_PATH))
    try:
        prompt = catalog.schema_context().to_prompt()
    finally:
        catalog.close()
    assert "Giá một đơn vị sản phẩm" in prompt
    assert "order_items.order_id -> orders.order_id" in prompt
