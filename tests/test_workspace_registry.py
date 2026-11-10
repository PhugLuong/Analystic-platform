from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest
import yaml

import viqa.workspaces.registry as registry_module
from viqa.workspaces import ImportLimits, SampleSpec, SourceFile, WorkspaceImportError, WorkspaceRegistry


def write_source(tmp_path: Path, name: str, content: str) -> SourceFile:
    path = tmp_path / f"src_{len(list(tmp_path.glob('src_*')))}{Path(name).suffix}"
    path.write_text(content, encoding="utf-8")
    return SourceFile(path, name)


def make_sample(tmp_path: Path, name: str = "Sample") -> SampleSpec:
    db = tmp_path / f"{name}.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE sample_table(id INTEGER); INSERT INTO sample_table VALUES (1)")
    con.close()
    manifest = tmp_path / f"{name}.yaml"
    manifest.write_text(yaml.safe_dump({
        "dataset": {"name": name, "source": "test", "license": "test", "period_vi": "test", "description_vi": name},
        "conventions_vi": [],
        "tables": {"sample_table": {"description_vi": "sample", "primary_key": ["id"], "columns": {"id": "id"}}},
        "foreign_keys": [],
    }, allow_unicode=True), encoding="utf-8")
    return SampleSpec("sample", db, manifest)


@pytest.fixture()
def registry(tmp_path, catalog):
    value = WorkspaceRegistry(tmp_path / "root", catalog, limits=ImportLimits())
    yield value
    value.close()


def test_list_orders_samples_then_uploads_and_rejects_sample_changes(tmp_path, catalog):
    sample = make_sample(tmp_path)
    registry = WorkspaceRegistry(tmp_path / "root", catalog, samples=[sample], limits=ImportLimits())
    try:
        created = registry.create([write_source(tmp_path, "x.csv", "id\n1\n")], "Upload")
        assert [item["id"] for item in registry.list()] == ["olist", "sample", created["id"]]
        assert registry.list()[1]["name"] == "Sample"
        for operation in (
            lambda: registry.rename("sample", "x"),
            lambda: registry.add_tables("sample", [write_source(tmp_path, "y.csv", "id\n1\n")]),
            lambda: registry.drop_table("sample", "sample_table"),
            lambda: registry.update_notes("sample", {"conventions_vi": ["x"]}),
            lambda: registry.delete("sample"),
        ):
            with pytest.raises(PermissionError):
                operation()
        with pytest.raises(KeyError):
            registry.get("../x")
    finally:
        registry.close()


def test_delete_closes_cached_catalog(registry, tmp_path):
    workspace = registry.create([write_source(tmp_path, "x.csv", "id\n1\n")], "Upload")
    cached = registry.catalog(workspace["id"])
    registry.delete(workspace["id"])
    assert not (registry.root / workspace["id"]).exists()
    with pytest.raises(duckdb.Error):
        cached.table_names()


def test_add_tables_deduplicates_infers_new_fk_and_preserves_edited_notes(registry, tmp_path):
    first = registry.create([write_source(tmp_path, "ban_hang.csv", "id,name\n1,A\n2,B\n")], "Upload")
    wid = first["id"]
    registry.update_notes(wid, {"tables": {"ban_hang": {"description_vi": "Mô tả của người dùng"}}})
    updated = registry.add_tables(wid, [
        write_source(tmp_path, "ban_hang.csv", "row_id,ban_hang_id\n10,1\n11,2\n"),
    ])
    assert [table["name"] for table in updated["tables"]] == ["ban_hang", "ban_hang_2"]
    assert updated["foreign_keys"] == [
        {"table": "ban_hang_2", "column": "ban_hang_id", "ref_table": "ban_hang", "ref_column": "id"}
    ]
    manifest = yaml.safe_load((registry.root / wid / "manifest.yaml").read_text(encoding="utf-8"))
    assert manifest["tables"]["ban_hang"]["description_vi"] == "Mô tả của người dùng"


def test_drop_table_removes_foreign_keys_and_refuses_last_table(registry, tmp_path):
    workspace = registry.create([
        write_source(tmp_path, "parents.csv", "id,name\n1,A\n"),
        write_source(tmp_path, "children.csv", "id,parent_id\n10,1\n"),
    ], "Upload")
    wid = workspace["id"]
    updated = registry.drop_table(wid, "parents")
    assert [table["name"] for table in updated["tables"]] == ["children"]
    assert updated["foreign_keys"] == []
    with pytest.raises(WorkspaceImportError, match="còn ít nhất 1 bảng"):
        registry.drop_table(wid, "children")


def test_update_notes_refreshes_catalog_and_validates(registry, tmp_path):
    workspace = registry.create([write_source(tmp_path, "x.csv", "id,name\n1,A\n")], "Upload")
    wid = workspace["id"]
    before = registry.catalog(wid)
    updated = registry.update_notes(wid, {
        "tables": {"x": {"description_vi": "Bảng đã sửa", "columns": {"name": "Tên đã sửa"}}},
        "conventions_vi": ["Một quy tắc"],
    })
    after = registry.catalog(wid)
    table = after.schema_context().tables[0]
    assert before is not after
    assert table.description_vi == "Bảng đã sửa"
    assert next(column for column in table.columns if column.name == "name").description_vi == "Tên đã sửa"
    assert after.schema_context().conventions == ["Một quy tắc"]
    assert updated["edited"] == {"tables": ["x"], "columns": ["x.name"]}
    with pytest.raises(KeyError):
        registry.update_notes(wid, {"tables": {"x": {"columns": {"missing": "x"}}}})
    with pytest.raises(WorkspaceImportError):
        registry.update_notes(wid, {"tables": {"x": {"description_vi": " "}}})
    with pytest.raises(WorkspaceImportError):
        registry.update_notes(wid, {"conventions_vi": [str(i) for i in range(31)]})


def test_failed_atomic_edit_keeps_original_and_cleans_temporary_dirs(registry, tmp_path, monkeypatch):
    workspace = registry.create([write_source(tmp_path, "x.csv", "id\n1\n")], "Original")
    wid = workspace["id"]
    original = (registry.root / wid / "workspace.json").read_bytes()

    def fail_validation(*args, **kwargs):
        raise WorkspaceImportError("fail")

    monkeypatch.setattr(registry_module, "validate_workspace", fail_validation)
    with pytest.raises(WorkspaceImportError, match="fail"):
        registry.rename(wid, "Changed")
    assert (registry.root / wid / "workspace.json").read_bytes() == original
    assert not list(registry.root.glob(".tmp-*"))
    assert not list(registry.root.glob(".old-*"))


def test_startup_recovers_old_and_cleans_incomplete_directories(tmp_path, catalog):
    root = tmp_path / "root"
    first = WorkspaceRegistry(root, catalog, limits=ImportLimits())
    workspace = first.create([write_source(tmp_path, "x.csv", "id\n1\n")], "Upload")
    first.close()
    wid = workspace["id"]
    (root / wid).rename(root / f".old-{wid}-new")
    (root / ".tmp-x").mkdir()
    incomplete = root / "ws_111111111111"
    incomplete.mkdir()
    (incomplete / "workspace.json").write_text(json.dumps({"id": incomplete.name}), encoding="utf-8")
    recovered = WorkspaceRegistry(root, catalog, limits=ImportLimits())
    try:
        assert recovered.get(wid)["name"] == "Upload"
        assert not (root / ".tmp-x").exists()
        assert incomplete.name not in [item["id"] for item in recovered.list()]
    finally:
        recovered.close()


def test_max_workspaces_and_rename_validation(tmp_path, catalog):
    registry = WorkspaceRegistry(tmp_path / "root", catalog, limits=ImportLimits(), max_workspaces=1)
    try:
        workspace = registry.create([write_source(tmp_path, "x.csv", "id\n1\n")], "One")
        with pytest.raises(WorkspaceImportError, match="tối đa 1 không gian"):
            registry.create([write_source(tmp_path, "y.csv", "id\n1\n")], "Two")
        renamed = registry.rename(workspace["id"], " Renamed ")
        assert renamed["name"] == "Renamed"
    finally:
        registry.close()
