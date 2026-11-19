from __future__ import annotations

import argparse
import dataclasses
import hashlib
import importlib.metadata
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from viqa.bench import ext_eval, insight_eval
from viqa.bench.cases import load_cases
from viqa.bench.gold import check_gold
from viqa.bench.metrics import diff_runs, render_summary_md, summarize
from viqa.bench.runner import OracleLLM, rescore_run, run_benchmark
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import SchemaContext
from viqa.knowledge import BUILTIN_DIR, KnowledgeStore
from viqa.knowledge.vectors import connect_vectors
from viqa.llm import LiteLLMClient
from viqa.manifest import load_manifest


def _hash(path: str | Path) -> str:
    data = Path(path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def _git(command: list[str]) -> str | None:
    try:
        return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _version(package: str) -> str | None:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m viqa.bench")
    commands = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--cases", default="bench/retail/cases.sample.yaml")
    common.add_argument("--db", default="")
    common.add_argument("--manifest", default="bench/retail/manifest.yaml")
    commands.add_parser("check-gold", parents=[common])
    run = commands.add_parser("run", parents=[common])
    run.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    run.add_argument("--llm", choices=["litellm", "oracle"], default="litellm")
    run.add_argument("--model")
    run.add_argument("--json-mode", choices=["json_schema", "json_object", "prompt"])
    run.add_argument("--limit", type=int)
    run.add_argument("--ids")
    run.add_argument("--run-id")
    run.add_argument("--resume", action="store_true")
    run.add_argument("--out-root", default="bench/runs")
    run.add_argument("--provider-retries", type=int, default=2)
    run.add_argument("--sleep-between", type=float, default=0.0)
    run.add_argument("--prompt-conventions", choices=["on", "off"])
    run.add_argument("--planner", choices=["on", "off"])
    run.add_argument("--shape-check", choices=["on", "off"])
    run.add_argument("--sql-lint", choices=["on", "off"])
    run.add_argument("--knowledge", choices=["on", "off"])
    run.add_argument("--min-interval", type=float)
    run.add_argument("--retry-wait", type=float, default=20.0)
    run.add_argument("--allow-test", action="store_true")
    summarize_parser = commands.add_parser("summarize")
    summarize_parser.add_argument("run_dir")
    rescore = commands.add_parser("rescore")
    rescore.add_argument("--run", required=True)
    rescore.add_argument("--cases", default="bench/retail/cases.sample.yaml")
    diff = commands.add_parser("diff")
    diff.add_argument("run_dir_a")
    diff.add_argument("run_dir_b")
    insight_eval.register(commands)  # T53d
    ext_eval.register(commands)  # T54b
    return parser


def _configure_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def _build_meta(
    args: argparse.Namespace,
    settings: Settings,
    cases: list[Any],
    run_id: str,
    schema: SchemaContext | None = None,
) -> dict[str, Any]:
    prompt_hashes = {path.name: _hash(path) for path in sorted(Path("src/viqa/prompts").glob("*.md"))}
    api_base = _api_base_host(settings.api_base)
    safe_settings = dataclasses.asdict(settings)
    safe_settings["api_base"] = api_base
    return {
        "run_id": run_id,
        "created_at": datetime.now(UTC).isoformat(),
        "git_commit": _git(["git", "rev-parse", "HEAD"]),
        "git_dirty": bool(_git(["git", "status", "--porcelain"])),
        "model": settings.model,
        "settings": safe_settings,
        "api_base": api_base,
        "json_mode": settings.json_mode,
        "prompt_conventions": settings.prompt_conventions,
        "planner": settings.planner,
        "shape_check": settings.shape_check,
        "sql_lint": settings.sql_lint,
        "schema_prompt_sha256": hashlib.sha256(
            (schema.to_prompt() if schema is not None else "").encode("utf-8")
        ).hexdigest(),
        "llm_min_interval_s": settings.llm_min_interval_s,
        "retry_wait_s": args.retry_wait,
        "llm_mode": args.llm,
        "cases_file": str(Path(args.cases).resolve()),
        "cases_sha256": _hash(args.cases),
        "db_path": str(Path(args.db).resolve()),
        "db_sha256": _hash(args.db),
        "manifest_sha256": _hash(args.manifest),
        "prompt_sha256": prompt_hashes,
        "split": args.split,
        "n_cases": len(cases),
        "python": sys.version.split()[0],
        "duckdb": _version("duckdb"),
        "sqlglot": _version("sqlglot"),
        "litellm": _version("litellm"),
    }


def _api_base_host(value: str) -> str:
    if not value:
        return ""
    parsed = urlsplit(value)
    if not parsed.scheme or not parsed.hostname:
        return ""
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    try:
        port = f":{parsed.port}" if parsed.port is not None else ""
    except ValueError:
        port = ""
    return f"{parsed.scheme}://{host}{port}"


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = _parser().parse_args(argv)
    try:
        if args.command == "run" and args.split in {"test", "all"} and not args.allow_test:
            print("Lỗi: Tập test chỉ dùng khi báo cáo", file=sys.stderr)
            return 1
        if args.command in {"insight", "insight-blind", "insight-metrics"}:  # T53d: stored results, no database flag
            return insight_eval.run_command(args)
        if args.command in {"ext-build", "insight-e2e", "ext-blind", "ext-rescore"}:  # T54b: own databases, no --db
            return ext_eval.run_command(args)
        if args.command == "summarize":
            summary = summarize(args.run_dir)
            path = Path(args.run_dir)
            (path / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
            markdown = render_summary_md(summary)
            (path / "summary.md").write_text(markdown, encoding="utf-8")
            print(markdown, end="")
            return 0
        if args.command == "rescore":
            run_dir = Path(args.run)
            if not (run_dir / "cases.jsonl").exists():
                print(f"Lỗi: không tìm thấy {run_dir / 'cases.jsonl'}", file=sys.stderr)
                return 2
            ordered = {case.id: case.ordered for case in load_cases(args.cases)}
            outcome = rescore_run(run_dir, ordered)
            print(f"Đã chấm lại {outcome['rescored']} bản ghi; bỏ qua {outcome['skipped']} (thiếu giá trị/bị cắt).")
            print(render_summary_md(outcome["summary"]), end="")
            return 0
        if args.command == "diff":
            for run_dir in (Path(args.run_dir_a), Path(args.run_dir_b)):
                missing = run_dir if not run_dir.exists() else run_dir / "cases.jsonl"
                if not missing.exists():
                    print(f"Lỗi: không tìm thấy {missing}", file=sys.stderr)
                    return 2
            result = diff_runs(args.run_dir_a, args.run_dir_b)
            print(f"EA A: {result['ea_a']}; EA B: {result['ea_b']}")
            print(f"Đúng cả hai: {result['both_correct']}; sai cả hai: {result['both_wrong']}")
            print(f"Chỉ A đúng: {result['only_a']}; chỉ B đúng: {result['only_b']}")
            print("ID đổi kết quả: " + (", ".join(result["changed_ids"]) or "không có"))
            return 0
        if not args.db:
            raise ValueError("Thiếu --db")
        cases = load_cases(args.cases)
        manifest = load_manifest(args.manifest)
        catalog = Catalog(args.db, manifest=manifest)
        try:
            if args.command == "run" and args.llm == "litellm":
                try:
                    from dotenv import load_dotenv

                    load_dotenv(Path.cwd() / ".env", override=False)
                except ImportError:
                    pass
            # The benchmark scores SQL only: the insight call (T17b) would cost a call per case and change nothing.
            settings = dataclasses.replace(Settings(db_path=args.db), insight=False, clarify=False)
            if args.command == "check-gold":
                issues = check_gold(cases, catalog, settings)
                if issues:
                    print("\n".join(issues), file=sys.stderr)
                    return 1
                print(f"Đã kiểm tra {len(cases)} câu: 0 vấn đề.")
                return 0
            selected = [case for case in cases if args.split == "all" or case.split == args.split]
            if args.ids:
                wanted = set(args.ids.split(","))
                selected = [case for case in selected if case.id in wanted]
            if args.limit is not None:
                selected = selected[: args.limit]
            if args.model:
                settings = dataclasses.replace(settings, model=args.model)
            if args.json_mode:
                settings = dataclasses.replace(settings, json_mode=args.json_mode)
            if args.prompt_conventions:
                settings = dataclasses.replace(settings, prompt_conventions=args.prompt_conventions == "on")
            if args.planner:
                settings = dataclasses.replace(settings, planner=args.planner == "on")
            if args.shape_check:
                settings = dataclasses.replace(settings, shape_check=args.shape_check == "on")
            if args.sql_lint:
                settings = dataclasses.replace(settings, sql_lint=args.sql_lint == "on")
            if args.knowledge:
                settings = dataclasses.replace(settings, knowledge=args.knowledge == "on")
            knowledge = (
                KnowledgeStore(BUILTIN_DIR, Path(settings.knowledge_root)) if settings.knowledge else None
            )
            retrieval = connect_vectors(knowledge, settings) if knowledge is not None else None
            if args.min_interval is not None:
                settings = dataclasses.replace(settings, llm_min_interval_s=args.min_interval)
            safe_model = re.sub(r"[^A-Za-z0-9._-]+", "-", settings.model).strip("-")
            run_id = args.run_id or f"{datetime.now():%Y%m%d-%H%M%S}_{safe_model}_{args.split}"
            out_dir = Path(args.out_root) / run_id
            model_schema = catalog.schema_context()
            if not settings.prompt_conventions:
                model_schema = model_schema.model_copy(update={"conventions": []})
            meta = _build_meta(args, settings, selected, run_id, model_schema)
            meta["knowledge"] = settings.knowledge
            meta["knowledge_sha256"] = knowledge.version() if knowledge is not None else None
            meta["retrieval"] = retrieval
            meta["exemplars"] = (knowledge.exemplars.version()
                                 if knowledge is not None and settings.exemplars else None)
            meta["embed_model"] = settings.embed_model if retrieval in {"vector", "hybrid", "auto"} else None
            if knowledge is not None and retrieval == "auto":  # T26f: record which side of the budget the run was on
                meta["knowledge_chars"] = knowledge.prompt_chars()
                meta["knowledge_budget"] = knowledge.budget
            if args.llm == "oracle":
                def factory(case: Any) -> OracleLLM:
                    return OracleLLM(case)
            else:
                def factory(case: Any) -> LiteLLMClient:
                    return LiteLLMClient(settings)
            summary = run_benchmark(
                selected,
                catalog,
                factory,
                settings,
                out_dir,
                meta=meta,
                resume=args.resume,
                provider_retries=args.provider_retries,
                sleep_between_s=args.sleep_between,
                retry_wait_s=args.retry_wait,
                knowledge=knowledge,
            )
            records = [json.loads(line) for line in (out_dir / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
            latest = {record["id"]: record for record in records}
            for index, case in enumerate(selected, 1):
                record = latest[case.id]
                marker = "!" if record["provider_error"] else "✓" if record["correct"] else "✗"
                print(f"[{index}/{len(selected)}] {case.id} {marker} {record['latency_ms']:.0f} ms")
            print(render_summary_md(summary), end="")
            return 0
        finally:
            catalog.close()
    except Exception as err:  # noqa: BLE001 - CLI always emits one concise error line
        print(f"Lỗi: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
