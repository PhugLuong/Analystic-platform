"""LLM access. Pipeline code depends only on the `LLMClient` protocol, never on LiteLLM directly."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from viqa.config import Settings
from viqa.contracts import Usage

T = TypeVar("T", bound=BaseModel)
Messages = list[dict[str, str]]
_call_lock = threading.Lock()
_last_call_started: float | None = None


def _wait_for_call_slot(min_interval_s: float) -> None:
    global _last_call_started
    with _call_lock:
        now = time.monotonic()
        if _last_call_started is not None:
            wait = _last_call_started + min_interval_s - now
            if wait > 0:
                time.sleep(wait)
        _last_call_started = time.monotonic()


class LLMError(RuntimeError):
    """The model could not produce a valid structured answer."""

    def __init__(self, message: str, usage: Usage | None = None):
        super().__init__(message)
        self.usage = usage or Usage()


class LLMClient(Protocol):
    def complete(self, messages: Messages, schema: type[T]) -> tuple[T, Usage]: ...


class LiteLLMClient:
    """Structured output through LiteLLM. No model fallback: one run measures one model."""

    def __init__(self, settings: Settings | None = None, *, max_attempts: int = 2):
        self.settings = settings or Settings()
        self.max_attempts = max_attempts

    def _api_key(self) -> str | None:
        if not self.settings.api_key_env:
            return None
        value = os.environ.get(self.settings.api_key_env, "")
        if not value:
            raise LLMError(f"Thiếu khóa API trong biến môi trường {self.settings.api_key_env}")
        return value

    @staticmethod
    def _json_instruction(schema: type[BaseModel]) -> str:
        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        return (
            "Trả lời DUY NHẤT một đối tượng JSON đúng lược đồ sau, không thêm chữ nào khác:\n"
            f"{schema_json}"
        )

    def _messages(self, messages: Messages, schema: type[BaseModel]) -> Messages:
        copied = [dict(message) for message in messages]
        if self.settings.json_mode == "json_schema":
            return copied
        instruction = self._json_instruction(schema)
        if copied:
            copied[-1]["content"] = f"{copied[-1]['content']}\n\n{instruction}"
        else:
            copied.append({"role": "user", "content": instruction})
        return copied

    @staticmethod
    def _unwrap_json(content: str) -> str:
        stripped = content.strip()
        match = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", stripped, flags=re.IGNORECASE | re.DOTALL)
        return (match.group(1) if match else stripped).strip()

    def complete(self, messages: Messages, schema: type[T]) -> tuple[T, Usage]:
        api_key = self._api_key()
        import litellm  # imported lazily so tests and tooling do not need it

        usage = Usage()
        base_messages = self._messages(messages, schema)
        attempt_messages = base_messages
        last_error = ""
        for _ in range(self.max_attempts):  # one retry by default when JSON does not match the schema
            _wait_for_call_slot(self.settings.llm_min_interval_s)
            started = time.perf_counter()
            request = dict(
                model=self.settings.model,
                messages=attempt_messages,
                temperature=self.settings.temperature,
                max_tokens=self.settings.max_output_tokens,
                timeout=self.settings.llm_timeout_s,
            )
            if self.settings.api_base:
                request["api_base"] = self.settings.api_base
            if api_key is not None:
                request["api_key"] = api_key
            if self.settings.json_mode == "json_schema":
                request["response_format"] = schema
            elif self.settings.json_mode == "json_object":
                request["response_format"] = {"type": "json_object"}
            response = litellm.completion(**request)
            usage.calls += 1
            usage.llm_ms += (time.perf_counter() - started) * 1000
            if getattr(response, "usage", None):
                usage.input_tokens += response.usage.prompt_tokens or 0
                usage.output_tokens += response.usage.completion_tokens or 0
            content = response.choices[0].message.content or ""
            try:
                return schema.model_validate_json(self._unwrap_json(content)), usage
            except ValidationError as err:
                last_error = str(err).splitlines()[0]
                retry = f"JSON không hợp lệ ({last_error}). Trả lại đúng JSON theo lược đồ."
                attempt_messages = [*base_messages, {"role": "assistant", "content": content},
                                    {"role": "user", "content": retry}]
        raise LLMError(f"Mô hình không trả JSON hợp lệ: {last_error}", usage=usage)


class FakeLLM:
    """Scripted client for tests. Each item is a model instance or a callable(messages) -> instance."""

    def __init__(self, script: list[BaseModel | Callable[[Messages], BaseModel]]):
        self.script = list(script)
        self.calls: list[Messages] = []

    def complete(self, messages: Messages, schema: type[T]) -> tuple[T, Usage]:
        self.calls.append(messages)
        if not self.script:
            raise LLMError("FakeLLM: hết kịch bản")
        item = self.script.pop(0)
        value = item(messages) if callable(item) and not isinstance(item, BaseModel) else item
        if not isinstance(value, schema):
            raise LLMError(f"FakeLLM: cần {schema.__name__}, kịch bản trả {type(value).__name__}")
        return value, Usage(calls=1)
