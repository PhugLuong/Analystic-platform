"""T45a: relations API, Model View table positions, Page View card layout."""

from __future__ import annotations

import json

import duckdb
import pytest
import yaml
from fastapi.testclient import TestClient

from tests.test_api_workspaces import csv_upload, model_registry
from viqa.api.app import create_app
from viqa.config import Settings
from viqa.contracts import SQLCandidate
from viqa.llm import FakeLLM
from viqa.manifest import load_manifest
from viqa.workspaces import ImportLimits, WorkspaceRegistry
from viqa.workspaces.relations import cardinality

CUSTOMERS = "customer_id,name\nC1,An\nC2,Binh\nC3,Chi\n"
ORDERS = "order_id,customer_id,total\nO1,C1,10\nO2,C1,20\nO3,C2,30\nO4,C3,40\n"


@pytest.fixture()
def api(tmp_path, catalog):
    workspaces = WorkspaceRegistry(tmp_path / "workspaces", catalog, limits=ImportLimits())

    def factory(_):
        return FakeLLM([SQLCandidate(sql="SELECT COUNT(*) AS n FROM orders")])

    app = create_app(
        Settings(planner=False, row_limit=100, workspace_root=str(tmp_path / "workspaces")),
        catalog=catalog, llm_factory=factory, registry=model_registry(tmp_path), workspaces=workspaces,
    )
    with TestClient(app) as client:
        yield client, workspaces, tmp_path / "workspaces"
    workspaces.close()


def make_workspace(client) -> str:
    response = client.post("/api/workspaces", data={"name": "Shop"}, files=[
        ("files", csv_upload("customers.csv", CUSTOMERS)),
        ("files", csv_upload("orders.csv", ORDERS)),
    ])
    assert response.status_code == 201, response.text
    return response.json()["id"]


USER_REL = {"table": "orders", "column": "customer_id", "ref_table": "customers", "ref_column": "customer_id",
            "origin": "user"}


# 1. cardinality ---------------------------------------------------------------------------------
def test_cardinality_four_kinds():
    con = duckdb.connect(":memory:")
    con.execute("CREATE TABLE a1(k INT); INSERT INTO a1 VALUES (1),(2),(3)")
    con.execute("CREATE TABLE b1(k INT); INSERT INTO b1 VALUES (1),(2),(NULL),(NULL)")  # unique apart from NULLs
    con.execute("CREATE TABLE r(k INT); INSERT INTO r VALUES (1),(1),(2)")  # repeated
    con.execute("CREATE TABLE r2(k INT); INSERT INTO r2 VALUES (1),(2),(2)")  # repeated
    rel = {"column": "k", "ref_column": "k"}
    assert cardinality(con, {**rel, "table": "a1", "ref_table": "b1"}) == "one_to_one"
    assert cardinality(con, {**rel, "table": "r", "ref_table": "a1"}) == "many_to_one"
    assert cardinality(con, {**rel, "table": "a1", "ref_table": "r"}) == "one_to_many"
    assert cardinality(con, {**rel, "table": "r", "ref_table": "r2"}) == "many_to_many"
    con.close()


# 2. GET relations -------------------------------------------------------------------------------
def test_get_relations_auto_many_to_one(api):
    client, _, _ = api
    wid = make_workspace(client)
    relations = client.get(f"/api/workspaces/{wid}/relations").json()["relations"]
    assert relations == [{
        "table": "orders", "column": "customer_id", "ref_table": "customers", "ref_column": "customer_id",
        "origin": "auto", "cardinality": "many_to_one",
    }]


def test_builtin_workspace_relations_readable(api):
    client, _, _ = api
    response = client.get("/api/workspaces/olist/relations")
    assert response.status_code == 200
    assert all(rel["origin"] == "auto" and rel["cardinality"] in
               ("one_to_one", "many_to_one", "one_to_many", "many_to_many") for rel in response.json()["relations"])


# 3. detect --------------------------------------------------------------------------------------
def test_detect_proposes_and_never_writes(api):
    client, _, root = api
    wid = make_workspace(client)
    assert client.put(f"/api/workspaces/{wid}/relations", json={"relations": []}).json() == {"relations": []}
    manifest = root / wid / "manifest.yaml"
    before = manifest.read_bytes()
    workspace_json = (root / wid / "workspace.json").read_bytes()
    proposals = client.post(f"/api/workspaces/{wid}/relations/detect").json()["proposals"]
    assert [(p["table"], p["column"], p["ref_table"], p["ref_column"], p["origin"], p["cardinality"])
            for p in proposals] == [("orders", "customer_id", "customers", "customer_id", "auto", "many_to_one")]
    assert manifest.read_bytes() == before
    assert (root / wid / "workspace.json").read_bytes() == workspace_json
    assert client.get(f"/api/workspaces/{wid}/relations").json() == {"relations": []}


def test_detect_skips_relations_already_present(api):
    client, _, _ = api
    wid = make_workspace(client)
    assert client.post(f"/api/workspaces/{wid}/relations/detect").json() == {"proposals": []}


# 4. PUT relations -------------------------------------------------------------------------------
def test_put_user_relation_reaches_schema_and_manifest(api):
    client, _, root = api
    wid = make_workspace(client)
    client.put(f"/api/workspaces/{wid}/relations", json={"relations": []})
    response = client.put(f"/api/workspaces/{wid}/relations", json={"relations": [USER_REL]})
    assert response.status_code == 200, response.text
    assert response.json()["relations"] == [{**USER_REL, "cardinality": "many_to_one"}]
    assert client.get(f"/api/workspaces/{wid}/relations").json() == response.json()
    keys = client.get(f"/api/workspaces/{wid}/schema").json()["foreign_keys"]
    assert [(k["table"], k["column"], k["ref_table"], k["ref_column"], k["origin"]) for k in keys] == [
        ("orders", "customer_id", "customers", "customer_id", "user")]
    manifest = yaml.safe_load((root / wid / "manifest.yaml").read_text(encoding="utf-8"))
    assert manifest["foreign_keys"][0]["origin"] == "user"
    saved = json.loads((root / wid / "workspace.json").read_text(encoding="utf-8"))
    assert saved["foreign_keys"][0]["origin"] == "user"


@pytest.mark.parametrize("change,fragment", [
    ({"column": "khong_co"}, "không tồn tại"),
    ({"ref_table": "khong_co"}, "không tồn tại"),
    ({"column": "total", "ref_column": "name"}, "khác kiểu"),
    ({"table": "customers", "column": "customer_id", "ref_table": "customers"}, "chính nó"),
    ({"origin": "robot"}, "origin"),
])
def test_put_relations_rejects_bad_relation(api, change, fragment):
    client, _, root = api
    wid = make_workspace(client)
    before = (root / wid / "manifest.yaml").read_bytes()
    response = client.put(f"/api/workspaces/{wid}/relations", json={"relations": [{**USER_REL, **change}]})
    assert response.status_code == 422
    assert fragment in response.json()["detail"]
    assert (root / wid / "manifest.yaml").read_bytes() == before


def test_put_relations_rejects_duplicates_and_too_many(api):
    client, _, _ = api
    wid = make_workspace(client)
    response = client.put(f"/api/workspaces/{wid}/relations", json={"relations": [USER_REL, USER_REL]})
    assert response.status_code == 422 and "trùng" in response.json()["detail"]
    response = client.put(f"/api/workspaces/{wid}/relations", json={"relations": [USER_REL] * 201})
    assert response.status_code == 422 and "200" in response.json()["detail"]


def test_sample_workspace_relations_are_readonly(api):
    client, _, _ = api
    assert client.put("/api/workspaces/olist/relations", json={"relations": []}).status_code == 403


def test_unknown_workspace_is_404(api):
    client, _, _ = api
    assert client.get("/api/workspaces/ws_000000000000/relations").status_code == 404
    assert client.put("/api/workspaces/ws_000000000000/relations", json={"relations": []}).status_code == 404


# 5. model layout --------------------------------------------------------------------------------
def test_model_layout_roundtrip_drops_unknown_tables(api):
    client, _, root = api
    wid = make_workspace(client)
    url = f"/api/workspaces/{wid}/model-layout"
    assert client.get(url).json() == {"positions": {}}
    body = {"positions": {"orders": {"x": 10.5, "y": 20}, "customers": {"x": 0, "y": 20000}, "ghost": {"x": 1, "y": 1}}}
    saved = client.put(url, json=body)
    assert saved.status_code == 200
    expected = {"orders": {"x": 10.5, "y": 20.0}, "customers": {"x": 0.0, "y": 20000.0}}
    assert saved.json() == {"positions": expected}
    assert client.get(url).json() == {"positions": expected}
    assert (root / wid / "model_layout.json").is_file()
    assert "model_layout" not in (root / wid / "manifest.yaml").read_text(encoding="utf-8")


@pytest.mark.parametrize("point", [
    {"x": -1, "y": 0}, {"x": 0, "y": 20001}, {"x": "1", "y": 0}, {"x": 0}, {"x": True, "y": 0}, "abc",
])
def test_model_layout_rejects_bad_coordinates(api, point):
    client, _, _ = api
    wid = make_workspace(client)
    response = client.put(f"/api/workspaces/{wid}/model-layout", json={"positions": {"orders": point}})
    assert response.status_code == 422
    assert client.get(f"/api/workspaces/{wid}/model-layout").json() == {"positions": {}}


def test_model_layout_limit_500(api):
    client, _, _ = api
    wid = make_workspace(client)
    body = {"positions": {f"t{i}": {"x": 0, "y": 0} for i in range(501)}}
    assert client.put(f"/api/workspaces/{wid}/model-layout", json=body).status_code == 422


def test_sample_workspace_may_save_layout(api):
    client, _, _ = api
    names = [t["name"] for t in client.get("/api/workspaces/olist/schema").json()["tables"]]
    body = {"positions": {names[0]: {"x": 5, "y": 6}}}
    assert client.put("/api/workspaces/olist/model-layout", json=body).status_code == 200
    assert client.get("/api/workspaces/olist/model-layout").json()["positions"] == {names[0]: {"x": 5.0, "y": 6.0}}


def test_layout_survives_workspace_edit(api):
    client, _, _ = api
    wid = make_workspace(client)
    url = f"/api/workspaces/{wid}/model-layout"
    client.put(url, json={"positions": {"orders": {"x": 1, "y": 2}}})
    client.put(f"/api/workspaces/{wid}/relations", json={"relations": [USER_REL]})
    assert client.get(url).json()["positions"] == {"orders": {"x": 1.0, "y": 2.0}}


# 6. page card layout ----------------------------------------------------------------------------
def note(card_id: str, **extra):
    return {"id": card_id, "kind": "note", "width": 3, "text": "ghi chú", **extra}


def test_page_card_layout_roundtrip_and_legacy_card(api):
    client, _, _ = api
    url = "/api/workspaces/olist/page"
    layout = {"x": 3, "y": 4, "w": 9, "h": 7}
    body = {"title": "T", "items": [note("a", layout=layout), note("b")]}
    response = client.put(url, json=body)
    assert response.status_code == 200, response.text
    items = client.get(url).json()["items"]
    assert items[0]["layout"] == layout and items[0]["width"] == 3
    assert items[1]["layout"] is None
    # writing the page back (as the web does) keeps every card
    again = [{k: v for k, v in card.items() if k not in ("result", "missing")} for card in items]
    assert client.put(url, json={"title": "T", "items": again}).status_code == 200
    assert [card["id"] for card in client.get(url).json()["items"]] == ["a", "b"]


def test_page_saved_before_t45a_still_reads(api):
    client, _, _ = api
    client.put("/api/workspaces/olist/page", json={"title": "Cũ", "items": [note("old")]})
    entry = client.get("/api/workspaces/olist/page").json()["items"][0]
    assert entry["layout"] is None and entry["width"] == 3


@pytest.mark.parametrize("layout", [
    {"x": 6, "y": 0, "w": 7, "h": 1}, {"x": 12, "y": 0, "w": 1, "h": 1}, {"x": 0, "y": 1000, "w": 1, "h": 1},
    {"x": 0, "y": 0, "w": 0, "h": 1}, {"x": 0, "y": 0, "w": 1, "h": 41}, {"x": 0, "y": 0, "w": 13, "h": 1},
])
def test_page_card_layout_rejects_out_of_grid(api, layout):
    client, _, _ = api
    response = client.put("/api/workspaces/olist/page", json={"title": "T", "items": [note("a", layout=layout)]})
    assert response.status_code == 422


def test_page_card_layout_accepts_edges(api):
    client, _, _ = api
    edge = {"x": 11, "y": 999, "w": 1, "h": 40}
    full = {"x": 0, "y": 0, "w": 12, "h": 1}
    response = client.put("/api/workspaces/olist/page", json={"title": "T", "items": [
        note("a", layout=edge), note("b", layout=full)]})
    assert response.status_code == 200


# 7. no regression -------------------------------------------------------------------------------
def test_manifest_with_origin_loads_and_old_manifest_has_none(api):
    client, _, root = api
    wid = make_workspace(client)
    old = load_manifest(root / wid / "manifest.yaml")
    assert "origin" not in old["foreign_keys"][0]  # imported manifests stay as before
    client.put(f"/api/workspaces/{wid}/relations", json={"relations": [USER_REL]})
    new = load_manifest(root / wid / "manifest.yaml")
    assert new["foreign_keys"][0]["origin"] == "user"


def test_question_still_runs_after_relation_put(api):
    client, _, _ = api
    wid = make_workspace(client)
    client.put(f"/api/workspaces/{wid}/relations", json={"relations": [USER_REL]})
    sid = client.post("/api/sessions", json={"workspace_id": wid}).json()["session_id"]
    response = client.post(f"/api/sessions/{sid}/ask", json={"question": "Bao nhiêu đơn?"})
    answer = [block for block in response.text.split("\n\n") if block.startswith("event: answer")][0]
    payload = json.loads(answer.splitlines()[1].removeprefix("data: "))
    assert payload["status"] == "ok" and payload["rows"] == [[4]]


def test_pipeline_prompt_uses_new_relation(api):
    client, workspaces, _ = api
    wid = make_workspace(client)
    client.put(f"/api/workspaces/{wid}/relations", json={"relations": []})
    assert "orders.customer_id" not in workspaces.catalog(wid).schema_context().to_prompt().split("Quan hệ")[-1]
    client.put(f"/api/workspaces/{wid}/relations", json={"relations": [USER_REL]})
    assert "orders.customer_id -> customers.customer_id" in workspaces.catalog(wid).schema_context().to_prompt()


def test_page_card_hidden_defaults_false_and_roundtrips(api):
    client, _, _ = api
    url = "/api/workspaces/olist/page"
    assert client.put(url, json={"title": "T", "items": [note("a"), note("b", hidden=True)]}).status_code == 200
    items = client.get(url).json()["items"]
    assert items[0].get("hidden", False) is False and items[1]["hidden"] is True
    again = [{k: v for k, v in card.items() if k not in ("result", "missing")} for card in items]
    assert client.put(url, json={"title": "T", "items": again}).status_code == 200
    assert [card.get("hidden", False) for card in client.get(url).json()["items"]] == [False, True]
