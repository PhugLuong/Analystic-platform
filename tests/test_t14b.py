"""T14b: login is on by default, the first-run hint, and the login payload shape."""
from __future__ import annotations

import os
import subprocess
import sys

from fastapi.testclient import TestClient

from tests.test_api_workspaces import model_registry
from viqa.api.app import create_app
from viqa.config import Settings

HINT = "Chưa có tài khoản. Tạo quản trị viên: python -m viqa.users add admin --role admin"


def test_login_is_on_unless_the_variable_says_otherwise(monkeypatch) -> None:
    monkeypatch.delenv("VIQA_AUTH", raising=False)
    assert Settings().auth is True
    monkeypatch.setenv("VIQA_AUTH", "0")
    assert Settings().auth is False


def test_hint_appears_without_accounts_and_not_in_fake_mode(tmp_path, catalog, capsys) -> None:
    def build(auth: bool, fake_llm: bool = False) -> None:
        create_app(Settings(auth=auth, knowledge=False), catalog=catalog, registry=model_registry(tmp_path),
                   sessions_db=":memory:", fake_llm=fake_llm)

    build(auth=True)
    assert capsys.readouterr().err.splitlines() == [HINT]
    build(auth=True, fake_llm=True)
    assert HINT not in capsys.readouterr().err
    build(auth=False)
    assert HINT not in capsys.readouterr().err


def test_login_payload_matches_me(tmp_path, catalog) -> None:
    app = create_app(Settings(auth=True, knowledge=False), catalog=catalog, registry=model_registry(tmp_path),
                     sessions_db=":memory:", fake_llm=True)
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "admin1234"})
        assert login.json() == {"username": "admin", "role": "admin", "auth": True}
        assert client.get("/api/auth/me").json() == login.json()


def test_utf8_output_helper_survives_a_cp1252_pipe() -> None:
    code = (
        "from viqa.api.__main__ import use_utf8_output\n"
        "import sys\n"
        "use_utf8_output()\n"
        "print('Chưa có tài khoản. Tạo quản trị viên', file=sys.stderr)\n"
        "print('CẢNH BÁO: đã tạo tài khoản demo')\n"
    )
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONPATH": "src"}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert "Chưa có tài khoản".encode() in done.stderr
