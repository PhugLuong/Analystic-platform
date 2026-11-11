"""T15c: friendly display name for samples and quoted file names in server messages."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.test_api_workspaces import model_registry
from tests.test_workspace_registry import make_sample, write_source
from viqa.api.app import create_app
from viqa.config import Settings
from viqa.contracts import SQLCandidate
from viqa.llm import FakeLLM
from viqa.workspaces import ImportLimits, SampleSpec, WorkspaceImportError, WorkspaceRegistry
from viqa.workspaces.importer import import_workspace


def test_display_name_for_builtin_samples_and_uploads(tmp_path, catalog):
    plain = make_sample(tmp_path, "Plain")
    named = make_sample(tmp_path, "Named")
    named = SampleSpec("named", named.db_path, named.manifest_path, "Mẫu có tên đẹp")
    registry = WorkspaceRegistry(tmp_path / "root", catalog, samples=[SampleSpec("plain", plain.db_path,
                                 plain.manifest_path), named], limits=ImportLimits())
    try:
        created = registry.create([write_source(tmp_path, "x.csv", "id\n1\n")], "Cửa hàng")
        listed = {item["id"]: item for item in registry.list()}
        assert listed["olist"]["display_name"] == WorkspaceRegistry.BUILTIN_DISPLAY_NAME
        assert listed["olist"]["name"] != WorkspaceRegistry.BUILTIN_DISPLAY_NAME  # manifest name untouched
        assert listed["plain"]["display_name"] == "Plain"
        assert listed["named"]["display_name"] == "Mẫu có tên đẹp"
        assert listed[created["id"]]["display_name"] == "Cửa hàng"
        assert registry.get("olist")["display_name"] == WorkspaceRegistry.BUILTIN_DISPLAY_NAME
        assert registry.get("named")["display_name"] == "Mẫu có tên đẹp"
        assert registry.get(created["id"])["display_name"] == "Cửa hàng"
    finally:
        registry.close()


def test_schema_endpoint_returns_display_name(tmp_path, catalog):
    workspaces = WorkspaceRegistry(tmp_path / "workspaces", catalog, limits=ImportLimits())
    app = create_app(
        Settings(planner=False, knowledge=False, workspace_root=str(tmp_path / "workspaces")),
        catalog=catalog, llm_factory=lambda _: FakeLLM([SQLCandidate(sql="SELECT 1")]),
        registry=model_registry(tmp_path), workspaces=workspaces,
    )
    try:
        with TestClient(app) as client:
            body = client.get("/api/workspaces/olist/schema").json()
            assert body["display_name"] == WorkspaceRegistry.BUILTIN_DISPLAY_NAME
            bad = client.post("/api/workspaces", data={"name": "Bad"},
                              files={"files": ("ghi_chu.txt", b"x", "text/plain")})
            assert bad.status_code == 400
            assert '"ghi_chu.txt"' in bad.json()["detail"] and "`" not in bad.json()["detail"]
    finally:
        workspaces.close()


@pytest.mark.parametrize(("name", "content"), [("bad.txt", "x"), ("empty.csv", "id\n"), ("bad.json", '{"a": 1}')])
def test_import_messages_quote_file_names_without_backticks(tmp_path: Path, name: str, content: str):
    with pytest.raises(WorkspaceImportError) as error:
        import_workspace([write_source(tmp_path, name, content)], tmp_path / "out", "x")
    assert f'"{name}"' in str(error.value)
    assert "`" not in str(error.value)
