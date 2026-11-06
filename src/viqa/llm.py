"""LLM access. Pipeline code depends only on the `LLMClient` protocol, never on LiteLLM directly."""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from viqa.config import Settings
from viqa.contracts import Usage

T = TypeVar("T", bound=BaseModel)
Messages = list[dict[str, str]]


class LLMError(RuntimeError):
    """The model could not produce a valid structured answer."""

    def __init__(self, message: str, usage: Usage | None = None):
        super().__init__(message)
        self.usage = usage or Usage()


class LLMClient(Protocol):
    def complete(self, messages: Messages, schema: type[T]) -> tuple[T, Usage]: ...


class LiteLLMClient:
    """Structured output through LiteLLM. No model fallback: one run measures one model."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()

    def complete(self, messages: Messages, schema: type[T]) -> tuple[T, Usage]:
        import litellm  # imported lazily so tests and tooling do not need it

        usage = Usage()
        attempt_messages = list(messages)
        last_error = ""
        for _ in range(2):  # one retry when the JSON does not match the schema
            started = time.perf_counter()
            response = litellm.completion(
                model=self.settings.model,
                messages=attempt_messages,
                temperature=self.settings.temperature,
                max_tokens=self.settings.max_output_tokens,
                timeout=self.settings.llm_timeout_s,
                response_format=schema,
            )
            usage.calls += 1
            usage.llm_ms += (time.perf_counter() - started) * 1000
            if getattr(response, "usage", None):
                usage.input_tokens += response.usage.prompt_tokens or 0
                usage.output_tokens += response.usage.completion_tokens or 0
            content = response.choices[0].message.content or ""
            try:
                return schema.model_validate_json(content), usage
            except ValidationError as err:
                last_error = str(err).splitlines()[0]
                retry = f"JSON không hợp lệ ({last_error}). Trả lại đúng JSON theo lược đồ."
                attempt_messages = [*messages, {"role": "assistant", "content": content},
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
