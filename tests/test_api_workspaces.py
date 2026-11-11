from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from viqa.api.app import create_app
from viqa.api.models import ModelRegistry
from viqa.api.store import SessionStore
from viqa.config import Settings
from viqa.contracts import SQLCandidate
from viqa.llm import FakeLLM
from viqa.workspaces import ImportLimits, WorkspaceRegistry


def model_registry(tmp_path: Path) -> ModelRegistry:
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump({
        "default": "fake",
        "models": [
            {"id": "fake", "label": "Fake", "model": "fake/model", "json_mode": "json_schema"},
            {
                "id": "local", "label": "Local", "model": "fake/local", "json_mode": "json_schema",
                "hosting": "self_hosted",
            },
        ],
    }), encoding="utf-8")
    return ModelRegistry.load(path)


@pytest.fixture()
def workspace_client(tmp_path, catalog):
    workspaces = WorkspaceRegistry(tmp_path / "workspaces", catalog, limits=ImportLimits())

    def factory(_):
        return FakeLLM([SQLCandidate(sql="SELECT COUNT(*) AS n FROM ban_hang")])

    app = create_app(
        Settings(planner=False, row_limit=100, workspace_root=str(tmp_path / "workspaces")),
        catalog=catalog,
        llm_factory=factory,
        registry=model_registry(tmp_path),
        workspaces=workspaces,
    )
    with TestClient(app) as client:
        yield client, workspaces
    workspaces.close()


def csv_upload(name: str, content: str) -> tuple[str, bytes, str]:
    return name, content.encode("utf-8"), "text/csv"


def test_create_from_files_and_paste_then_list(workspace_client):
    client, _ = workspace_client
    response = client.post("/api/workspaces", data={"name": "Shop"}, files=[
        ("files", csv_upload("customers.csv", "customer_id,name\n1,A\n2,B\n")),
        ("files", csv_upload("orders.csv", "order_id,customer_id\n10,1\n11,2\n")),
    ])
    assert response.status_code == 201
    assert len(response.json()["tables"]) == 2
    assert response.json()["foreign_keys"]

    pasted = client.post("/api/workspaces", data={
        "name": "Paste", "paste_text": "id\tname\n1\tA", "paste_table_name": "Dán",
    })
    assert pasted.status_code == 201
    assert pasted.json()["tables"][0]["name"] == "dan"
    listed = client.get("/api/workspaces").json()
    assert listed[0]["id"] == "olist"
    assert {item["id"] for item in listed} >= {response.json()["id"], pasted.json()["id"]}


def test_upload_errors_clean_incoming_directories(tmp_path, catalog):
    root = tmp_path / "workspaces"
    workspaces = WorkspaceRegistry(root, catalog, limits=ImportLimits(max_file_bytes=1))
    app = create_app(
        Settings(planner=False, upload_max_mb=0, workspace_root=str(root)),
        catalog=catalog,
        registry=model_registry(tmp_path),
        workspaces=workspaces,
    )
    try:
            with TestClient(app) as client:
                invalid = client.post(
                "/api/workspaces", data={"name": "Bad"}, files={"files": ("bad.txt", b"", "text/plain")}
            )
            assert invalid.status_code == 400
            assert "chỉ nhận" in invalid.json()["detail"]
            assert "**" not in invalid.json()["detail"]
            large = client.post(
                "/api/workspaces", data={"name": "Large"}, files={"files": csv_upload("x.csv", "id\n1\n")}
            )
            assert large.status_code == 413
            assert not list(root.glob(".incoming-*"))
    finally:
        workspaces.close()


def test_uploaded_original_name_never_becomes_server_path(workspace_client, tmp_path):
    client, workspaces = workspace_client
    response = client.post(
        "/api/workspaces",
        data={"name": "Safe"},
        files={"files": ("../../evil.csv", b"id\n1\n", "text/csv")},
    )
    assert response.status_code == 201
    assert response.json()["tables"][0]["name"] == "evil"
    assert not (tmp_path / "evil.csv").exists()
    assert not (workspaces.root.parent / "evil.csv").exists()


def test_question_uses_catalog_attached_to_session(workspace_client):
    client, _ = workspace_client
    workspace = client.post(
        "/api/workspaces", data={"name": "Sales"},
        files={"files": csv_upload("ban_hang.csv", "id,amount\n1,10\n2,20\n3,30\n")},
    ).json()
    session = client.post("/api/sessions", json={"workspace_id": workspace["id"]})
    assert session.status_code == 200
    assert session.json()["workspace_id"] == workspace["id"]
    sid = session.json()["session_id"]
    response = client.post(f"/api/sessions/{sid}/ask", json={"question": "Bao nhiêu dòng?"})
    answer = [block for block in response.text.split("\n\n") if block.startswith("event: answer")][0]
    payload = json.loads(answer.splitlines()[1].removeprefix("data: "))
    assert payload["status"] == "ok"
    assert payload["rows"] == [[3]]
    assert payload["workspace_id"] == workspace["id"]


def test_workspace_mutations_schema_and_sample_permissions(workspace_client):
    client, _ = workspace_client
    workspace = client.post(
        "/api/workspaces", data={"name": "One"},
        files={"files": csv_upload("first.csv", "id,name\n1,A\n")},
    ).json()
    wid = workspace["id"]
    assert client.patch(f"/api/workspaces/{wid}", json={"name": "Renamed"}).json()["name"] == "Renamed"
    added = client.post(
        f"/api/workspaces/{wid}/tables", files={"files": csv_upload("second.csv", "id,value\n2,B\n")}
    )
    assert added.status_code == 201
    notes = client.put(f"/api/workspaces/{wid}/notes", json={
        "tables": {"first": {"description_vi": "Bảng đầu", "columns": {"name": "Tên"}}},
        "conventions_vi": ["Quy tắc"],
    })
    assert notes.status_code == 200
    schema = client.get(f"/api/workspaces/{wid}/schema").json()
    assert schema["workspace_id"] == wid and schema["readonly"] is False
    assert schema["edited"] == {"tables": ["first"], "columns": ["first.name"]}
    assert schema["conventions_vi"] == ["Quy tắc"]
    assert client.delete(f"/api/workspaces/{wid}/tables/second").status_code == 200

    for method, url, kwargs in [
        (client.patch, "/api/workspaces/olist", {"json": {"name": "No"}}),
        (client.post, "/api/workspaces/olist/tables", {"files": {"files": csv_upload("x.csv", "id\n1\n")}}),
        (client.delete, "/api/workspaces/olist/tables/orders", {}),
        (client.put, "/api/workspaces/olist/notes", {"json": {"conventions_vi": []}}),
    ]:
        assert method(url, **kwargs).status_code == 403


def test_delete_workspace_drops_sessions(workspace_client):
    client, _ = workspace_client
    workspace = client.post(
        "/api/workspaces", data={"name": "Delete"}, files={"files": csv_upload("x.csv", "id\n1\n")}
    ).json()
    sid = client.post("/api/sessions", json={"workspace_id": workspace["id"]}).json()["session_id"]
    assert client.delete(f"/api/workspaces/{workspace['id']}").status_code == 204
    assert client.post(f"/api/sessions/{sid}/ask", json={"question": "x"}).status_code == 404


def test_workspace_preview_paginates_sorts_and_legacy_schema_remains(workspace_client):
    client, _ = workspace_client
    workspace = client.post(
        "/api/workspaces", data={"name": "Preview"},
        files={"files": csv_upload("items.csv", "id,name\n1,A\n2,B\n3,C\n4,D\n")},
    ).json()
    wid = workspace["id"]
    preview = client.get(f"/api/workspaces/{wid}/tables/items/preview?limit=2&offset=2&order_by=id&desc=true")
    assert preview.status_code == 200
    assert preview.json()["rows"] == [[2, "B"], [1, "A"]]
    assert client.get(f"/api/workspaces/{wid}/tables/items/preview?order_by=missing").status_code == 400
    assert "workspace_id" not in client.get("/api/schema").json()


def test_models_include_hosting_default_and_self_hosted(workspace_client):
    client, _ = workspace_client
    models = {item["id"]: item for item in client.get("/api/models").json()}
    assert models["fake"]["hosting"] == "cloud"
    assert models["local"]["hosting"] == "self_hosted"


def test_session_store_tracks_and_drops_workspace_sessions():
    store = SessionStore(":memory:")
    first = store.create_session("ws_111111111111")
    second = store.create_session("olist")
    assert store.workspace_of(first) == "ws_111111111111"
    assert store.drop_workspace("ws_111111111111") == 1
    assert not store.has_session(first) and store.has_session(second)
    with pytest.raises(KeyError):
        store.workspace_of(first)
    store.close()
