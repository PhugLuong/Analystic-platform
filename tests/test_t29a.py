from __future__ import annotations

import json
from pathlib import Path

import duckdb
import yaml

from viqa.catalog import Catalog
from viqa.contracts import ForeignKey, SchemaContext, TableInfo
from viqa.manifest import load_manifest
from viqa.workspaces import SourceFile, import_workspace
from viqa.workspaces.__main__ import main as workspace_main
from viqa.workspaces.importer import refresh_keys

PRODUCT = "product_id,region,name\nP1,East,Pen\nP1,West,Pen\nP2,East,Ink\nP2,West,Ink\n"
PEOPLE = "customer_id,region,name\nC1,East,An\nC1,West,An\nC2,East,Binh\n"
CENTRAL = (
    "row_id,order_id,product_id,customer_id,region,sales\n"
    "1,O1,P1,C1,East,5\n2,O1,P2,C1,East,6\n3,O2,P1,C1,West,7\n4,O3,P2,C2,East,8\n"
)


def _import(tmp_path: Path, files: dict[str, str]) -> tuple[Path, dict]:
    sources = []
    for name, content in files.items():
        path = tmp_path / f"src_{name}"
        path.write_bytes(content.encode("utf-8"))
        sources.append(SourceFile(path, name))
    root = tmp_path / "root"
    workspace = import_workspace(sources, root, "Superstore")
    directory = root / workspace["id"]
    return directory, load_manifest(directory / "manifest.yaml")


def _superstore(tmp_path: Path) -> tuple[Path, dict]:
    return _import(tmp_path, {"product.csv": PRODUCT, "people.csv": PEOPLE, "central_superstore.csv": CENTRAL})


def test_composite_primary_keys_and_single_key_unchanged(tmp_path):
    _, manifest = _superstore(tmp_path)
    assert manifest["tables"]["product"]["primary_key"] == ["product_id", "region"]
    assert manifest["tables"]["people"]["primary_key"] == ["customer_id", "region"]
    assert manifest["tables"]["central_superstore"]["primary_key"] == ["row_id"]


def test_composite_foreign_keys_and_prompt(tmp_path):
    directory, manifest = _superstore(tmp_path)
    composite = [fk for fk in manifest["foreign_keys"] if fk.get("columns")]
    assert [(fk["table"], fk["ref_table"], fk["columns"], fk["ref_columns"]) for fk in composite] == [
        ("central_superstore", "people", ["customer_id", "region"], ["customer_id", "region"]),
        ("central_superstore", "product", ["product_id", "region"], ["product_id", "region"]),
    ]
    assert len(manifest["foreign_keys"]) == 2
    assert composite[1]["column"] == "product_id" and composite[1]["ref_column"] == "product_id"
    catalog = Catalog(directory / "data.duckdb", manifest=manifest)
    try:
        prompt = catalog.schema_context().to_prompt()
    finally:
        catalog.close()
    assert (
        "  - central_superstore.(product_id, region) -> product.(product_id, region); nối phải đủ: "
        "central_superstore.product_id = product.product_id AND central_superstore.region = product.region"
    ) in prompt
    assert "khóa chính: product_id, region" in prompt


def test_child_pair_missing_from_parent_is_not_a_foreign_key(tmp_path):
    bad = CENTRAL + "5,O4,P9,C1,East,1\n"
    _, manifest = _import(tmp_path, {"product.csv": PRODUCT, "people.csv": PEOPLE, "central_superstore.csv": bad})
    targets = {fk["ref_table"] for fk in manifest["foreign_keys"] if fk["table"] == "central_superstore"}
    assert targets == {"people"}


def test_table_without_valid_pair_has_no_primary_key(tmp_path):
    _, manifest = _import(tmp_path, {"dup.csv": "item_id,region,qty\nA,East,1\nA,East,1\nB,West,3\n"})
    assert manifest["tables"]["dup"]["primary_key"] == []
    assert manifest["foreign_keys"] == []


def test_single_column_prompt_has_no_composite_text(catalog):
    context = catalog.schema_context()
    assert all(not fk.columns for fk in context.foreign_keys)
    prompt = context.to_prompt()
    assert "nối phải đủ" not in prompt
    expected = "\n".join(
        f"  - {fk.table}.{fk.column} -> {fk.ref_table}.{fk.ref_column}" for fk in context.foreign_keys
    )
    assert "Khóa ngoại:\n" + expected in prompt


def test_single_foreign_key_prompt_exact():
    context = SchemaContext(
        tables=[TableInfo(name="a", columns=[])],
        foreign_keys=[ForeignKey(table="a", column="x", ref_table="b", ref_column="y")],
    )
    assert context.to_prompt() == "Bảng a (0 dòng)\nKhóa ngoại:\n  - a.x -> b.y"


def test_refresh_keys_updates_manifest_and_keeps_descriptions(tmp_path):
    directory, manifest = _superstore(tmp_path)
    # Simulate an old workspace: no composite keys, plus user-edited text.
    raw = yaml.safe_load((directory / "manifest.yaml").read_text(encoding="utf-8"))
    raw["tables"]["product"]["primary_key"] = []
    raw["tables"]["people"]["primary_key"] = []
    raw["foreign_keys"] = []
    raw["tables"]["product"]["description_vi"] = "Mô tả do người dùng"
    raw["conventions_vi"] = ["Quy ước riêng"]
    (directory / "manifest.yaml").write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")

    result = refresh_keys(directory)

    assert result["written"] is True
    assert result["changed"]["primary_keys"]["product"] == {"before": [], "after": ["product_id", "region"]}
    assert len(result["changed"]["foreign_keys_added"]) == 2
    updated = load_manifest(directory / "manifest.yaml")
    assert updated["tables"]["product"]["primary_key"] == ["product_id", "region"]
    assert updated["tables"]["product"]["description_vi"] == "Mô tả do người dùng"
    assert updated["conventions_vi"] == ["Quy ước riêng"]
    assert len([fk for fk in updated["foreign_keys"] if fk.get("columns")]) == 2
    saved = json.loads((directory / "workspace.json").read_text(encoding="utf-8"))
    assert len(saved["foreign_keys"]) == 2


def test_refresh_keys_does_not_write_without_upload_metadata(tmp_path):
    directory, _ = _superstore(tmp_path)
    (directory / "workspace.json").unlink()
    before = (directory / "manifest.yaml").read_bytes()
    result = refresh_keys(directory)
    assert result["written"] is False
    assert (directory / "manifest.yaml").read_bytes() == before


def test_rekey_cli_prints_changes(tmp_path, capsys):
    directory, _ = _superstore(tmp_path)
    assert workspace_main(["rekey", str(directory)]) == 0
    assert json.loads(capsys.readouterr().out)["primary_keys"] == {}
    assert workspace_main(["rekey", str(tmp_path / "missing")]) == 2


def test_database_not_left_locked(tmp_path):
    directory, _ = _superstore(tmp_path)
    refresh_keys(directory)
    con = duckdb.connect(str(directory / "data.duckdb"))
    con.close()


def test_composite_key_prefers_pair_shared_with_another_table(tmp_path):
    people = "customer_id,state,region,name\nC1,NY,East,An\nC1,CA,West,An\nC2,TX,East,Binh\n"
    fact = "row_id,customer_id,region,sales\n1,C1,East,5\n2,C1,West,6\n3,C2,East,7\n"
    _, manifest = _import(tmp_path, {"people.csv": people, "central_superstore.csv": fact})
    assert manifest["tables"]["people"]["primary_key"] == ["customer_id", "region"]
    assert [(fk["table"], fk["ref_table"], fk["columns"]) for fk in manifest["foreign_keys"]] == [
        ("central_superstore", "people", ["customer_id", "region"])
    ]
