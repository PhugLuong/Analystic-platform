import json
import os
from types import SimpleNamespace

import pytest

from viqa.config import Settings
from viqa.contracts import SQLCandidate
from viqa.llm import LiteLLMClient, LLMError

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")


def response(content, input_tokens=3, output_tokens=4):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=input_tokens, completion_tokens=output_tokens),
    )


def test_settings_read_multi_model_environment_and_validate_json_mode(monkeypatch):
    for name in ("VIQA_API_BASE", "VIQA_API_KEY_ENV", "VIQA_JSON_MODE"):
        monkeypatch.delenv(name, raising=False)
    defaults = Settings()
    assert defaults.api_base == ""
    assert defaults.api_key_env == ""
    assert defaults.json_mode == "json_schema"

    monkeypatch.setenv("VIQA_API_BASE", "https://model.example/v1")
    monkeypatch.setenv("VIQA_API_KEY_ENV", "MISTRAL_API_KEY")
    monkeypatch.setenv("VIQA_JSON_MODE", "prompt")
    configured = Settings()
    assert (configured.api_base, configured.api_key_env, configured.json_mode) == (
        "https://model.example/v1",
        "MISTRAL_API_KEY",
        "prompt",
    )

    monkeypatch.setenv("VIQA_JSON_MODE", "abc")
    with pytest.raises(ValueError):
        Settings()


def test_litellm_passes_optional_endpoint_and_reads_named_key_at_call_time(monkeypatch):
    calls = []

    def completion(**kwargs):
        calls.append(kwargs)
        return response('{"sql":"SELECT 1"}')

    monkeypatch.setattr("litellm.completion", completion)
    LiteLLMClient(Settings()).complete([{"role": "user", "content": "q"}], SQLCandidate)
    assert "api_base" not in calls[0] and "api_key" not in calls[0]

    settings = Settings(api_base="https://model.example/v1", api_key_env="MISTRAL_API_KEY")
    monkeypatch.setenv("MISTRAL_API_KEY", "first-key")
    LiteLLMClient(settings).complete([{"role": "user", "content": "q"}], SQLCandidate)
    monkeypatch.setenv("MISTRAL_API_KEY", "second-key")
    LiteLLMClient(settings).complete([{"role": "user", "content": "q"}], SQLCandidate)
    assert calls[1]["api_base"] == "https://model.example/v1"
    assert [calls[1]["api_key"], calls[2]["api_key"]] == ["first-key", "second-key"]


def test_litellm_missing_named_key_fails_before_call_without_leaking_secret(monkeypatch):
    called = False

    def completion(**kwargs):
        nonlocal called
        called = True
        raise AssertionError(kwargs)

    monkeypatch.setattr("litellm.completion", completion)
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    with pytest.raises(LLMError, match="MISTRAL_API_KEY") as caught:
        LiteLLMClient(Settings(api_key_env="MISTRAL_API_KEY")).complete([], SQLCandidate)
    assert called is False
    assert "sk-test-SECRET" not in str(caught.value)


@pytest.mark.parametrize(
    ("mode", "response_format"),
    [
        ("json_schema", SQLCandidate),
        ("json_object", {"type": "json_object"}),
        ("prompt", None),
    ],
)
def test_json_modes_send_expected_format_and_schema_instruction(monkeypatch, mode, response_format):
    calls = []

    def completion(**kwargs):
        calls.append(kwargs)
        return response('{"sql":"SELECT 1"}')

    monkeypatch.setattr("litellm.completion", completion)
    original = [{"role": "user", "content": "Câu hỏi"}]
    LiteLLMClient(Settings(json_mode=mode)).complete(original, SQLCandidate)
    if response_format is None:
        assert "response_format" not in calls[0]
    else:
        assert calls[0]["response_format"] == response_format
    content = calls[0]["messages"][-1]["content"]
    if mode == "json_schema":
        assert content == "Câu hỏi"
    else:
        assert "Trả lời DUY NHẤT một đối tượng JSON đúng lược đồ sau" in content
        assert json.dumps(SQLCandidate.model_json_schema(), ensure_ascii=False) in content
    assert original == [{"role": "user", "content": "Câu hỏi"}]


def test_fenced_json_is_unwrapped_and_invalid_json_retries_with_combined_usage(monkeypatch):
    replies = [response("```json\n{\"sql\":\"SELECT 1\"}\n```")]
    monkeypatch.setattr("litellm.completion", lambda **kwargs: replies.pop(0))
    value, usage = LiteLLMClient().complete([], SQLCandidate)
    assert value.sql == "SELECT 1" and usage.calls == 1

    calls = []

    def invalid(**kwargs):
        calls.append(kwargs)
        return response("{}", input_tokens=2, output_tokens=1)

    monkeypatch.setattr("litellm.completion", invalid)
    with pytest.raises(LLMError) as caught:
        LiteLLMClient().complete([], SQLCandidate)
    assert len(calls) == 2
    assert caught.value.usage.calls == 2
    assert caught.value.usage.input_tokens == 4
    assert caught.value.usage.output_tokens == 2


@pytest.mark.parametrize("mode", ["json_object", "prompt"])
def test_retry_keeps_schema_instruction_for_prompt_modes(monkeypatch, mode):
    calls = []
    replies = [response("{}"), response('{"sql":"SELECT 1"}')]

    def completion(**kwargs):
        calls.append(kwargs)
        return replies.pop(0)

    monkeypatch.setattr("litellm.completion", completion)
    value, _ = LiteLLMClient(Settings(json_mode=mode)).complete(
        [{"role": "user", "content": "Câu hỏi"}], SQLCandidate
    )

    assert value.sql == "SELECT 1"
    assert len(calls) == 2
    retry_contents = [message["content"] for message in calls[1]["messages"]]
    assert any("Trả lời DUY NHẤT một đối tượng JSON đúng lược đồ sau" in content for content in retry_contents)
    schema_json = json.dumps(SQLCandidate.model_json_schema(), ensure_ascii=False)
    assert any(schema_json in content for content in retry_contents)
