"""T60d: several Overview pages per owner: storage, migration, API, isolation."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from tests.test_api_workspaces import csv_upload, model_registry
from tests.test_t14a import apps  # noqa: F401  (fixture: admin, an, binh clients with login on)
from viqa.api.app import create_app
from viqa.api.store import SessionStore
from viqa.config import Settings
from viqa.contracts import SQLCandidate
from viqa.llm import FakeLLM
from viqa.workspaces import ImportLimits, WorkspaceRegistry


def note(card_id: str, text: str = "ghi chú") -> dict:
    return {"id": card_id, "kind": "note", "width": 3, "text": text}


def table_card(card_id: str, sid: str, rid: str = "kq_1") -> dict:
    return {"id": card_id, "kind": "table", "width": 3, "session_id": sid, "result_id": rid}


@pytest.fixture()
def api(tmp_path, catalog):
    workspaces = WorkspaceRegistry(tmp_path / "workspaces", catalog, limits=ImportLimits())

    def factory(_):
        return FakeLLM([SQLCandidate(sql="SELECT COUNT(*) AS n FROM products")])

    app = create_app(
        Settings(planner=False, row_limit=100, workspace_root=str(tmp_path / "workspaces")),
        catalog=catalog, llm_factory=factory, registry=model_registry(tmp_path), workspaces=workspaces,
        sessions_db=str(tmp_path / "sessions.sqlite"),
    )
    with TestClient(app) as client:
        yield client
    workspaces.close()


BASE = "/api/workspaces/olist"


def titles(client) -> list[str]:
    return [page["title"] for page in client.get(f"{BASE}/pages").json()["pages"]]


# 1. migration -----------------------------------------------------------------------------------
def test_old_pages_row_becomes_page_p1_once(tmp_path):
    path = tmp_path / "old.sqlite"
    SessionStore(path).close()
    raw = sqlite3.connect(path)
    cards = ('[{"id":"a","kind":"note","width":3,"text":"x"},'
             '{"id":"b","kind":"table","width":3,"session_id":"s","result_id":"kq_1"}]')
    raw.execute("INSERT INTO pages VALUES ('olist@u1', 'Cũ', 'phụ', ?, '2026-01-01T00:00:00+00:00')", (cards,))
    raw.commit()
    raw.close()
    for _ in range(2):  # opening twice must not duplicate
        store = SessionStore(path)
        pages = store.list_pages("olist@u1")
        assert [(p["id"], p["title"], p["position"], p["cards"]) for p in pages] == [("p1", "Cũ", 0, 1)]
        page = store.get_page_by_id("olist@u1", "p1")
        assert page is not None and [c["id"] for c in page["items"]] == ["a", "b"]  # type: ignore[union-attr]
        store.close()
    raw = sqlite3.connect(path)
    assert raw.execute("SELECT COUNT(*) FROM pages").fetchone()[0] == 1  # old table kept
    raw.close()


def test_save_page_no_longer_writes_the_old_table(tmp_path):
    store = SessionStore(tmp_path / "s.sqlite")
    store.save_page("olist", "T", "", [])
    store.save_page("olist", "T2", "", [])
    assert store.connection.execute("SELECT COUNT(*) FROM pages").fetchone()[0] == 0
    assert [p["title"] for p in store.list_pages("olist")] == ["T2"]
    store.close()


# 2. create --------------------------------------------------------------------------------------
def test_create_default_titles_and_limit(api):
    assert titles(api) == ["Trang tổng quan"]
    first = api.post(f"{BASE}/pages")
    assert first.status_code == 200 and first.json()["title"] == "Trang 2" and first.json()["id"]
    assert api.post(f"{BASE}/pages", json={"title": "  "}).json()["title"] == "Trang 3"
    assert api.post(f"{BASE}/pages", json={"title": "Doanh thu"}).json()["title"] == "Doanh thu"
    for _ in range(20 - 4):
        assert api.post(f"{BASE}/pages").status_code == 200
    assert len(titles(api)) == 20
    over = api.post(f"{BASE}/pages")
    assert over.status_code == 409 and "20" in over.json()["detail"]
    assert api.post(f"{BASE}/pages/{api.get(f'{BASE}/pages').json()['pages'][0]['id']}/duplicate").status_code == 409


# 3. delete --------------------------------------------------------------------------------------
def test_delete_middle_page_renumbers_and_last_page_is_kept(api):
    api.get(f"{BASE}/pages")
    ids = [api.post(f"{BASE}/pages", json={"title": name}).json()["id"] for name in ("B", "C", "D")]
    result = api.delete(f"{BASE}/pages/{ids[1]}")
    assert result.status_code == 200
    pages = result.json()["pages"]
    assert [(p["title"], p["position"]) for p in pages] == [("Trang tổng quan", 0), ("B", 1), ("D", 2)]
    for pid in (pages[0]["id"], pages[1]["id"]):
        assert api.delete(f"{BASE}/pages/{pid}").status_code == 200
    last = api.get(f"{BASE}/pages").json()["pages"][0]["id"]
    refused = api.delete(f"{BASE}/pages/{last}")
    assert refused.status_code == 409 and refused.json()["detail"] == "Không thể xóa trang cuối cùng"
    assert titles(api) == ["D"]
    assert api.delete(f"{BASE}/pages/nope").status_code == 404


# 4. rename and move -----------------------------------------------------------------------------
def test_rename_validation_and_move(api):
    api.get(f"{BASE}/pages")
    a = api.get(f"{BASE}/pages").json()["pages"][0]["id"]
    b = api.post(f"{BASE}/pages", json={"title": "B"}).json()["id"]
    c = api.post(f"{BASE}/pages", json={"title": "C"}).json()["id"]
    for bad in ("", "   ", "x" * 121):
        assert api.patch(f"{BASE}/pages/{b}", json={"title": bad}).status_code == 400
    assert api.patch(f"{BASE}/pages/{b}", json={"title": " Mới "}).json()["pages"][1]["title"] == "Mới"
    moved = api.patch(f"{BASE}/pages/{c}", json={"position": 0}).json()["pages"]
    assert [(p["id"], p["position"]) for p in moved] == [(c, 0), (a, 1), (b, 2)]
    clamped = api.patch(f"{BASE}/pages/{c}", json={"position": 99}).json()["pages"]
    assert [p["id"] for p in clamped] == [a, b, c]
    assert [p["id"] for p in api.patch(f"{BASE}/pages/{c}", json={"position": -5}).json()["pages"]] == [c, a, b]
    # the old /page now follows whichever page is first
    assert api.get(f"{BASE}/page").json()["id"] == c
    assert api.put(f"{BASE}/page", json={"title": "Đầu", "items": [note("n")]}).json()["id"] == c
    assert api.get(f"{BASE}/pages/{c}").json()["title"] == "Đầu"
    assert api.patch(f"{BASE}/pages/zzz", json={"title": "x"}).status_code == 404


# 5. duplicate -----------------------------------------------------------------------------------
def test_duplicate_goes_after_the_original_with_fresh_card_ids(api):
    first = api.get(f"{BASE}/pages").json()["pages"][0]["id"]
    api.post(f"{BASE}/pages", json={"title": "Cuối"})
    assert api.put(f"{BASE}/pages/{first}", json={"title": "Gốc", "items": [note("a"), note("b")]}).status_code == 200
    copy = api.post(f"{BASE}/pages/{first}/duplicate")
    assert copy.status_code == 200
    body = copy.json()
    assert body["title"] == "Gốc (bản sao)" and body["id"] != first
    assert titles(api) == ["Gốc", "Gốc (bản sao)", "Cuối"]
    original = api.get(f"{BASE}/pages/{first}").json()["items"]
    assert [c["text"] for c in body["items"]] == [c["text"] for c in original]
    assert not {c["id"] for c in body["items"]} & {c["id"] for c in original}
    assert api.get(f"{BASE}/pages").json()["pages"][1]["cards"] == 0  # notes are not counted
    assert api.post(f"{BASE}/pages/nope/duplicate").status_code == 404


def test_page_by_id_roundtrip_and_404(api):
    pid = api.post(f"{BASE}/pages").json()["id"]
    assert api.get(f"{BASE}/pages/missing").status_code == 404
    assert api.get(f"{BASE}/pages/missing").json()["detail"] == "Không tìm thấy trang"
    saved = api.put(f"{BASE}/pages/{pid}", json={"title": "T", "subtitle": "s", "items": [note("a")]})
    assert saved.status_code == 200 and saved.json()["id"] == pid
    assert api.put(f"{BASE}/pages/missing", json={"title": "T"}).status_code == 404
    assert api.get(f"{BASE}/pages/{pid}").json()["items"][0]["layout"] is None


# 6. isolation -----------------------------------------------------------------------------------
def test_other_users_cannot_touch_a_page_or_use_foreign_results(apps):  # noqa: F811
    clients, _ = apps
    an, binh = clients["an"], clients["binh"]
    an_pages = an.get(f"{BASE}/pages").json()["pages"]
    pid = an_pages[0]["id"]
    assert binh.get(f"{BASE}/pages").json()["pages"][0]["id"] != pid  # binh gets a page of their own
    for call in (
        lambda: binh.get(f"{BASE}/pages/{pid}"),
        lambda: binh.put(f"{BASE}/pages/{pid}", json={"title": "x", "items": []}),
        lambda: binh.patch(f"{BASE}/pages/{pid}", json={"title": "x"}),
        lambda: binh.post(f"{BASE}/pages/{pid}/duplicate"),
        lambda: binh.delete(f"{BASE}/pages/{pid}"),
    ):
        assert call().status_code == 404
    assert an.get(f"{BASE}/pages/{pid}").json()["title"] == "Trang tổng quan"
    # a card that points at another user's result
    sid = an.post("/api/sessions", json={"workspace_id": "olist"}).json()["session_id"]
    an.post(f"/api/sessions/{sid}/ask", json={"question": "Đếm sản phẩm"})
    mine = an.post(f"{BASE}/pages").json()["id"]
    page = {"title": "T", "items": [table_card("c1", sid)]}
    assert an.put(f"{BASE}/pages/{mine}", json=page).status_code == 200
    theirs = binh.post(f"{BASE}/pages").json()["id"]
    assert binh.put(f"{BASE}/pages/{theirs}", json=page).status_code == 400
    # a result of another workspace
    made = an.post("/api/workspaces", data={"name": "Shop"}, files=[("files", csv_upload("t.csv", "a,b\n1,2\n"))])
    other = made.json()["id"]
    own_page = an.get(f"/api/workspaces/{other}/pages").json()["pages"][0]["id"]
    assert an.put(f"/api/workspaces/{other}/pages/{own_page}", json=page).status_code == 400


# 7. drop workspace ------------------------------------------------------------------------------
def test_drop_workspace_removes_every_page_of_that_workspace_only(tmp_path):
    store = SessionStore(tmp_path / "s.sqlite")
    for owner in ("w1", "w1@u1", "w1@u2", "w10", "w10@u1"):
        store.create_page(owner, "A")
        store.create_page(owner, "B")
    store.drop_workspace("w1")
    assert store.list_pages("w1") == [] and store.list_pages("w1@u1") == [] and store.list_pages("w1@u2") == []
    assert len(store.list_pages("w10")) == 2 and len(store.list_pages("w10@u1")) == 2
    store.close()


def test_delete_workspace_route_clears_pages(api, tmp_path):
    made = api.post("/api/workspaces", data={"name": "Shop"}, files=[("files", csv_upload("t.csv", "a,b\n1,2\n"))])
    wid = made.json()["id"]
    api.post(f"/api/workspaces/{wid}/pages")
    assert len(api.get(f"/api/workspaces/{wid}/pages").json()["pages"]) == 2
    assert api.delete(f"/api/workspaces/{wid}").status_code == 204
    raw = sqlite3.connect(tmp_path / "sessions.sqlite")
    assert raw.execute("SELECT COUNT(*) FROM page_list WHERE owner = ?", (wid,)).fetchone()[0] == 0
    raw.close()
