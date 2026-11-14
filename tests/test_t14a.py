"""T14a: login with two roles, login tokens, and who may see which workspace, session and admin route."""
from __future__ import annotations

import sqlite3
from datetime import timedelta
from threading import Lock

import pytest
from fastapi.testclient import TestClient

from tests.test_api_workspaces import csv_upload, model_registry
from viqa.api.app import create_app
from viqa.api.store import SessionStore
from viqa.auth import COOKIE, AuthError, AuthStore, hash_password, verify_password
from viqa.config import Settings
from viqa.contracts import SQLCandidate
from viqa.llm import FakeLLM
from viqa.users import main as users_cli
from viqa.workspaces import ImportLimits, WorkspaceRegistry


def _auth_store(ttl: float = 12.0) -> AuthStore:
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    return AuthStore(connection, Lock(), ttl)


def test_passwords_are_salted_scrypt_hashes() -> None:
    first, second = hash_password("mat-khau-1"), hash_password("mat-khau-1")
    assert first != second and first.startswith("scrypt$") and "mat-khau-1" not in first
    assert verify_password("mat-khau-1", first) and not verify_password("mat-khau-2", first)
    assert not verify_password("mat-khau-1", "plain") and not verify_password("x", "scrypt$1$2$3$zz$00")


def test_store_rules_for_names_passwords_tokens_and_the_last_admin() -> None:
    auth = _auth_store()
    admin = auth.add_user("Admin", "12345678", "admin")
    assert admin.username == "admin"
    for name, password in (("ab", "12345678"), ("có dấu", "12345678"), ("analyst", "short")):
        with pytest.raises(AuthError):
            auth.add_user(name, password)
    with pytest.raises(AuthError, match="tồn tại"):
        auth.add_user("admin", "12345678")
    assert auth.authenticate("ADMIN ", "12345678") == admin
    assert auth.authenticate("admin", "wrong-pass") is None and auth.authenticate("ghost", "12345678") is None
    token = auth.issue_token(admin)
    assert auth.user_for_token(token) == admin and auth.user_for_token("forged") is None
    stored = auth._connection.execute("SELECT token_sha FROM auth_tokens").fetchone()[0]
    assert token not in stored  # only the hash is stored
    auth.revoke(token)
    assert auth.user_for_token(token) is None
    with pytest.raises(AuthError, match="ít nhất một quản trị viên"):
        auth.remove_user(admin.id)
    with pytest.raises(AuthError, match="ít nhất một quản trị viên"):
        auth.update_user(admin.id, role="user")
    old = auth.issue_token(admin)
    auth.update_user(admin.id, password="new-password")
    assert auth.user_for_token(old) is None  # a new password ends the old logins


def test_expired_tokens_are_refused() -> None:
    auth = _auth_store()
    user = auth.add_user("analyst", "12345678")
    auth.ttl = timedelta(seconds=-1)
    assert auth.user_for_token(auth.issue_token(user)) is None


@pytest.fixture()
def apps(tmp_path, catalog):
    workspaces = WorkspaceRegistry(tmp_path / "workspaces", catalog, limits=ImportLimits())

    def factory(_):
        return FakeLLM([SQLCandidate(sql="SELECT COUNT(*) AS n FROM products")])

    app = create_app(Settings(planner=False, knowledge=False, row_limit=100, auth=True,
                              workspace_root=str(tmp_path / "workspaces")),
                     catalog=catalog, llm_factory=factory, registry=model_registry(tmp_path),
                     workspaces=workspaces, sessions_db=str(tmp_path / "sessions.sqlite"))
    with TestClient(app) as admin:
        admin_store = SessionStore(tmp_path / "sessions.sqlite")
        AuthStore(admin_store.connection, admin_store.lock).add_user("boss", "boss-pass-1", "admin")
        admin_store.close()
        assert admin.post("/api/auth/login", json={"username": "boss", "password": "boss-pass-1"}).status_code == 200
        for name in ("an", "binh"):
            assert admin.post("/api/users", json={"username": f"{name}.user", "password": "pass-1234"}).status_code \
                == 201
        clients = {"admin": admin}
        for name in ("an", "binh"):
            client = TestClient(app)
            response = client.post("/api/auth/login", json={"username": f"{name}.user", "password": "pass-1234"})
            assert response.status_code == 200
            assert response.json() == {"username": f"{name}.user", "role": "user", "auth": True}
            clients[name] = client
        yield clients, TestClient(app)
    workspaces.close()


def test_login_sets_an_http_only_cookie_and_logout_ends_it(apps) -> None:
    clients, anonymous = apps
    assert anonymous.get("/api/health").status_code == 200
    assert anonymous.get("/api/workspaces").status_code == 401
    assert anonymous.get("/api/auth/me").status_code == 401
    wrong = anonymous.post("/api/auth/login", json={"username": "an.user", "password": "nope-nope"})
    assert wrong.status_code == 401 and wrong.json()["detail"] == "Sai tên đăng nhập hoặc mật khẩu"
    fresh = TestClient(anonymous.app)
    response = fresh.post("/api/auth/login", json={"username": "an.user", "password": "pass-1234"})
    cookie = response.headers["set-cookie"]
    assert f"{COOKIE}=" in cookie and "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert fresh.get("/api/auth/me").json() == {"username": "an.user", "role": "user", "auth": True}
    assert fresh.post("/api/auth/logout").status_code == 204
    fresh.cookies.set(COOKIE, response.cookies[COOKIE])  # replaying the old token does not work
    assert fresh.get("/api/workspaces").status_code == 401


def test_uploads_and_sessions_belong_to_their_owner(apps) -> None:
    clients, _ = apps
    an, binh, admin = clients["an"], clients["binh"], clients["admin"]
    created = an.post("/api/workspaces", data={"name": "Shop"}, files=[("files", csv_upload("t.csv", "a,b\n1,2\n"))])
    assert created.status_code == 201
    wid = created.json()["id"]
    assert wid in [item["id"] for item in an.get("/api/workspaces").json()]
    assert [item["id"] for item in binh.get("/api/workspaces").json()] == ["olist"]
    assert wid in [item["id"] for item in admin.get("/api/workspaces").json()]
    for path in (f"/api/workspaces/{wid}/schema", f"/api/workspaces/{wid}/page"):
        assert binh.get(path).status_code == 404 and an.get(path).status_code == 200
    assert binh.delete(f"/api/workspaces/{wid}").status_code == 404
    assert binh.post("/api/sessions", json={"workspace_id": wid}).status_code == 404
    assert binh.get(f"/api/sessions?workspace_id={wid}").status_code == 404

    sid = an.post("/api/sessions", json={"workspace_id": "olist"}).json()["session_id"]
    an.post(f"/api/sessions/{sid}/ask", json={"question": "Đếm sản phẩm"})
    assert binh.get(f"/api/sessions/{sid}/results").status_code == 404
    assert binh.post(f"/api/sessions/{sid}/ask", json={"question": "x"}).status_code == 404
    assert [item["id"] for item in an.get("/api/sessions?workspace_id=olist").json()] == [sid]
    assert binh.get("/api/sessions?workspace_id=olist").json() == []
    other = binh.post("/api/sessions", json={"workspace_id": "olist"}).json()["session_id"]
    card = {"id": "c1", "kind": "table", "width": 3, "session_id": sid, "result_id": "kq_1"}
    page = {"title": "Trang", "items": [card]}
    assert binh.put("/api/workspaces/olist/page", json=page).status_code == 400  # another user's result
    assert an.put("/api/workspaces/olist/page", json=page).status_code == 200
    assert binh.get("/api/workspaces/olist/page").json()["items"] == []  # each user has a page on a shared sample
    report = {"cards": [{"session_id": sid, "result_id": "kq_1"}]}
    assert binh.post(f"/api/sessions/{other}/report", json=report).status_code == 400


def test_only_admins_manage_users_and_general_knowledge(apps) -> None:
    clients, _ = apps
    an, admin = clients["an"], clients["admin"]
    assert an.get("/api/users").status_code == 403
    assert an.post("/api/users", json={"username": "hacker", "password": "12345678"}).status_code == 403
    item = {"title": "Giờ vàng", "tier": "domain", "tags": [], "body": "20h–22h."}
    assert an.post("/api/knowledge", json={"pack": "rieng", "slug": "gio", **item}).status_code == 403
    assert an.get("/api/knowledge").status_code == 200
    users = {row["username"]: row for row in admin.get("/api/users").json()}
    assert set(users) == {"boss", "an.user", "binh.user"} and "password_hash" not in users["boss"]
    assert admin.post("/api/users", json={"username": "an.user", "password": "12345678"}).status_code == 409
    assert admin.delete(f"/api/users/{users['boss']['id']}").status_code == 400  # not yourself
    assert admin.patch(f"/api/users/{users['boss']['id']}", json={"role": "user"}).status_code == 400
    promoted = admin.patch(f"/api/users/{users['an.user']['id']}", json={"role": "admin"})
    assert promoted.status_code == 200 and an.get("/api/users").status_code == 200
    assert admin.delete(f"/api/users/{users['binh.user']['id']}").status_code == 204
    assert clients["binh"].get("/api/workspaces").status_code == 401


def test_login_off_keeps_the_old_behaviour(tmp_path, catalog) -> None:
    app = create_app(Settings(planner=False, knowledge=False), catalog=catalog, registry=model_registry(tmp_path),
                     sessions_db=":memory:")
    with TestClient(app) as client:
        assert client.get("/api/auth/me").json() == {"username": None, "role": "admin", "auth": False}
        assert client.get("/api/workspaces").status_code == 200
        assert client.post("/api/auth/login", json={"username": "a", "password": "b"}).status_code == 409


def test_fake_mode_with_login_creates_demo_accounts(tmp_path, catalog, capsys) -> None:
    app = create_app(Settings(auth=True, knowledge=False), catalog=catalog, registry=model_registry(tmp_path),
                     sessions_db=":memory:", fake_llm=True)
    assert "chỉ dùng cho giả lập" in capsys.readouterr().out
    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"username": "analyst", "password": "analyst1234"}).json() == \
            {"username": "analyst", "role": "user", "auth": True}


def test_cli_adds_lists_and_removes_accounts(tmp_path, monkeypatch, capsys) -> None:
    db = str(tmp_path / "users.sqlite")
    monkeypatch.setenv("VIQA_NEW_PASSWORD", "cli-pass-123")
    assert users_cli(["--db", db, "add", "owner", "--role", "admin"]) == 0
    assert users_cli(["--db", db, "add", "staff"]) == 0
    assert users_cli(["--db", db, "add", "staff"]) == 1
    assert users_cli(["--db", db, "remove", "owner"]) == 1  # the last admin stays
    assert users_cli(["--db", db, "remove", "staff"]) == 0
    capsys.readouterr()
    assert users_cli(["--db", db, "list"]) == 0
    assert capsys.readouterr().out.startswith("owner\tadmin")
