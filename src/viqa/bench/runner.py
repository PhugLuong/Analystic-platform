from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from viqa.bench.cases import BenchCase
from viqa.bench.compare import compare_results
from viqa.bench.gold import check_gold
from viqa.bench.linking import extract_schema_refs, schema_link_error
from viqa.bench.metrics import render_summary_md, summarize
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import Answer, PlannerOutput, SQLCandidate, Usage
from viqa.executor import execute
from viqa.knowledge import KnowledgeStore
from viqa.llm import LLMClient, LLMError, Messages, T
from viqa.pipeline import Pipeline


class CaseRecord(BaseModel):
    id: str
    split: str
    group: str
    difficulty: str
    ordered: bool
    question: str
    gold_sql: str | None = None
    pred_sql: str | None = None
    attempts: list[dict[str, Any]] = Field(default_factory=list)
    in_scope_pred: bool | None = None
    question_type_pred: str | None = None
    first_error: bool = False
    plan_filters: list[str] = Field(default_factory=list)
    plan_metrics: list[str] = Field(default_factory=list)
    first_shape_rejected: bool = False
    first_lint_rejected: bool = False
    first_safety_rejected: bool = False
    executed: bool = False
    correct: bool = False
    correct_strict: bool = False
    compare_reason: str = ""
    error: str | None = None
    provider_error: bool = False
    internal_error: bool = False
    gold_rows: int | None = None
    pred_rows: int | None = None
    gold_tables: list[str] | None = None
    pred_tables: list[str] | None = None
    gold_columns: list[str] | None = None
    pred_columns: list[str] | None = None
    schema_link_error: bool | None = None
    knowledge_ids: list[str] = Field(default_factory=list)
    exemplar_ids: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    latency_ms: float = 0.0
    run_attempt: int = 1
    finished_at: str


class OracleLLM:
    def __init__(self, case: BenchCase):
        self.case = case

    def complete(self, messages: Messages, schema: type[T]) -> tuple[T, Usage]:
        if schema is PlannerOutput:
            value = PlannerOutput(
                question_type="analyze" if self.case.gold_sql is not None else "out_of_scope",
                scope_reason="" if self.case.gold_sql is not None else "Ngoài phạm vi dữ liệu",
                intent="", tables=[], metrics=[], dimensions=[], filters=[], answer_shape="other", suggestions=[],
            )
            return value, Usage(calls=1)  # type: ignore[return-value]
        if schema is not SQLCandidate or not self.case.gold_sql:
            raise LLMError("Oracle chỉ hỗ trợ PlannerOutput và SQLCandidate cho câu in-scope")
        value = SQLCandidate(sql=self.case.gold_sql, rationale="oracle")
        return value, Usage(calls=1)  # type: ignore[return-value]


def _refs(sql: str | None) -> tuple[list[str] | None, list[str] | None]:
    if not sql:
        return None, None
    refs = extract_schema_refs(sql)
    if refs is None:
        return None, None
    return sorted(refs[0]), sorted(refs[1])


def _record(
    case: BenchCase,
    answer: Answer,
    gold: Any,
    run_attempt: int,
    exception_error: str | None = None,
    *,
    provider_exception: bool = False,
    internal_error: bool = False,
) -> CaseRecord:
    pred_sql = answer.sql or (answer.attempts[-1].sql if answer.attempts else None)
    in_scope_pred = answer.plan.in_scope if answer.plan is not None else None
    # A question routed to the description document (T21a) produced no SQL answer: not executed, not correct.
    sql_result = answer.result if answer.document is None else None
    comparison = compare_results(gold, sql_result, case.ordered) if gold is not None else None
    if case.gold_sql:
        correct = bool(sql_result is not None and in_scope_pred is not False and comparison and comparison.match)
        correct_strict = bool(
            sql_result is not None and in_scope_pred is not False and comparison and comparison.strict_match
        )
    else:
        correct = bool(answer.plan is not None and answer.plan.in_scope is False and answer.result is None)
        correct_strict = correct
    first = answer.attempts[0] if answer.attempts else None
    provider_error = provider_exception or (
        answer.usage.calls > 0 and answer.usage.input_tokens > 0 and answer.usage.output_tokens == 0
    )
    gold_tables, gold_columns = _refs(case.gold_sql)
    pred_tables, pred_columns = _refs(pred_sql)
    return CaseRecord(
        id=case.id,
        split=case.split,
        group=case.group,
        difficulty=case.difficulty,
        ordered=case.ordered,
        question=case.question,
        gold_sql=case.gold_sql,
        pred_sql=pred_sql,
        attempts=[attempt.model_dump(mode="json") for attempt in answer.attempts],
        in_scope_pred=in_scope_pred,
        question_type_pred=answer.plan.question_type if answer.plan is not None else None,
        first_error=bool(first and first.error and not first.safety_rejected),
        first_shape_rejected=bool(first and first.shape_rejected),
        first_lint_rejected=bool(first and first.lint_rejected),
        plan_filters=list(answer.plan.filters) if answer.plan is not None else [],
        plan_metrics=list(answer.plan.metrics) if answer.plan is not None else [],
        first_safety_rejected=bool(first and first.safety_rejected),
        executed=sql_result is not None,
        correct=correct,
        correct_strict=correct_strict,
        compare_reason=comparison.reason if comparison and not comparison.match else "",
        error=exception_error or answer.error,
        provider_error=provider_error,
        internal_error=internal_error,
        gold_rows=gold.row_count if gold is not None else None,
        pred_rows=answer.result.row_count if answer.result is not None else None,
        gold_tables=gold_tables,
        pred_tables=pred_tables,
        gold_columns=gold_columns,
        pred_columns=pred_columns,
        schema_link_error=schema_link_error(case.gold_sql, pred_sql),
        knowledge_ids=list(answer.knowledge_ids),
        exemplar_ids=list(answer.exemplar_ids),
        usage=answer.usage,
        latency_ms=answer.timings_ms.get("total", 0.0),
        run_attempt=run_attempt,
        finished_at=datetime.now(UTC).isoformat(),
    )


def _is_provider_exception(error: Exception) -> bool:
    module = type(error).__module__
    return isinstance(error, (TimeoutError, ConnectionError)) or module.startswith(
        ("litellm", "openai", "httpx", "httpcore")
    )


def _exception_message(error: Exception, settings: Settings) -> str:
    message = f"{type(error).__name__}: {error}"
    if settings.api_key_env:
        secret = os.environ.get(settings.api_key_env, "")
        if secret:
            message = message.replace(secret, "[đã ẩn]")
    return message


def _latest(path: Path) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                value = json.loads(line)
                latest[value["id"]] = value
    return latest


def run_benchmark(
    cases: list[BenchCase],
    catalog: Catalog,
    llm_factory: Callable[[BenchCase], LLMClient],
    settings: Settings,
    out_dir: Path,
    *,
    meta: dict[str, Any],
    resume: bool = False,
    provider_retries: int = 2,
    sleep_between_s: float = 0.0,
    retry_wait_s: float = 0.0,
    knowledge: KnowledgeStore | None = None,
) -> dict[str, Any]:
    issues = check_gold(cases, catalog, settings)
    if issues:
        raise ValueError("SQL chuẩn không hợp lệ:\n" + "\n".join(issues))
    out_dir = Path(out_dir)
    cases_path, meta_path = out_dir / "cases.jsonl", out_dir / "meta.json"
    if not resume and cases_path.exists():
        raise ValueError(f"Thư mục đã có kết quả: {cases_path}")
    if resume:
        if meta_path.exists():
            old_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            for key in (
                "model", "cases_sha256", "prompt_sha256", "manifest_sha256", "schema_prompt_sha256",
                "planner", "shape_check", "sql_lint", "knowledge", "knowledge_sha256", "exemplars", "split",
            ):
                if old_meta.get(key) != meta.get(key):
                    raise ValueError(f"meta không khớp trường {key}")
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    out_dir.mkdir(parents=True, exist_ok=True)
    if not meta_path.exists():
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    gold_results = {
        item.id: execute(catalog, item.gold_sql, settings.row_limit, settings.query_timeout_s)
        for item in cases
        if item.gold_sql
    }
    existing = _latest(cases_path)
    pending = [item for item in cases if item.id not in existing or existing[item.id].get("provider_error", False)]
    attempts = {item.id: int(existing.get(item.id, {}).get("run_attempt", 0)) for item in cases}
    with cases_path.open("a", encoding="utf-8") as stream:
        for retry_round in range(provider_retries + 1):
            if not pending:
                break
            if retry_round >= 1 and retry_wait_s > 0:
                time.sleep(retry_wait_s * retry_round)
            next_pending: list[BenchCase] = []
            for item in pending:
                attempts[item.id] += 1
                started = time.perf_counter()
                try:
                    # T18c: the benchmark never asks back, whatever VIQA_CLARIFY says
                    bench_settings = replace(settings, clarify=False)
                    answer = Pipeline(catalog, llm_factory(item), bench_settings, knowledge).run(item.question)
                    exception_error = None
                    provider_exception = False
                    internal_error = False
                except Exception as err:  # noqa: BLE001 - provider failures must become benchmark records
                    answer = Answer(question=item.question)
                    answer.timings_ms["total"] = (time.perf_counter() - started) * 1000
                    exception_error = _exception_message(err, settings)
                    provider_exception = _is_provider_exception(err)
                    internal_error = not provider_exception
                record = _record(
                    item,
                    answer,
                    gold_results.get(item.id),
                    attempts[item.id],
                    exception_error,
                    provider_exception=provider_exception,
                    internal_error=internal_error,
                )
                stream.write(record.model_dump_json() + "\n")
                stream.flush()
                if record.provider_error and retry_round < provider_retries:
                    next_pending.append(item)
                if sleep_between_s > 0:
                    time.sleep(sleep_between_s)
            pending = next_pending
    summary = summarize(cases_path)
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "summary.md").write_text(render_summary_md(summary), encoding="utf-8")
    return summary
