from __future__ import annotations

import argparse
import sys
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from viqa.config import Settings


def use_utf8_output() -> None:
    """Vietnamese messages must not crash start-up when output is piped to a cp1252 console or file."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m viqa.api")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--fake-llm", action="store_true")
    args = parser.parse_args(argv)
    use_utf8_output()
    load_dotenv(Path.cwd() / ".env", override=False)
    if not Settings().db_path:
        print("Lỗi: chưa đặt VIQA_DB_PATH (trong .env hoặc biến môi trường)", file=sys.stderr)
        return 2
    factory = "viqa.api.app:create_fake_app" if args.fake_llm else "viqa.api.app:create_app"
    uvicorn.run(factory, factory=True, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
