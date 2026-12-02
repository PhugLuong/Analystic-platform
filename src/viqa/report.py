"""Storytelling report (T18a, D10; v2 in T60b): an agent plans up to N analyses, runs each through the SQL pipeline,
then one LLM call writes the report as Markdown, streamed piece by piece.

As in T17b the model never computes numbers: once the text is written every block of it is checked against the facts
of the findings it may use (`check_markdown`); a failing paragraph of a chart section falls back to its facts, any
other failing paragraph, bullet or table row is dropped. The v1 section report (`compose_report`) stays for old records.
"""
from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from viqa import prompts
from viqa.contracts import (
    AnalysisPlan,
    DecisionsOutput,
    Event,
    ExecutionResult,
    PageContext,
    ReportMarkdown,
    ReportOutput,
    ReportPlanOutput,
    SchemaContext,
    Usage,
)
from viqa.insight import (
    FALLBACK_FACTS,
    Facts,
    compute_facts,
    fmt,
    missing_diacritics,
    numbers_supported,
    parse_numbers,
    unsupported_numbers,
    with_currency,
)
from viqa.insight import _compact as compact_value
from viqa.knowledge.model import KnowledgeItem
from viqa.llm import LLMClient, LLMError, TextStream

MAX_SUMMARY = 5
MAX_LIST = 6
TITLE_CHARS = 120
QUESTION_CHARS = 300
COLUMNS_SHOWN = 15
DEFAULT_REQUEST = "Báo cáo tổng hợp từ các kết quả đã chọn"
# The report is one long text: the writer call gets a larger output budget and wait than an analysis call
# (the Mistral smoke run timed out at 1.200 tokens / 60 s on all three reports).
REPORT_MAX_OUTPUT_TOKENS = 4000
REPORT_TIMEOUT_S = 180.0


@dataclass
class Finding:
    """One analysis the report can tell: its question, the stored result it points to and the computed facts."""
    question: str
    status: str  # result status: ok, empty, error, out_of_scope, blocked
    facts: Facts = field(default_factory=Facts)
    session_id: str = ""
    result_id: str = ""
    table: str = ""  # T60b: the first rows of the result as a short Markdown table (see `table_markdown`)

    @property
    def usable(self) -> bool:
        return self.status == "ok" and bool(self.facts.lines)


def finding_from_record(record: dict[str, Any], session_id: str) -> Finding:
    """A stored result (the answer record of the API) as a finding; facts are recomputed from its rows."""
    columns = [column for column in record.get("columns") or [] if isinstance(column, dict)]
    rows = record.get("rows") or []
    facts = Facts()
    table = table_markdown([str(column.get("name", "")) for column in columns], rows)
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
                   session_id=session_id, result_id=str(record.get("id", "")), table=table)


def _tables(schema: SchemaContext) -> str:
    return "\n".join(f"- {table.name}: {', '.join(column.name for column in table.columns[:COLUMNS_SHOWN])}"
                     for table in schema.tables) or "- (không có)"


def _methods(methods: Sequence[KnowledgeItem]) -> str:
    return "\n".join(f"- {item.prompt_line()}" for item in methods) or "- (không có)"


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold().rstrip("?.")


def dedupe_findings(findings: Sequence[Finding]) -> list[Finding]:
    """T60f: findings with the same question (after `_fold`) and the same facts are told once; the first stays."""
    kept: list[Finding] = []
    seen: set[tuple[str, str]] = set()
    for finding in findings:
        key = (_fold(finding.question), "|".join(finding.facts.lines) + repr(sorted(finding.facts.values.items())))
        if key not in seen:
            seen.add(key)
            kept.append(finding)
    return kept


def plan_report(llm: LLMClient, request: str, schema: SchemaContext, methods: Sequence[KnowledgeItem],
                existing: Sequence[str], limit: int,
                page: PageContext | None = None) -> tuple[ReportPlanOutput, Usage]:
    """At most `limit` distinct new questions; a failed call falls back to the request itself as one analysis."""
    if limit <= 0:
        return ReportPlanOutput(title="", questions=[]), Usage()
    system = prompts.render("report_plan", tables=_tables(schema), methods=_methods(methods),
                            existing="\n".join(f"- {question}" for question in existing) or "- (chưa có)",
                            max_steps=str(limit), page=_page_block(page))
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


# --- T60b: the short table and the numbers of a finding -------------------------------------------------------------

TABLE_ROWS = 12
TABLE_COLUMNS = 4
_NUMBER_CELL = re.compile(r"-?\d[\d.,]*%?")
_SEPARATOR_ROW = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "có" if value else "không"
    if isinstance(value, int | float) or type(value).__name__ == "Decimal":
        return fmt(float(value))
    return " ".join(compact_value(value).split()).replace("|", "\\|")


def table_markdown(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """The first rows of a result as a short Markdown table: at most 12 rows and 4 columns, numbers written as in
    the facts (dot groups thousands, comma marks decimals). Empty when there is nothing to show."""
    count = min(len(columns), TABLE_COLUMNS)
    if count == 0 or not rows:
        return ""
    lines = ["| " + " | ".join(_cell(name) or "-" for name in columns[:count]) + " |",
             "| " + " | ".join("---" for _ in range(count)) + " |"]
    for row in rows[:TABLE_ROWS]:
        cells = [_cell(value) for value in list(row)[:count]]
        cells += [""] * (count - len(cells))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _row_cells(line: str) -> list[str]:
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") and not inner.endswith("\\|") else inner
    return [part.strip().replace("\\|", "|") for part in re.split(r"(?<!\\)\|", inner)]


def table_facts(table: str) -> tuple[list[str], dict[str, float]]:
    """The rows of a finding's table as fact lines (`SP (São Paulo): 41.746`) and the label -> value pairs."""
    lines: list[str] = []
    values: dict[str, float] = {}
    rows = [line for line in table.splitlines() if line.strip().startswith("|")]
    if len(rows) < 3:
        return lines, values
    header = _row_cells(rows[0])
    for row in rows[2:]:
        cells = _row_cells(row)
        numbers = [(index, cell) for index, cell in enumerate(cells) if _NUMBER_CELL.fullmatch(cell)]
        words = [cell for cell in cells if cell and not _NUMBER_CELL.fullmatch(cell)]
        label = words[0] + (f" ({words[1]})" if len(words) > 1 else "") if words else ""
        for index, cell in numbers:
            name = label or (header[index] if index < len(header) else "")
            if len(numbers) > 1 and label and index < len(header):
                name = f"{label}, {header[index]}"
            lines.append(f"{name}: {cell}" if name else cell)
        if len(numbers) == 1 and label:
            parsed = parse_numbers(numbers[0][1])
            if parsed:
                values.setdefault(label, parsed[0])
    return lines, values


def finding_facts(finding: Finding) -> Facts:
    """The numbers a finding may use: its facts plus the rows of its table."""
    lines, values = table_facts(finding.table)
    if not lines:
        return finding.facts
    return replace(finding.facts, lines=[*finding.facts.lines, *lines], values={**values, **finding.facts.values})


def _union(parts: Sequence[Facts]) -> Facts:
    """The facts of several findings as one. A label with different values in two findings keeps no value, so the
    label/number pairing check never blames a right number for belonging to the other finding."""
    merged = Facts()
    conflicts: set[str] = set()
    for part in parts:
        merged.lines.extend(part.lines)
        for label, value in part.values.items():
            if label in conflicts:
                continue
            if label in merged.values and merged.values[label] != value:
                conflicts.add(label)
                del merged.values[label]
            else:
                merged.values[label] = value
        merged.raw_numbers.extend(part.raw_numbers)
        merged.label_numbers.extend(part.label_numbers)
        merged.raw_values.update(part.raw_values)
        for key, fact in part.named.items():
            merged.named[f"{len(merged.named)}:{key}"] = fact
    return merged


def _findings_block(findings: Sequence[Finding]) -> str:
    """The usable findings for a prompt, each under its number in `findings` (F<n>), with its facts and table."""
    blocks = []
    for number, finding in enumerate(findings, start=1):
        if not finding.usable:
            continue
        lines = "\n".join(f"  - {line}" for line in finding.facts.lines)
        block = f"F{number}. Câu hỏi: {finding.question}\nDữ kiện:\n{lines}"
        if finding.table:
            block += f"\nBảng số liệu ({TABLE_ROWS} dòng đầu):\n{finding.table}"
        blocks.append(block)
    return "\n\n".join(blocks)


def _page_block(page: PageContext | None) -> str:
    if page is None or page.empty:
        return "(không có)"
    lines = []
    if page.title:
        lines.append(f"Tiêu đề trang: {page.title}")
    if page.subtitle:
        lines.append(f"Mô tả trang: {page.subtitle}")
    if page.notes:
        lines.append("Ghi chú của người dùng:")
        lines.extend(f"  * {note}" for note in page.notes)
    return "\n".join(lines)


# --- T60b: the Markdown text, split into blocks and checked block by block ----------------------------------------

_CHART_LINE = re.compile(r"^!\[(.*)\]\(chart://F(\d+)\)$")
_HEADING = re.compile(r"^ {0,3}(#{1,3})\s+(.*?)\s*$")
_LIST_ITEM = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+)(.*)$")
NO_DECISIONS = "Chưa đưa ra được đề xuất quyết định; cần xem lại các phát hiện ở trên."
DECISIONS_HEADING = "Đề xuất quyết định"
MAX_DECISIONS = 4
STANDARD_SECTIONS = (("summary", "Tóm tắt điều hành", ("tóm tắt",)),
                     ("decisions", DECISIONS_HEADING, ("đề xuất",)),
                     ("notes", "Lưu ý và giới hạn", ("lưu ý", "giới hạn")))


@dataclass
class Block:
    kind: str  # h1 h2 h3 para quote item row chart
    text: str  # heading text, the paragraph, the item without its marker, the table line or the chart caption
    marker: str = ""  # item: "- " or "1. "
    ref: int = 0  # chart: the n of chart://F<n>
    table: int = -1  # row: which table of the text
    head: bool = False  # row: the header line
    sep: bool = False  # row: the |---| line


def split_blocks(markdown: str) -> list[Block]:
    """Headings (#, ##, ###), paragraphs, list items, chart lines, table rows and quotes, in order."""
    blocks: list[Block] = []
    current: Block | None = None
    tables = -1
    row_index = -1
    for raw in markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            current = None
            row_index = -1
            continue
        chart = _CHART_LINE.match(stripped)
        heading = _HEADING.match(line)
        if chart:
            blocks.append(Block("chart", chart.group(1).strip(), ref=int(chart.group(2))))
            current, row_index = None, -1
        elif heading:
            blocks.append(Block(f"h{len(heading.group(1))}", heading.group(2)))
            current, row_index = None, -1
        elif stripped.startswith("|"):
            if row_index < 0:
                tables += 1
            row_index += 1
            blocks.append(Block("row", stripped, table=tables, head=row_index == 0,
                                sep=row_index == 1 and bool(_SEPARATOR_ROW.match(stripped))))
            current = None
        else:
            row_index = -1
            item = _LIST_ITEM.match(line)
            if item:
                current = Block("item", item.group(2).strip(), marker=item.group(1).lstrip())
                blocks.append(current)
            elif stripped.startswith(">"):
                if current is not None and current.kind == "quote":
                    current.text += "\n" + stripped
                else:
                    current = Block("quote", stripped)
                    blocks.append(current)
            elif current is not None and current.kind in ("para", "item"):
                current.text += "\n" + stripped
            else:
                current = Block("para", stripped)
                blocks.append(current)
    return blocks


def standard_section(heading: str) -> tuple[str, str] | None:
    folded = heading.casefold()
    for key, name, words in STANDARD_SECTIONS:
        if any(word in folded for word in words):
            return key, name
    return None


def _unfence(markdown: str) -> str:
    """The text without a code fence wrapped around all of it (```markdown ... ```); fences inside stay."""
    text = markdown.strip()
    if not text.startswith("```"):
        return text
    lines = text.split("\n")[1:]
    if lines and lines[-1].strip() == "```":
        lines.pop()
    return "\n".join(lines).strip()


class FenceFilter:
    """The pieces of a streamed text without the code fence some models wrap around the whole answer. The first
    characters are held until it is known whether the text opens with a fence; once it did, the last line is held
    back until the end so a closing fence is never sent."""

    def __init__(self) -> None:
        self.head = ""
        self.decided = False
        self.fenced = False
        self.tail = ""

    def feed(self, piece: str) -> str:
        if not self.decided:
            self.head += piece
            probe = self.head.lstrip()
            if not probe or (len(probe) < 3 and set(probe) == {"`"}):
                return ""
            if not probe.startswith("```"):
                self.decided, out, self.head = True, self.head, ""
                return out
            if "\n" not in probe:
                return ""
            self.decided = self.fenced = True
            piece, self.head = probe.split("\n", 1)[1], ""
        if not self.fenced:
            return piece
        self.tail += piece
        stop = len(self.tail.rstrip())
        start = self.tail.rfind("\n", 0, stop) + 1
        out, self.tail = self.tail[:start], self.tail[start:]
        return out

    def finish(self) -> str:
        if not self.decided:
            out, self.head = self.head, ""
            return out
        out, self.tail = self.tail, ""
        return "" if self.fenced and out.strip() == "```" else out


def _strip_numbers(text: str, facts: Facts, question: str) -> str:
    cleaned = text
    for token in unsupported_numbers(text, facts, question):
        cleaned = cleaned.replace(token, "")
    return re.sub(r"\s{2,}", " ", cleaned).strip(" -–—:,;()")


@dataclass
class _Piece:
    kind: str
    text: str
    std: str = ""
    table: int = -1
    body: bool = False


def _render(pieces: Sequence[_Piece]) -> str:
    out = ""
    for index, piece in enumerate(pieces):
        if index:
            previous = pieces[index - 1]
            tight = piece.kind == previous.kind and piece.kind in ("item", "row")
            out += "\n" if tight else "\n\n"
        out += piece.text
    return out


@dataclass
class CheckedMarkdown:
    markdown: str
    title: str
    checked: dict[str, int]
    charts: list[int]  # the F<n> numbers of the charts in the text, in order


def _title_fallback(title: str, request: str, facts: Facts, question: str) -> str:
    candidate = title.strip()
    if candidate and numbers_supported(candidate, facts, question):
        return candidate
    return request


def check_markdown(markdown: str, findings: Sequence[Finding], request: str, title: str = "") -> CheckedMarkdown:
    """The written text checked block by block (see the module doc). A block may use the numbers of the findings
    charted in its own `##` section, or of all findings when that section charts none (the lead, the summary, the
    decisions, the notes); the user's request and the findings' questions are always allowed."""
    usable = {number: finding for number, finding in enumerate(findings, start=1) if finding.usable}
    blocks = split_blocks(_unfence(markdown))
    section_of: list[int] = []
    section = -1
    for block in blocks:
        if block.kind == "h2":
            section += 1
        section_of.append(section)
    seen: set[int] = set()
    chart_at: dict[int, int] = {}
    charted: dict[int, list[int]] = {}
    for index, block in enumerate(blocks):
        if block.kind == "chart" and block.ref in usable and block.ref not in seen:
            seen.add(block.ref)
            chart_at[index] = block.ref
            charted.setdefault(section_of[index], []).append(block.ref)
    everything = _union([finding_facts(finding) for finding in usable.values()])
    every_question = f"{request} " + " ".join(finding.question for finding in usable.values())

    def scope(sec: int) -> tuple[Facts, str]:
        refs = charted.get(sec)
        if not refs:
            return everything, every_question
        return (_union([finding_facts(usable[ref]) for ref in refs]),
                f"{request} " + " ".join(usable[ref].question for ref in refs))

    counts = {"kept": 0, "replaced": 0, "dropped": 0, "decisions": 0}
    pieces: list[_Piece] = []
    told: dict[int, set[str]] = {}
    dead_tables: set[int] = set()
    heading_text = ""
    for index, block in enumerate(blocks):
        sec = section_of[index]
        facts, extra = scope(sec)
        refs = charted.get(sec) or []
        first = usable[refs[0]] if refs else None
        kind = block.kind
        if kind == "chart":
            ref = chart_at.get(index)
            if ref is None:
                counts["dropped"] += 1
                continue
            finding = usable[ref]
            caption = " ".join(block.text.split())
            if caption and numbers_supported(caption, finding_facts(finding), f"{request} {finding.question}"):
                counts["kept"] += 1
            else:
                counts["replaced" if caption else "kept"] += 1
                caption = finding.question
            caption = caption.replace("[", "(").replace("]", ")")
            pieces.append(_Piece("chart", f"![{caption}](chart://F{ref})"))
        elif kind == "h1" and not heading_text:
            text = block.text.strip()
            if text and numbers_supported(text, everything, every_question):
                counts["kept"] += 1
            else:
                counts["replaced"] += 1
                text = _title_fallback(title, request, everything, every_question)
            heading_text = text
            pieces.append(_Piece("h1", f"# {text}"))
        elif kind in ("h1", "h2", "h3"):
            level = int(kind[1])
            std = standard_section(block.text) if kind == "h2" else None
            text = block.text.strip()
            if text and numbers_supported(text, facts, extra):
                counts["kept"] += 1
            elif kind == "h2" and first is not None:
                counts["replaced"] += 1
                text = first.question
            elif std is not None:
                counts["replaced"] += 1
                text = std[1]
            else:
                cleaned = _strip_numbers(text, facts, extra)
                if cleaned and cleaned != text:
                    counts["replaced"] += 1
                    text = cleaned
                else:
                    counts["dropped"] += 1
                    continue
            pieces.append(_Piece(kind, f"{'#' * level} {text}", std[0] if std else ""))
        elif kind in ("para", "quote"):
            if numbers_supported(block.text, facts, extra) and not missing_diacritics(block.text, facts, extra):
                counts["kept"] += 1
                pieces.append(_Piece("para", block.text))
            elif first is not None and _fallback_text(first) not in told.setdefault(sec, set()):
                told[sec].add(_fallback_text(first))
                counts["replaced"] += 1
                pieces.append(_Piece("para", _fallback_text(first)))
            else:
                counts["dropped"] += 1
        elif kind == "item":
            if numbers_supported(block.text, facts, extra) and not missing_diacritics(block.text, facts, extra):
                counts["kept"] += 1
                pieces.append(_Piece("item", f"{block.marker}{block.text}"))
            else:
                counts["dropped"] += 1
        elif block.table in dead_tables:  # a row of a table whose header failed
            if not block.sep:
                counts["dropped"] += 1
        elif block.sep:
            pieces.append(_Piece("row", block.text, table=block.table))
        elif numbers_supported(block.text, facts, extra):
            counts["kept"] += 1
            pieces.append(_Piece("row", block.text, table=block.table, body=not block.head))
        else:
            counts["dropped"] += 1
            if block.head:
                dead_tables.add(block.table)
                pieces = [piece for piece in pieces if piece.table != block.table]
    bodies = {piece.table for piece in pieces if piece.kind == "row" and piece.body}
    pieces = [piece for piece in pieces if piece.kind != "row" or piece.table in bodies]  # no table without a row
    if not heading_text:
        heading_text = _title_fallback(title, request, everything, every_question)
        pieces.insert(0, _Piece("h1", f"# {heading_text}"))
    missing = [number for number in usable if number not in seen]
    if missing:
        added: list[_Piece] = []
        for number in missing:
            finding = usable[number]
            added += [_Piece("h2", f"## {finding.question}"),
                      _Piece("chart", f"![{finding.question}](chart://F{number})"),
                      _Piece("para", _fallback_text(finding))]
        at = next((i for i, piece in enumerate(pieces) if piece.std == "decisions"), None)
        if at is None:
            at = next((i for i, piece in enumerate(pieces) if piece.std == "notes"), len(pieces))
        pieces[at:at] = added
    order = [chart_at[index] for index in sorted(chart_at)] + missing
    return CheckedMarkdown(_render(pieces), heading_text[:TITLE_CHARS], counts, order)


def _section_range(lines: list[str], key: str) -> tuple[int, int] | None:
    """(heading line, end line) of the standard `##` section `key`, or None."""
    for index, line in enumerate(lines):
        match = _HEADING.match(line)
        if match and len(match.group(1)) == 2:
            standard = standard_section(match.group(2))
            if standard is not None and standard[0] == key:
                end = next((i for i in range(index + 1, len(lines))
                            if (m := _HEADING.match(lines[i])) and len(m.group(1)) == 2), len(lines))
                return index, end
    return None


def _decision_line(number: int, decision: Any) -> str:
    def clean(text: str) -> str:
        return " ".join(text.split()).strip(" .")

    return (f"{number}. **{clean(decision.title)}** — Căn cứ: {clean(decision.basis)}. "
            f"Hành động: {clean(decision.action)}. Chỉ số theo dõi: {clean(decision.kpi)}. "
            f"Ưu tiên: {decision.priority}.")


def ensure_decisions(llm: LLMClient, markdown: str, findings: Sequence[Finding],
                     request: str, currency: str = "") -> tuple[str, int, Usage, str | None]:
    """The text with a decisions section that has at least one list item. When the writer left none, one short
    call asks for the decisions only; each is checked against the numbers of all findings. Returns the text, the
    number of decisions, the usage of the extra call and a warning when that call failed."""
    lines = markdown.split("\n")
    found = _section_range(lines, "decisions")
    if found is not None:
        count = sum(1 for line in lines[found[0] + 1:found[1]] if _LIST_ITEM.match(line))
        if count:
            return markdown, count, Usage(), None
    usable = [finding for finding in findings if finding.usable]
    everything = _union([finding_facts(finding) for finding in usable])
    every_question = f"{request} " + " ".join(finding.question for finding in usable)
    summary_range = _section_range(lines, "summary")
    summary = "\n".join(lines[summary_range[0] + 1:summary_range[1]]).strip() if summary_range else ""
    usage = Usage()
    warning: str | None = None
    items: list[str] = []
    system = prompts.render("report_decisions", findings=with_currency(_findings_block(findings), currency),
                            summary=summary or "(chưa có)")
    try:
        output, usage = llm.complete([{"role": "system", "content": system}, {"role": "user", "content": request}],
                                     DecisionsOutput)
        for decision in output.decisions:
            text = f"{decision.title} {decision.basis} {decision.action} {decision.kpi}"
            if len(items) < MAX_DECISIONS and numbers_supported(text, everything, every_question):
                items.append(_decision_line(len(items) + 1, decision))
    except LLMError as error:
        usage, warning = error.usage, f"Không viết được mục đề xuất quyết định: {error}"
    except Exception as error:  # noqa: BLE001 - e.g. a provider timeout: the section then says so
        warning = f"Không viết được mục đề xuất quyết định: {type(error).__name__}"
    body = items or [NO_DECISIONS]
    if found is not None:
        at = found[1]
        while at > found[0] + 1 and not lines[at - 1].strip():
            at -= 1
        rest = ["", *lines[found[1]:]] if found[1] < len(lines) else []
        merged = [*lines[:at], "", *body, *rest]
    else:
        notes = _section_range(lines, "notes")
        at = notes[0] if notes else len(lines)
        while at > 0 and not lines[at - 1].strip():
            at -= 1
        rest = ["", *lines[notes[0]:]] if notes else []
        merged = [*lines[:at], "", f"## {DECISIONS_HEADING}", "", *body, *rest]
    return "\n".join(merged), len(items), usage, warning


def facts_markdown(findings: Sequence[Finding], request: str, title: str = "") -> CheckedMarkdown:
    """T60b: the report built from the facts alone (the writer could not be called)."""
    usable = {number: finding for number, finding in enumerate(findings, start=1) if finding.usable}
    everything = _union([finding_facts(finding) for finding in usable.values()])
    heading = _title_fallback(title, request, everything, request)[:TITLE_CHARS]
    pieces = [_Piece("h1", f"# {heading}"), _Piece("para", f"Báo cáo trả lời yêu cầu: {request}")]
    for number, finding in usable.items():
        pieces += [_Piece("h2", f"## {finding.question}"),
                   _Piece("chart", f"![{finding.question}](chart://F{number})"),
                   _Piece("para", _fallback_text(finding))]
    pieces += [_Piece("h2", f"## {DECISIONS_HEADING}"), _Piece("para", NO_DECISIONS)]
    notes = _limitations(findings)
    if notes:
        pieces.append(_Piece("h2", "## Lưu ý và giới hạn"))
        pieces += [_Piece("item", f"- {note}") for note in notes]
    counts = {"kept": 0, "replaced": 0, "dropped": 0, "decisions": 0}
    return CheckedMarkdown(_render(pieces), heading, counts, list(usable))


def chart_sections(markdown: str) -> int:
    """The number of `##` sections that hold at least one chart line."""
    count, open_section = 0, False
    for line in markdown.splitlines():
        match = _HEADING.match(line)
        if match and len(match.group(1)) == 2:
            open_section = False
        elif _CHART_LINE.match(line.strip()) and not open_section:
            open_section = True
            count += 1
    return count


def strip_unknown_charts(markdown: str, refs: Sequence[str]) -> str:
    """Drops the chart lines (`![..](chart://F<n>)`) that point to a chart the report does not have."""
    known = set(refs)
    kept = []
    for line in markdown.replace("\r\n", "\n").split("\n"):
        match = _CHART_LINE.match(line.strip())
        if match and f"F{match.group(2)}" not in known:
            continue
        kept.append(line)
    return "\n".join(kept)


def chart_refs(findings: Sequence[Finding], numbers: Sequence[int]) -> list[dict[str, str]]:
    return [{"ref": f"F{number}", "session_id": findings[number - 1].session_id,
             "result_id": findings[number - 1].result_id, "question": findings[number - 1].question}
            for number in numbers]


def markdown_record(checked: CheckedMarkdown, findings: Sequence[Finding], source: str,
                    page: PageContext | None) -> dict[str, Any]:
    """The report as stored in v2 (see T60b section 6)."""
    return {
        "format": "markdown",
        "title": checked.title,
        "markdown": checked.markdown,
        "charts": chart_refs(findings, checked.charts),
        "checked": checked.checked,
        "source": source,
        "edited": False,
        "page": {"title": page.title, "subtitle": page.subtitle} if page is not None and not page.empty else None,
    }


DELTA_CHARS = 40  # pieces of text are sent together up to this many characters ...
DELTA_MS = 150  # ... or this long, so the stream is not one event per token


RESTART_BELOW = 400  # T60f: a draft shorter than this (non-blank characters) is written again from the start


def _visible(text: str) -> int:
    return sum(1 for char in text if not char.isspace())


def _whole(text: str, usage: Usage) -> TextStream:
    stream = TextStream(lambda _usage: iter([text]))
    stream.usage.add(usage)
    return stream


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

    def _open(self, messages: list[dict[str, str]]) -> TextStream:
        stream_text = getattr(self.writer, "stream_text", None)
        if stream_text is not None:
            return stream_text(messages)
        output, usage = self.writer.complete(messages, ReportMarkdown)
        return _whole(output.markdown, usage)

    def run(self, request: str, analyze: Callable[[str], Finding], findings: Sequence[Finding] = (),
            extra: int | None = None, page: PageContext | None = None) -> Iterator[Event]:
        """`extra` new analyses at most (default: the agent's limit); `findings` are results already chosen;
        `page` is what the user wrote on the page the report is for."""
        request = request.strip() or DEFAULT_REQUEST
        chosen = dedupe_findings(findings)
        limit = min(self.max_steps if extra is None else extra, self.max_steps)
        plan, usage = plan_report(self.llm, request, self.schema, self.methods,
                                  [finding.question for finding in chosen], limit, page)
        self.usage.add(usage)
        shown = plan.title if numbers_supported(plan.title, Facts([]), request) else ""  # no number beyond the request
        yield Event(type="report_plan", payload={"title": shown, "questions": plan.questions,
                                                 "chosen": len(chosen)})
        for index, question in enumerate(plan.questions):
            yield Event(type="report_step", payload={"index": index, "question": question, "status": "running"})
            finding = analyze(question)
            chosen = dedupe_findings([*chosen, finding])
            self.steps.append({"question": question, "status": finding.status, "result_id": finding.result_id})
            yield Event(type="report_step", payload={"index": index, "question": question, "status": finding.status,
                                                     "result_id": finding.result_id})
        if not any(finding.usable for finding in chosen):
            self.warning = "Không có phân tích nào cho dữ kiện để viết báo cáo"
            empty = CheckedMarkdown("", _title_fallback(plan.title, request, Facts(), request)[:TITLE_CHARS],
                                    {"kept": 0, "replaced": 0, "dropped": 0, "decisions": 0}, [])
            self.report = markdown_record(empty, chosen, "facts", page)
            yield Event(type="report", payload={"title": empty.title, "sections": 0, "markdown": "",
                                                "checked": empty.checked})
            return
        usable_numbers = [number for number, finding in enumerate(chosen, start=1) if finding.usable]
        yield Event(type="report_writing", payload={"title": shown or request[:TITLE_CHARS],
                                                    "charts": chart_refs(chosen, usable_numbers)})
        currency = getattr(self.schema, "currency", "")
        system = prompts.render("report", findings=with_currency(_findings_block(chosen), currency),
                                page=_page_block(page), methods=_methods(self.methods))
        messages = [{"role": "system", "content": system}, {"role": "user", "content": request}]
        draft: list[str] = []
        failure: str | None = None
        for attempt in range(2):
            draft = []
            failure = None
            pending, flushed = "", time.monotonic()
            fence = FenceFilter()
            try:
                stream = self._open(messages)
                for piece in stream:
                    draft.append(piece)
                    pending += fence.feed(piece)
                    now = time.monotonic()
                    if pending and (len(pending) >= DELTA_CHARS or (now - flushed) * 1000 >= DELTA_MS):
                        yield Event(type="report_delta", payload={"text": pending})
                        pending, flushed = "", now
                self.usage.add(stream.usage)
            except LLMError as error:
                self.usage.add(error.usage)
                failure = f"Không viết được báo cáo, hiển thị dữ kiện: {error}"
            except Exception as error:  # noqa: BLE001 - e.g. a provider timeout: the facts still make a report
                failure = f"Không viết được báo cáo, hiển thị dữ kiện: {type(error).__name__}"
            if failure is not None and attempt == 0 and _visible("".join(draft)) < RESTART_BELOW:
                yield Event(type="report_reset", payload={})  # T60f: a short draft is dropped and written once more
                continue
            pending += fence.finish()
            if pending:  # what was typed so far still reaches the reader, even when the text then fails
                yield Event(type="report_delta", payload={"text": pending})
            break
        text = "".join(draft)
        if failure is None and not text.strip():
            failure = "Không viết được báo cáo, hiển thị dữ kiện: mô hình trả về bài rỗng"
        if failure is not None:
            self.warning = failure
            checked = facts_markdown(chosen, request, plan.title)
            source = "facts"
        else:
            checked = check_markdown(text, chosen, request, plan.title)
            final, count, usage, warning = ensure_decisions(self.writer, checked.markdown, chosen, request,
                                                            currency)
            self.usage.add(usage)
            self.warning = warning
            checked = CheckedMarkdown(final, checked.title, {**checked.checked, "decisions": count}, checked.charts)
            source = "llm"
        self.report = markdown_record(checked, chosen, source, page)
        yield Event(type="report", payload={"title": checked.title, "sections": chart_sections(checked.markdown),
                                            "markdown": checked.markdown, "checked": checked.checked})
