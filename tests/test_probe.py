import os
from types import SimpleNamespace

from viqa.probe import main

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")


def response(content):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=2, completion_tokens=3),
    )


def test_probe_auto_stops_at_first_success_and_hides_key(monkeypatch, capsys):
    calls = []

    def completion(**kwargs):
        calls.append(kwargs)
        if kwargs["response_format"] is not None and kwargs["response_format"] != {"type": "json_object"}:
            raise RuntimeError("provider rejected sk-test-SECRET")
        return response('{"sql":"SELECT COUNT(*) FROM orders"}')

    monkeypatch.setenv("VIQA_API_KEY_ENV", "MISTRAL_API_KEY")
    monkeypatch.setenv("MISTRAL_API_KEY", "sk-test-SECRET")
    monkeypatch.setattr("litellm.completion", completion)
    assert main(["--json-mode", "auto"]) == 0
    output = capsys.readouterr().out
    assert len(calls) == 2
    assert "Chế độ đề xuất: VIQA_JSON_MODE=json_object" in output
    assert "sk-test-SECRET" not in output


def test_probe_auto_returns_one_when_all_modes_fail(monkeypatch, capsys):
    calls = []

    def completion(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("no mode")

    monkeypatch.setattr("litellm.completion", completion)
    assert main(["--json-mode", "auto"]) == 1
    assert len(calls) == 3
    assert "Không chế độ nào dùng được" in capsys.readouterr().out
