"""LLM access. Pipeline code depends only on the `LLMClient` protocol, never on LiteLLM directly."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable, Iterator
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


class TextStream:
    """Free text arriving in pieces (T60b). Iterate for the pieces; once the loop ends `usage` is filled in."""

    def __init__(self, source: Callable[[Usage], Iterator[str]]):
        self.usage = Usage()
        self._pieces = source(self.usage)

    def __iter__(self) -> Iterator[str]:
        return self._pieces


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

    def stream_text(self, messages: Messages) -> TextStream:
        """T60b: free text (no JSON instruction) streamed piece by piece. A failure before the first piece is
        retried like `complete`; after text has been given the call stops with an `LLMError` carrying the usage."""
        api_key = self._api_key()
        return TextStream(lambda usage: self._stream(messages, api_key, usage))

    def _stream(self, messages: Messages, api_key: str | None, usage: Usage) -> Iterator[str]:
        import litellm  # imported lazily so tests and tooling do not need it

        last_error = ""
        for attempt in range(self.max_attempts):
            _wait_for_call_slot(self.settings.llm_min_interval_s)
            started = time.perf_counter()
            request: dict = dict(
                model=self.settings.model,
                messages=[dict(message) for message in messages],
                temperature=self.settings.temperature,
                max_tokens=self.settings.max_output_tokens,
                timeout=self.settings.llm_timeout_s,
                stream=True,
            )
            if attempt == 0:  # a provider that refuses the option is called again without it
                request["stream_options"] = {"include_usage": True}
            if self.settings.api_base:
                request["api_base"] = self.settings.api_base
            if api_key is not None:
                request["api_key"] = api_key
            given = False  # T60f: only text with a non-blank character counts as given
            tokens = (0, 0)
            failure: Exception | None = None
            try:
                for chunk in litellm.completion(**request):
                    part = getattr(chunk, "usage", None)
                    if part:
                        tokens = (getattr(part, "prompt_tokens", 0) or 0, getattr(part, "completion_tokens", 0) or 0)
                    choices = getattr(chunk, "choices", None) or []
                    delta = getattr(choices[0].delta, "content", None) if choices else None
                    if delta:
                        given = given or bool(delta.strip())
                        yield delta
            except Exception as error:  # noqa: BLE001 - any provider failure ends this attempt
                failure = error
            usage.calls += 1
            usage.llm_ms += (time.perf_counter() - started) * 1000
            usage.input_tokens += tokens[0]
            usage.output_tokens += tokens[1]
            if failure is None:
                return
            last_error = f"{type(failure).__name__}: {failure}"
            if given:
                raise LLMError(f"Mô hình dừng giữa chừng khi viết: {last_error}", usage=usage) from failure
        raise LLMError(f"Không gọi được mô hình: {last_error}", usage=usage)


STREAM_PIECE = 20  # characters of one scripted piece


class FakeLLM:
    """Scripted client for tests. Each item is a model instance or a callable(messages) -> instance;
    `stream_text` takes a `str` (or a callable returning one) and serves it in pieces of about 20 characters."""

    def __init__(self, script: list[BaseModel | str | Callable[[Messages], BaseModel | str]]):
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

    def stream_text(self, messages: Messages) -> TextStream:
        self.calls.append(messages)
        if not self.script:
            raise LLMError("FakeLLM: hết kịch bản")
        item = self.script.pop(0)
        value = item(messages) if callable(item) and not isinstance(item, BaseModel) else item
        if isinstance(value, BaseModel) or not isinstance(value, str):
            raise AssertionError(f"FakeLLM.stream_text cần một chuỗi trong kịch bản, nhận {type(value).__name__}")
        text = value

        def pieces(usage: Usage) -> Iterator[str]:
            usage.calls += 1
            for start in range(0, len(text), STREAM_PIECE):
                yield text[start:start + STREAM_PIECE]

        return TextStream(pieces)
