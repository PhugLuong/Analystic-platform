"""Storytelling report (T18a, D10): an agent plans up to N analyses, runs each through the SQL pipeline, then one
LLM call writes the report from the computed facts.

As in T17b the model never computes numbers: every part of the report is checked against the facts of the findings
it may use, a failing section falls back to its facts and a failing bullet is dropped.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from viqa import prompts
from viqa.contracts import (
    AnalysisPlan,
    Event,
    ExecutionResult,
    ReportOutput,
    ReportPlanOutput,
    SchemaContext,
    Usage,
)
from viqa.insight import FALLBACK_FACTS, Facts, compute_facts, numbers_supported
from viqa.knowledge.model import KnowledgeItem
from viqa.llm import LLMClient, LLMError

MAX_SUMMARY = 5
MAX_LIST = 6
TITLE_CHARS = 120
QUESTION_CHARS = 300
COLUMNS_SHOWN = 15
DEFAULT_REQUEST = "Báo cáo tổng hợp từ các kết quả đã chọn"
# The report is one long JSON answer: the writer call gets a larger output budget and wait than an analysis call
# (the Mistral smoke run timed out at 1.200 tokens / 60 s on all three reports).
REPORT_MAX_OUTPUT_TOKENS = 3000
REPORT_TIMEOUT_S = 180.0


@dataclass
class Finding:
    """One analysis the report can tell: its question, the stored result it points to and the computed facts."""
    question: str
    status: str  # result status: ok, empty, error, out_of_scope, blocked
    facts: Facts = field(default_factory=Facts)
    session_id: str = ""
    result_id: str = ""

    @property
    def usable(self) -> bool:
        return self.status == "ok" and bool(self.facts.lines)


def finding_from_record(record: dict[str, Any], session_id: str) -> Finding:
    """A stored result (the answer record of the API) as a finding; facts are recomputed from its rows."""
    columns = [column for column in record.get("columns") or [] if isinstance(column, dict)]
    rows = record.get("rows") or []
    facts = Facts()
    if columns and rows:
        result = ExecutionResult(
            columns=[str(column.get("name", "")) for column in columns],
            column_types=[str(column.get("duckdb_type", "")) for column in columns],
            rows=rows, row_count=int(record.get("row_count") or len(rows)),
        )
        plan = record.get("plan")
        facts = compute_facts(result, AnalysisPlan.model_validate(plan) if isinstance(plan, dict) else None,
                               str(record.get("question", "")), str(record.get("sql") or ""))
    return Finding(question=str(record.get("question", "")), status=str(record.get("status", "")), facts=facts,
                   session_id=session_id, result_id=str(record.get("id", "")))


def _tables(schema: SchemaContext) -> str:
    return "\n".join(f"- {table.name}: {', '.join(column.name for column in table.columns[:COLUMNS_SHOWN])}"
                     for table in schema.tables) or "- (không có)"


def _methods(methods: Sequence[KnowledgeItem]) -> str:
    return "\n".join(f"- {item.prompt_line()}" for item in methods) or "- (không có)"


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold().rstrip("?.")


def plan_report(llm: LLMClient, request: str, schema: SchemaContext, methods: Sequence[KnowledgeItem],
                existing: Sequence[str], limit: int) -> tuple[ReportPlanOutput, Usage]:
    """At most `limit` distinct new questions; a failed call falls back to the request itself as one analysis."""
    if limit <= 0:
        return ReportPlanOutput(title="", questions=[]), Usage()
    system = prompts.render("report_plan", tables=_tables(schema), methods=_methods(methods),
                            existing="\n".join(f"- {question}" for question in existing) or "- (chưa có)",
                            max_steps=str(limit))
    try:
        output, usage = llm.complete([{"role": "system", "content": system}, {"role": "user", "content": request}],
                                     ReportPlanOutput)
    except LLMError as error:
        return ReportPlanOutput(title="", questions=[request]), error.usage
    except Exception:  # noqa: BLE001 - provider timeouts are not always LLMError; plan the request itself
        return ReportPlanOutput(title="", questions=[request]), Usage()
    seen = {_fold(question) for question in existing}
    questions: list[str] = []
    for question in output.questions:
        text = " ".join(question.split())[:QUESTION_CHARS]
        if text and _fold(text) not in seen:
            seen.add(_fold(text))
            questions.append(text)
    questions = questions[:limit]
    if not questions and not existing:
        questions = [request]
    return ReportPlanOutput(title=output.title.strip(), questions=questions), usage


def _findings_block(findings: Sequence[Finding]) -> str:
    blocks = []
    for number, finding in enumerate(findings, start=1):
        lines = "\n".join(f"  - {line}" for line in finding.facts.lines)
        blocks.append(f"Phát hiện {number}. Câu hỏi: {finding.question}\n{lines}")
    return "\n".join(blocks)


def _merged(findings: Sequence[Finding]) -> Facts:
    merged = Facts()
    for finding in findings:
        merged.lines.extend(finding.facts.lines)
        merged.values.update(finding.facts.values)
    return merged


def _fallback_text(finding: Finding) -> str:
    return " ".join(finding.facts.lines[:FALLBACK_FACTS])


def _section(finding: Finding, heading: str, text: str, source: str) -> dict[str, Any]:
    return {"heading": heading, "text": text, "source": source, "question": finding.question,
            "session_id": finding.session_id, "result_id": finding.result_id}


def _limitations(findings: Sequence[Finding]) -> list[str]:
    notes = []
    for finding in findings:
        if finding.status == "empty":
            notes.append(f"Không có dữ liệu cho câu: {finding.question}")
        elif finding.status == "ok" and not finding.facts.lines:
            notes.append(f"Không rút được dữ kiện từ câu: {finding.question}")
        elif finding.status != "ok":
            notes.append(f"Không phân tích được câu: {finding.question}")
    return notes


def compose_report(output: ReportOutput | None, findings: Sequence[Finding], request: str,
                   title: str = "") -> dict[str, Any]:
    """The report as stored: every numbered part checked against the facts it may use (see the module doc)."""
    usable = [finding for finding in findings if finding.usable]
    merged = _merged(usable)
    counts = {"llm": 0, "facts": 0, "dropped": 0}

    def checked_list(items: Sequence[str], limit: int) -> list[str]:
        kept = []
        for item in items:
            text = item.strip()
            if not text:
                continue
            if numbers_supported(text, merged, request):
                kept.append(text)
            else:
                counts["dropped"] += 1
        return kept[:limit]

    sections: list[dict[str, Any]] = []
    told: set[int] = set()
    for part in output.sections if output is not None else []:
        index = part.finding - 1
        if not 0 <= index < len(usable) or index in told:
            counts["dropped"] += 1
            continue
        told.add(index)
        finding = usable[index]
        allowed = f"{request} {finding.question}"
        heading = part.heading.strip()
        if not heading or not numbers_supported(heading, finding.facts, allowed):
            heading = finding.question
        text = part.text.strip()
        if text and numbers_supported(text, finding.facts, allowed):
            sections.append(_section(finding, heading, text, "llm"))
            counts["llm"] += 1
        else:
            sections.append(_section(finding, heading, _fallback_text(finding), "facts"))
            counts["facts"] += 1
    for index, finding in enumerate(usable):  # a finding the model skipped is still told, by its facts
        if index not in told:
            sections.append(_section(finding, finding.question, _fallback_text(finding), "facts"))
            counts["facts"] += 1

    summary = checked_list(output.summary, MAX_SUMMARY) if output is not None else []
    summary_source = "llm" if summary else "facts"
    if not summary:
        summary = [finding.facts.lines[min(1, len(finding.facts.lines) - 1)] for finding in usable][:MAX_SUMMARY]
    context = output.context.strip() if output is not None else ""
    if not context or not numbers_supported(context, merged, request):
        context = f"Báo cáo trả lời yêu cầu: {request}"
    heading = request
    for candidate in ((output.title if output is not None else ""), title, request):
        candidate = candidate.strip()
        if candidate and numbers_supported(candidate, merged, request):
            heading = candidate
            break
    return {
        "title": heading[:TITLE_CHARS],
        "context": context,
        "summary": summary,
        "summary_source": summary_source,
        "sections": sections,
        "checks": checked_list(output.checks, MAX_LIST) if output is not None else [],
        "recommendations": checked_list(output.recommendations, MAX_LIST) if output is not None else [],
        "limitations": (checked_list(output.limitations, MAX_LIST) if output is not None else [])
        + _limitations(findings),
        "source": "llm" if output is not None else "facts",
        "edited": False,
        "checked": counts,
    }


def write_report(llm: LLMClient, request: str, findings: Sequence[Finding],
                 methods: Sequence[KnowledgeItem]) -> tuple[ReportOutput | None, Usage, str | None]:
    usable = [finding for finding in findings if finding.usable]
    system = prompts.render("report", findings=_findings_block(usable), methods=_methods(methods))
    try:
        output, usage = llm.complete([{"role": "system", "content": system}, {"role": "user", "content": request}],
                                     ReportOutput)
    except LLMError as error:
        return None, error.usage, f"Không viết được báo cáo, hiển thị dữ kiện: {error}"
    except Exception as error:  # noqa: BLE001 - e.g. a provider timeout: the facts still make a report
        return None, Usage(), f"Không viết được báo cáo, hiển thị dữ kiện: {type(error).__name__}"
    return output, usage, None


class ReportAgent:
    """Runs the report flow as a stream of events; `analyze(question)` runs and stores one analysis."""

    def __init__(self, llm: LLMClient, schema: SchemaContext, methods: Sequence[KnowledgeItem] = (),
                 max_steps: int = 5, writer: LLMClient | None = None):
        self.llm = llm
        self.writer = writer or llm
        self.schema = schema
        self.methods = list(methods)
        self.max_steps = max_steps
        self.usage = Usage()
        self.report: dict[str, Any] | None = None
        self.steps: list[dict[str, str]] = []
        self.warning: str | None = None

    def run(self, request: str, analyze: Callable[[str], Finding], findings: Sequence[Finding] = (),
            extra: int | None = None) -> Iterator[Event]:
        """`extra` new analyses at most (default: the agent's limit); `findings` are results already chosen."""
        request = request.strip() or DEFAULT_REQUEST
        chosen = list(findings)
        limit = min(self.max_steps if extra is None else extra, self.max_steps)
        plan, usage = plan_report(self.llm, request, self.schema, self.methods,
                                  [finding.question for finding in chosen], limit)
        self.usage.add(usage)
        shown = plan.title if numbers_supported(plan.title, Facts([]), request) else ""  # no number beyond the request
        yield Event(type="report_plan", payload={"title": shown, "questions": plan.questions,
                                                 "chosen": len(chosen)})
        for index, question in enumerate(plan.questions):
            yield Event(type="report_step", payload={"index": index, "question": question, "status": "running"})
            finding = analyze(question)
            chosen.append(finding)
            self.steps.append({"question": question, "status": finding.status, "result_id": finding.result_id})
            yield Event(type="report_step", payload={"index": index, "question": question, "status": finding.status,
                                                     "result_id": finding.result_id})
        if not any(finding.usable for finding in chosen):
            self.warning = "Không có phân tích nào cho dữ kiện để viết báo cáo"
            self.report = compose_report(None, chosen, request, plan.title)
            yield Event(type="report", payload={"title": self.report["title"], "sections": 0})
            return
        output, usage, warning = write_report(self.writer, request, chosen, self.methods)
        self.usage.add(usage)
        self.warning = warning
        self.report = compose_report(output, chosen, request, plan.title)
        yield Event(type="report", payload={"title": self.report["title"],
                                            "sections": len(self.report["sections"])})
