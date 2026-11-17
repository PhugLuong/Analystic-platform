"""T25a: Page View per workspace (cards pinned from any session; grid order, width, chart encoding)."""
from __future__ import annotations

from tests.test_api_app import create_session, events, make_client
from viqa.api.store import SessionStore


def ask(client, sid: str, question: str = "Tổng mã sản phẩm?") -> str:
    answer = events(client.post(f"/api/sessions/{sid}/ask", json={"question": question}))[-2][1]
    return answer["id"]


def card(card_id: str, sid: str, rid: str, kind: str = "chart", width: int = 3, **extra) -> dict:
    return {"id": card_id, "kind": kind, "width": width, "session_id": sid, "result_id": rid, **extra}


def test_empty_page_and_unknown_workspace(catalog, monkeypatch, tmp_path):
    with make_client(catalog, monkeypatch, tmp_path) as client:
        page = client.get("/api/workspaces/olist/page")
        assert page.status_code == 200
        assert page.json() == {"title": "Trang tổng quan", "subtitle": "", "items": [], "updated_at": None}
        assert client.get("/api/workspaces/khong_co/page").status_code == 404
        assert client.put("/api/workspaces/khong_co/page", json={"title": "x", "items": []}).status_code == 404


def test_save_and_load_cards_with_result_data_in_order(catalog, monkeypatch, tmp_path):
    with make_client(catalog, monkeypatch, tmp_path) as client:
        first, second = create_session(client), create_session(client)
        kq1, kq2 = ask(client, first), ask(client, second)
        encoding = {"chartKind": "bar", "channels": {"y": {"field": "total"}}}
        body = {"title": "  Doanh thu 2018  ", "subtitle": "Tổng hợp", "items": [
            card("a", second, kq2, kind="kpi", width=2),
            {"id": "ghi-chu", "kind": "note", "width": 6, "text": "Doanh thu tăng đều"},
            card("b", first, kq1, encoding=encoding),
        ]}
        saved = client.put("/api/workspaces/olist/page", json=body)
        assert saved.status_code == 200
        page = client.get("/api/workspaces/olist/page").json()
        assert page == saved.json()
        assert page["title"] == "Doanh thu 2018" and page["subtitle"] == "Tổng hợp" and page["updated_at"]
        assert [item["id"] for item in page["items"]] == ["a", "ghi-chu", "b"]
        kpi, note, chart = page["items"]
        assert kpi["kind"] == "kpi" and kpi["width"] == 2 and kpi["missing"] is False
        assert kpi["result"]["id"] == kq2 and kpi["result"]["rows"] == [[kpi["result"]["rows"][0][0]]]
        assert note["text"] == "Doanh thu tăng đều" and note["result"] is None and note["missing"] is False
        assert chart["encoding"] == encoding and chart["result"]["question"] == "Tổng mã sản phẩm?"


def test_invalid_cards_are_rejected(catalog, monkeypatch, tmp_path):
    with make_client(catalog, monkeypatch, tmp_path) as client:
        sid = create_session(client)
        rid = ask(client, sid)

        def put(items, title="Trang"):
            return client.put("/api/workspaces/olist/page", json={"title": title, "items": items}).status_code

        assert put([card("a", sid, rid, width=4)]) == 422
        assert put([card("a", sid, rid, kind="map")]) == 422
        assert put([{"id": "n", "kind": "note", "width": 6}]) == 422  # a note needs text
        assert put([{"id": "n", "kind": "note", "width": 6, "text": "x", "session_id": sid, "result_id": rid}]) == 422
        assert put([{"id": "c", "kind": "chart", "width": 3}]) == 422  # a chart needs a result
        assert put([card("a", sid, rid), card("a", sid, rid, kind="table")]) == 422  # duplicate card id
        assert put([card(f"c{i}", sid, rid) for i in range(31)]) == 422
        assert put([card("a", sid, rid, encoding={"x": "y" * 5000})]) == 422
        assert put([], title=" ") == 422
        assert put([card("a", sid, "kq_99")]) == 400
        assert put([card("a", "khong-co", rid)]) == 400
        other = client.post("/api/sessions", json={"workspace_id": "olist"}).json()["session_id"]
        assert put([card("a", other, rid)]) == 400  # session exists but has no such result
        assert client.get("/api/workspaces/olist/page").json()["items"] == []


def test_deleted_source_marks_card_missing(catalog, monkeypatch, tmp_path):
    with make_client(catalog, monkeypatch, tmp_path) as client:
        sid = create_session(client)
        rid = ask(client, sid)
        saved = client.put("/api/workspaces/olist/page", json={"title": "T", "items": [card("a", sid, rid)]})
        assert saved.status_code == 200
        assert client.delete(f"/api/sessions/{sid}").status_code == 204
        item = client.get("/api/workspaces/olist/page").json()["items"][0]
        assert item["missing"] is True and item["result"] is None and item["result_id"] == rid


def test_page_belongs_to_workspace_and_is_dropped_with_it():
    store = SessionStore(":memory:")
    store.save_page("w1", "Một", "", [{"id": "n", "kind": "note", "width": 6, "text": "x"}])
    store.save_page("w2", "Hai", "", [])
    assert store.get_page("w1")["title"] == "Một" and store.get_page("w2")["title"] == "Hai"
    store.drop_workspace("w1")
    assert store.get_page("w1") is None and store.get_page("w2") is not None
    store.close()
