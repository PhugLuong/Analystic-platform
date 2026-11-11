from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from viqa.api.store import SessionLimitError, SessionStore


def test_session_store_persists_sessions_results_and_auto_title(tmp_path) -> None:
    path = tmp_path / "sessions.sqlite"
    question = "Phân tích doanh thu của từng cửa hàng trong khoảng thời gian được chọn và so sánh"
    store = SessionStore(path)
    sid = store.create_session("ws_1")

    assert store.add(sid, {"question": question, "rows": [[1]], "parent_id": None}) == "kq_1"
    store.close()

    reopened = SessionStore(path)
    session = reopened.get_session(sid)
    assert session["title"] == "Phân tích doanh thu của từng cửa hàng trong khoảng thời gian"
    assert session["result_count"] == 1
    assert reopened.get(sid, "kq_1")["rows"] == [[1]]
    assert "rows" not in reopened.list(sid)[0]
    reopened.close()


def test_session_store_renames_lists_and_deletes_with_cascade() -> None:
    store = SessionStore(":memory:")
    older = store.create_session("ws_1", "Cũ")
    newer = store.create_session("ws_1", "Mới")
    store.add(older, {"question": "Câu đầu", "rows": []})
    store.rename_session(older, "Đã đổi tên")

    sessions = store.list_sessions("ws_1")
    assert {item["id"] for item in sessions} == {older, newer}
    assert next(item for item in sessions if item["id"] == older)["title"] == "Đã đổi tên"
    assert store.delete_session(older) is True
    assert store.delete_session(older) is False
    with pytest.raises(KeyError):
        store.get(older, "kq_1")
    # Review T16 (F8): deleting a session must not leave orphan result rows behind.
    assert _result_rows(store) == 0
    store.add(newer, {"question": "Câu khác", "rows": []})
    assert _result_rows(store) == 1
    assert store.drop_workspace("ws_1") == 1
    assert _result_rows(store) == 0
    store.close()


def _result_rows(store: SessionStore) -> int:
    return int(store._connection.execute("SELECT COUNT(*) FROM results").fetchone()[0])


def test_session_store_never_reuses_ids_and_enforces_hard_limit() -> None:
    store = SessionStore(":memory:", max_results=2)
    sid = store.create_session("ws_1")
    assert store.add(sid, {"question": "Một", "rows": []}) == "kq_1"
    store.delete_result(sid, "kq_1")
    assert store.add(sid, {"question": "Hai", "rows": []}) == "kq_2"
    assert store.add(sid, {"question": "Ba", "rows": []}) == "kq_3"
    with pytest.raises(SessionLimitError, match="đủ 2 kết quả"):
        store.add(sid, {"question": "Bốn", "rows": []})
    store.close()


def test_session_store_serializes_concurrent_writes() -> None:
    store = SessionStore(":memory:", max_results=50)
    sid = store.create_session("ws_1")
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(lambda n: store.add(sid, {"question": str(n), "rows": [[n]]}), range(20)))

    assert len(set(ids)) == 20
    assert len(store.list(sid)) == 20
    store.close()
