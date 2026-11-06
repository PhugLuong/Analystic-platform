from __future__ import annotations

import argparse
import dataclasses
import os
import time
from pathlib import Path

from viqa.config import Settings
from viqa.contracts import SQLCandidate, Usage
from viqa.llm import LiteLLMClient

MODES = ("json_schema", "json_object", "prompt")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m viqa.probe")
    parser.add_argument("--model")
    parser.add_argument("--json-mode", choices=("auto", *MODES), default="auto")
    return parser


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv(Path.cwd() / ".env", override=False)
    except ImportError:
        pass


def _safe_error(error: Exception, settings: Settings) -> str:
    message = f"{type(error).__name__}: {error}".replace("\r", " ").replace("\n", " ")
    if settings.api_key_env:
        secret = os.environ.get(settings.api_key_env, "")
        if secret:
            message = message.replace(secret, "[đã ẩn]")
    return message[:200]


def _print_result(mode: str, ok: bool, elapsed_ms: float, usage: Usage, error: str = "") -> None:
    status = "thành công" if ok else "thất bại"
    suffix = f", lỗi={error}" if error else ""
    print(
        f"{mode}: {status}, {elapsed_ms:.0f} ms, token vào={usage.input_tokens}, "
        f"token ra={usage.output_tokens}{suffix}"
    )


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    _load_dotenv()
    settings = Settings()
    if args.model:
        settings = dataclasses.replace(settings, model=args.model)
    modes = MODES if args.json_mode == "auto" else (args.json_mode,)
    messages = [{"role": "user", "content": "Viết câu SQL đếm số dòng của bảng orders."}]
    for mode in modes:
        mode_settings = dataclasses.replace(settings, json_mode=mode)
        started = time.perf_counter()
        try:
            _, usage = LiteLLMClient(mode_settings, max_attempts=1).complete(messages, SQLCandidate)
        except Exception as error:  # noqa: BLE001 - probe reports provider capability failures concisely
            elapsed_ms = (time.perf_counter() - started) * 1000
            _print_result(mode, False, elapsed_ms, Usage(), _safe_error(error, mode_settings))
            continue
        elapsed_ms = (time.perf_counter() - started) * 1000
        _print_result(mode, True, elapsed_ms, usage)
        print(f"Chế độ đề xuất: VIQA_JSON_MODE={mode}")
        return 0
    print("Không chế độ nào dùng được")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
