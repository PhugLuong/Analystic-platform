from __future__ import annotations

import os

from viqa.api import __main__ as api_main


def test_main_loads_dotenv_without_overriding_environment(monkeypatch, tmp_path, retail_db):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("VIQA_DB_PATH", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "already-set")
    (tmp_path / ".env").write_text(
        f"VIQA_DB_PATH={retail_db}\nGEMINI_API_KEY=sk-test-SECRET\n",
        encoding="utf-8",
    )
    calls = []

    def fake_run(*args, **kwargs):
        calls.append((args, kwargs, os.environ["VIQA_DB_PATH"], os.environ["GEMINI_API_KEY"]))

    monkeypatch.setattr(api_main.uvicorn, "run", fake_run)

    assert api_main.main([]) == 0
    assert len(calls) == 1
    assert calls[0][2:] == (retail_db, "already-set")


def test_main_requires_database_path(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("VIQA_DB_PATH", raising=False)
    calls = []
    monkeypatch.setattr(api_main.uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    assert api_main.main([]) == 2
    assert "VIQA_DB_PATH" in capsys.readouterr().err
    assert calls == []
