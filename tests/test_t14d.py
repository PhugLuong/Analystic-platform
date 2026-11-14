"""T14d: self-registration waiting for an admin, and password-reset requests handled by an admin."""
from __future__ import annotations

import sqlite3
from threading import Lock

import pytest
from fastapi.testclient import TestClient

from tests.test_api_workspaces import model_registry
from viqa.api.app import create_app
from viqa.auth import MAX_PENDING, AuthStore
from viqa.config import Settings
from viqa.users import main as users_cli

RESET_BODY = {"message": "Nếu tên đăng nhập tồn tại, yêu cầu đã được gửi tới quản trị viên."}


def _app(tmp_path, catalog, auth: bool = True):
    return create_app(Settings(auth=auth, knowledge=False), catalog=catalog, registry=model_registry(tmp_path),
                      sessions_db=":memory:", fake_llm=True)


def _login(client: TestClient, username: str, password: str):
    return client.post("/api/auth/login", json={"username": username, "password": password})


@pytest.fixture()
def clients(tmp_path, catalog):
    """An admin client (fake account admin/admin1234) and an anonymous one on the same app."""
    with TestClient(_app(tmp_path, catalog)) as admin:
        assert _login(admin, "admin", "admin1234").status_code == 200
        yield admin, TestClient(admin.app)


def _row(admin: TestClient, username: str) -> dict:
    return next(row for row in admin.get("/api/users").json() if row["username"] == username)


def test_old_database_without_status_column_keeps_every_account_active() -> None:
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.executescript(
        """
        CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
                            role TEXT NOT NULL CHECK (role IN ('admin', 'user')), created_at TEXT NOT NULL);
        INSERT INTO users VALUES ('u1', 'old.admin', 'x', 'admin', '2026-01-01T00:00:00+00:00');
        INSERT INTO users VALUES ('u2', 'old.user', 'x', 'user', '2026-01-01T00:00:00+00:00');
        """
    )
    auth = AuthStore(connection, Lock())
    assert {row["username"]: row["status"] for row in auth.list_users()} == {"old.admin": "active",
                                                                            "old.user": "active"}
    assert auth.get_user("u2").status == "active"
    AuthStore(connection, Lock())  # opening twice must not fail on the existing column


def test_register_waits_for_approval_and_then_logs_in(clients) -> None:
    admin, anonymous = clients
    response = anonymous.post("/api/auth/register", json={"username": " New.User ", "password": "pass-1234"})
    assert response.status_code == 201 and response.json() == {"username": "new.user", "status": "pending"}
    assert _row(admin, "new.user")["status"] == "pending" and _row(admin, "new.user")["role"] == "user"
    wrong = _login(anonymous, "new.user", "wrong-pass")
    assert wrong.status_code == 401 and wrong.json()["detail"] == "Sai tên đăng nhập hoặc mật khẩu"
    blocked = _login(anonymous, "new.user", "pass-1234")
    assert blocked.status_code == 403 and blocked.json()["detail"] == "Tài khoản đang chờ quản trị viên duyệt"
    assert "set-cookie" not in blocked.headers and anonymous.get("/api/auth/me").status_code == 401
    uid = _row(admin, "new.user")["id"]
    assert admin.patch(f"/api/users/{uid}", json={"status": "active"}).status_code == 200
    ok = _login(anonymous, "new.user", "pass-1234")
    assert ok.status_code == 200 and ok.json()["role"] == "user"


def test_register_errors(clients) -> None:
    _, anonymous = clients
    assert anonymous.post("/api/auth/register", json={"username": "ab", "password": "pass-1234"}).status_code == 400
    assert anonymous.post("/api/auth/register", json={"username": "okname", "password": "short"}).status_code == 400
    dup = anonymous.post("/api/auth/register", json={"username": "admin", "password": "pass-1234"})
    assert dup.status_code == 409 and dup.json()["detail"] == "Tên đăng nhập đã tồn tại"


def test_register_never_takes_a_role(clients) -> None:
    admin, anonymous = clients
    response = anonymous.post("/api/auth/register",
                              json={"username": "sneaky", "password": "pass-1234", "role": "admin"})
    assert response.status_code == 422
    assert all(row["username"] != "sneaky" for row in admin.get("/api/users").json())


def test_register_stops_at_fifty_pending(clients) -> None:
    _, anonymous = clients
    for number in range(MAX_PENDING):
        body = {"username": f"wait{number:02d}", "password": "pass-1234"}
        assert anonymous.post("/api/auth/register", json=body).status_code == 201
    over = anonymous.post("/api/auth/register", json={"username": "one.more", "password": "pass-1234"})
    assert over.status_code == 429
    assert over.json()["detail"] == "Đang có quá nhiều yêu cầu chờ duyệt, vui lòng thử lại sau"


def test_reset_request_answers_the_same_for_known_and_unknown_names(clients) -> None:
    admin, anonymous = clients
    known = anonymous.post("/api/auth/reset-request", json={"username": "Analyst"})
    unknown = anonymous.post("/api/auth/reset-request", json={"username": "no.such.person"})
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json()) == (202, RESET_BODY)
    assert _row(admin, "analyst")["reset_requested_at"] is not None
    assert all(row["username"] != "no.such.person" for row in admin.get("/api/users").json())
    assert sum(row["reset_requested_at"] is not None for row in admin.get("/api/users").json()) == 1
    assert _row(admin, "admin")["reset_requested_at"] is None


def test_reset_request_ignores_pending_accounts(clients) -> None:
    admin, anonymous = clients
    anonymous.post("/api/auth/register", json={"username": "waiting", "password": "pass-1234"})
    assert anonymous.post("/api/auth/reset-request", json={"username": "waiting"}).json() == RESET_BODY
    assert _row(admin, "waiting")["reset_requested_at"] is None


def test_new_password_clears_the_reset_request_and_deleting_does_too(clients) -> None:
    admin, anonymous = clients
    anonymous.post("/api/auth/reset-request", json={"username": "analyst"})
    uid = _row(admin, "analyst")["id"]
    assert admin.patch(f"/api/users/{uid}", json={"password": "brand-new-pass"}).status_code == 200
    assert _row(admin, "analyst")["reset_requested_at"] is None
    anonymous.post("/api/auth/reset-request", json={"username": "analyst"})
    assert _row(admin, "analyst")["reset_requested_at"] is not None
    assert admin.delete(f"/api/users/{uid}").status_code == 204
    assert all(row["username"] != "analyst" for row in admin.get("/api/users").json())


def test_status_patch_rules(clients) -> None:
    admin, anonymous = clients
    anonymous.post("/api/auth/register", json={"username": "waiting", "password": "pass-1234"})
    pending = _row(admin, "waiting")["id"]
    analyst = _row(admin, "analyst")["id"]
    assert admin.patch(f"/api/users/{analyst}", json={"status": "pending"}).status_code == 400  # active -> pending
    assert admin.patch(f"/api/users/{analyst}", json={"status": "active"}).status_code == 400  # not pending
    assert admin.patch(f"/api/users/{pending}", json={"status": "pending"}).status_code == 400
    assert admin.patch(f"/api/users/{pending}", json={"status": "bogus"}).status_code == 422
    user = TestClient(admin.app)  # a plain user may not approve anyone
    assert _login(user, "analyst", "analyst1234").status_code == 200
    assert user.patch(f"/api/users/{pending}", json={"status": "active"}).status_code == 403
    assert user.get("/api/users").status_code == 403
    assert _row(admin, "waiting")["status"] == "pending"


def test_new_routes_answer_409_when_login_is_off(tmp_path, catalog) -> None:
    with TestClient(_app(tmp_path, catalog, auth=False)) as client:
        body = {"username": "someone", "password": "pass-1234"}
        assert client.post("/api/auth/register", json=body).status_code == 409
        assert client.post("/api/auth/reset-request", json={"username": "someone"}).status_code == 409


def test_cli_list_shows_the_status(tmp_path, capsys, monkeypatch) -> None:
    db = str(tmp_path / "cli.sqlite")
    monkeypatch.setenv("VIQA_NEW_PASSWORD", "boss-pass-1")
    assert users_cli(["--db", db, "add", "boss", "--role", "admin"]) == 0
    capsys.readouterr()
    assert users_cli(["--db", db, "list"]) == 0
    assert capsys.readouterr().out.split("\t")[:3] == ["boss", "admin", "active"]
