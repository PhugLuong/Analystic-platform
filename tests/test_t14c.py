"""T14c: fixes from the XR1 cross review (atomic last-admin rule, checked report title, full session, health)."""
from __future__ import annotations

import sqlite3
import threading
from threading import Lock

import pytest

from tests.test_api_app import create_session, events, make_client
from tests.test_t14a import apps  # noqa: F401 - fixture
from tests.test_t18a import COUNT_SQL, Q1, Q2, RANKING_SQL, REQUEST, SETTINGS, planner, report_output
from viqa.api.store import SessionStore
from viqa.auth import AuthError, AuthStore
from viqa.config import Settings
from viqa.contracts import ReportPlanOutput, SQLCandidate
from viqa.insight import Facts
from viqa.llm import FakeLLM
from viqa.report import Finding, ReportAgent, compose_report


class WriteGate:
    """Connection proxy: the first admin count waits (briefly) for the other thread.

    Under the old code (count and write under separate locks) both threads read "2 admins" at the same moment, so
    both go on to write. With the count and the write under one lock the second thread cannot even start, so the
    wait times out and the two calls run one after the other.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._prefix = "SELECT COUNT(*) FROM users WHERE role"
        self._barrier = threading.Barrier(2, timeout=0.5)

    def execute(self, sql: str, *args):
        if sql.lstrip().startswith(self._prefix):
            try:
                self._barrier.wait()
            except threading.BrokenBarrierError:
                pass
        return self._connection.execute(sql, *args)

    def __enter__(self):
        return self._connection.__enter__()

    def __exit__(self, *exc):
        return self._connection.__exit__(*exc)

    def __getattr__(self, name: str):
        return getattr(self._connection, name)


def _try(function, *args) -> None:
    try:
        function(*args)
    except (AuthError, KeyError):
        pass


@pytest.mark.parametrize("action", ["remove", "demote"])
def test_last_admin_rule_is_atomic(action: str) -> None:
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    gate = WriteGate(connection)
    auth = AuthStore(gate, Lock())  # type: ignore[arg-type]
    a, b = auth.add_user("admin.a", "12345678", "admin"), auth.add_user("admin.b", "12345678", "admin")
    if action == "remove":
        def call(user):
            auth.remove_user(user.id)
    else:
        def call(user):
            auth.update_user(user.id, role="user")
    threads = [threading.Thread(target=_try, args=(call, user)) for user in (a, b)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert auth.count("admin") == 1


def test_plan_title_goes_through_the_number_check() -> None:
    finding = Finding("Doanh thu?", "ok", Facts(["tong: 5."]), "s", "kq_1")
    report = compose_report(None, [finding], "Báo cáo", title="Doanh thu tăng 999%")
    assert "999" not in report["title"] and report["title"] == "Báo cáo"
    assert compose_report(None, [finding], "Báo cáo", title="Tổng 5")["title"] == "Tổng 5"
    writer = report_output()
    writer.title = "Tăng 777%"
    assert compose_report(writer, [finding], "Báo cáo", title="Tổng quan")["title"] == "Tổng quan"


def test_report_plan_event_hides_a_title_with_invented_numbers(catalog) -> None:
    def plan(title: str):
        agent = ReportAgent(FakeLLM([ReportPlanOutput(title=title, questions=[Q1])]), catalog.schema_context())
        return next(iter(agent.run(REQUEST, lambda q: None, [], 1)))  # type: ignore[arg-type,return-value]

    assert plan("Doanh thu tăng 999%").payload["title"] == ""
    assert plan("Báo cáo sản phẩm").payload["title"] == "Báo cáo sản phẩm"


def test_report_near_the_session_cap_still_ends_cleanly(catalog, monkeypatch, tmp_path) -> None:
    def factory(_):
        return FakeLLM([planner("report"), ReportPlanOutput(title="t", questions=[Q1, Q2]),
                        planner(), SQLCandidate(sql=RANKING_SQL), planner(), SQLCandidate(sql=COUNT_SQL),
                        report_output()])

    with make_client(catalog, monkeypatch, tmp_path, factory, settings=Settings(**SETTINGS),
                     session_max_results=2) as client:
        sid = create_session(client)
        stream = events(client.post(f"/api/sessions/{sid}/ask", json={"question": REQUEST}))
        names = [name for name, _ in stream]
        assert names[-1] == "end" and "error" in names
        assert "Phiên đã đủ 2 kết quả" in dict(stream)["error"]["message"]


def test_report_stream_ends_when_the_last_record_cannot_be_stored(catalog, monkeypatch, tmp_path) -> None:
    def factory(_):
        return FakeLLM([planner("report"), ReportPlanOutput(title="t", questions=[Q1]),
                        planner(), SQLCandidate(sql=RANKING_SQL), report_output()])

    real_add = SessionStore.add

    def add(self, session_id, record):
        if record.get("question_type") == "report":
            from viqa.api.store import SessionLimitError
            raise SessionLimitError("Phiên đã đủ 500 kết quả, hãy tạo phiên mới")
        return real_add(self, session_id, record)

    monkeypatch.setattr(SessionStore, "add", add)
    with make_client(catalog, monkeypatch, tmp_path, factory, settings=Settings(**SETTINGS)) as client:
        sid = create_session(client)
        names = [name for name, _ in events(client.post(f"/api/sessions/{sid}/ask", json={"question": REQUEST}))]
    assert names[-2:] == ["error", "end"] and "answer" not in names


def test_page_report_is_refused_when_the_session_has_too_little_room(catalog, monkeypatch, tmp_path) -> None:
    def factory(_):
        return FakeLLM([SQLCandidate(sql=COUNT_SQL)])

    settings = Settings(row_limit=100, max_repairs=0, planner=False, knowledge=False, report_steps=2)
    with make_client(catalog, monkeypatch, tmp_path, factory, settings=settings, session_max_results=3) as client:
        sid = create_session(client)
        assert client.post(f"/api/sessions/{sid}/ask", json={"question": "Đếm"}).status_code == 200
        cards = [{"session_id": sid, "result_id": "kq_1"}]
        # 2 free places, but 2 extra steps + the report itself need 3
        response = client.post(f"/api/sessions/{sid}/report", json={"cards": cards, "focus": "Tổng quan", "extra": 2})
        assert response.status_code == 409 and "Phiên đã đủ 3 kết quả" in response.json()["detail"]


def test_page_report_checks_room_for_the_requested_extra_only(catalog, monkeypatch, tmp_path) -> None:
    def factory(_):
        return FakeLLM([SQLCandidate(sql=COUNT_SQL), report_output()])

    settings = Settings(row_limit=100, max_repairs=0, planner=False, knowledge=False, report_steps=2)
    with make_client(catalog, monkeypatch, tmp_path, factory, settings=settings, session_max_results=2) as client:
        sid = create_session(client)
        assert client.post(f"/api/sessions/{sid}/ask", json={"question": "Đếm"}).status_code == 200
        cards = [{"session_id": sid, "result_id": "kq_1"}]
        # exactly 1 free place: extra=1 needs 2 -> refused, extra=0 needs 1 -> runs
        refused = client.post(f"/api/sessions/{sid}/report", json={"cards": cards, "extra": 1})
        assert refused.status_code == 409
        stream = events(client.post(f"/api/sessions/{sid}/report", json={"cards": cards, "extra": 0}))
        assert [name for name, _ in stream][-2:] == ["answer", "end"]


def test_health_hides_numbers_before_login(apps) -> None:  # noqa: F811
    clients, anonymous = apps
    assert anonymous.get("/api/health").json() == {"status": "ok"}
    body = clients["an"].get("/api/health").json()
    assert body["status"] == "ok" and "workspaces" in body
