"""Data contracts shared by every pipeline stage.

Rule: new fields must have defaults so older producers keep working.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ColumnInfo(BaseModel):
    name: str
    dtype: str
    samples: list[Any] = Field(default_factory=list)
    # T37b: (min, max) ISO strings for DATE/TIMESTAMP columns; those columns carry no samples.
    value_range: tuple[str, str] | None = None
    description_vi: str = ""
    # T62: the role of the column measured from the data (running number, unit price); "" = nothing to say.
    role_vi: str = ""


class TableInfo(BaseModel):
    name: str
    columns: list[ColumnInfo]
    row_count: int = 0
    primary_key: list[str] = Field(default_factory=list)
    description_vi: str = ""
    # T62: a key found in the data, filled only when `primary_key` is empty; never copied into `primary_key`.
    inferred_key: list[str] = Field(default_factory=list)
    notes_vi: list[str] = Field(default_factory=list)


class ForeignKey(BaseModel):
    table: str
    column: str
    ref_table: str
    ref_column: str
    # T29a: composite foreign key; both lists full, `column`/`ref_column` keep the first column. Empty = single column.
    columns: list[str] = Field(default_factory=list)
    ref_columns: list[str] = Field(default_factory=list)


def partition_groups(tables: list[TableInfo]) -> list[list[str]]:
    """T29c: groups of >= 2 tables with the same column names in the same order (>= 3 columns): parts of one dataset."""
    by_shape: dict[tuple[str, ...], list[str]] = {}
    for table in tables:
        shape = tuple(column.name.lower() for column in table.columns)
        if len(shape) >= 3:
            by_shape.setdefault(shape, []).append(table.name)
    return sorted(sorted(names) for names in by_shape.values() if len(names) >= 2)


class SchemaContext(BaseModel):
    tables: list[TableInfo]
    foreign_keys: list[ForeignKey] = Field(default_factory=list)
    conventions: list[str] = Field(default_factory=list)
    # Domain knowledge retrieved for the current question (tier A, task T09); empty = section omitted.
    knowledge: list[str] = Field(default_factory=list)
    # T67: the workspace's money unit ("BRL"); shown to the insight writer only, never printed by `to_prompt`.
    currency: str = ""

    def table_names(self) -> set[str]:
        return {t.name for t in self.tables}

    def to_prompt(self) -> str:
        """Compact, deterministic text form for LLM prompts."""
        lines: list[str] = []
        for t in self.tables:
            head = f"Bảng {t.name} ({t.row_count} dòng)"
            if t.inferred_key:
                head += f", mỗi dòng là một ({', '.join(t.inferred_key)}) không trùng (dò từ dữ liệu)"
            if t.primary_key:
                head += f", khóa chính: {', '.join(t.primary_key)}"
            if t.description_vi:
                head += f" — {t.description_vi}"
            lines.append(head)
            for c in t.columns:
                line = f"  - {c.name} {c.dtype}"
                if c.description_vi:
                    line += f": {c.description_vi}"
                if c.role_vi:
                    line += f" [{c.role_vi}]"
                if c.value_range:
                    line += f" | từ {c.value_range[0]} đến {c.value_range[1]}"
                elif c.samples:
                    line += f" | ví dụ: {', '.join(repr(s) for s in c.samples)}"
                lines.append(line)
            for note in t.notes_vi:
                lines.append(f"  * {note}")
        for group in partition_groups(self.tables):
            lines.append(
                f"Các bảng cùng cấu trúc (các phần của cùng một dữ liệu): {', '.join(group)}. "
                "Câu hỏi về toàn bộ dữ liệu thì gộp bằng UNION ALL các bảng này trước rồi mới nối hoặc lọc; "
                "chỉ nối trực tiếp các bảng này với nhau khi câu hỏi so sánh hoặc tìm điểm chung giữa các phần."
            )
        if self.foreign_keys:
            lines.append("Khóa ngoại:")
            for fk in self.foreign_keys:
                if fk.columns and len(fk.columns) == len(fk.ref_columns):
                    own = ", ".join(fk.columns)
                    ref = ", ".join(fk.ref_columns)
                    joined = " AND ".join(
                        f"{fk.table}.{a} = {fk.ref_table}.{b}" for a, b in zip(fk.columns, fk.ref_columns, strict=True)
                    )
                    lines.append(f"  - {fk.table}.({own}) -> {fk.ref_table}.({ref}); nối phải đủ: {joined}")
                else:
                    lines.append(f"  - {fk.table}.{fk.column} -> {fk.ref_table}.{fk.ref_column}")
        if self.conventions:
            lines.append("Quy ước nghiệp vụ (bắt buộc, trừ khi câu hỏi nói rõ khác):")
            for index, convention in enumerate(self.conventions, start=1):
                lines.append(f"  {index}. {convention}")
        if self.knowledge:
            lines.append(
                "Tri thức nghiệp vụ chung (chỉ để tham khảo định nghĩa; chỉ áp dụng khi dữ liệu có cột tương ứng; "
                "không tự thêm điều kiện lọc mà câu hỏi không nêu; "
                "nếu mâu thuẫn thì quy ước nghiệp vụ ở trên được ưu tiên):"
            )
            for item in self.knowledge:
                lines.append(f"  - {item}")
        return "\n".join(lines)


QuestionType = Literal["describe", "analyze", "report", "out_of_scope"]
# T18c: the planner may also ask back; only the interactive API turns this on, the benchmark keeps QuestionType.
ClarifyQuestionType = Literal["describe", "analyze", "report", "out_of_scope", "clarify"]
AnswerShape = Literal["single_value", "list", "ranking", "trend", "comparison", "other"]
# Fields the planner adds for routing only (T21a); kept out of the SQL prompt so analysis prompts stay unchanged.
ROUTING_FIELDS = frozenset({"question_type", "suggestions"})


class AnalysisPlan(BaseModel):
    # Derived from question_type by the planner stage (T21a); kept so benchmark records and old sessions still read.
    in_scope: bool = True
    question_type: ClarifyQuestionType = "analyze"
    scope_reason: str = ""
    intent: str = ""
    tables: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    dimensions: list[str] = Field(default_factory=list)
    filters: list[str] = Field(default_factory=list)
    answer_shape: AnswerShape = "other"
    suggestions: list[str] = Field(default_factory=list)
    notes: str = ""


class PlannerOutput(BaseModel):
    question_type: QuestionType
    scope_reason: str
    intent: str
    tables: list[str]
    metrics: list[str]
    dimensions: list[str]
    filters: list[str]
    answer_shape: AnswerShape
    suggestions: list[str]


class ClarifyPlannerOutput(PlannerOutput):
    """T18c: PlannerOutput whose question_type also accepts "clarify" (used only when the switch is on)."""
    question_type: ClarifyQuestionType  # type: ignore[assignment]


class InsightOutput(BaseModel):
    insight: str
    next_questions: list[str]


class InsightOutputV2(BaseModel):
    """T53b: an analyst's answer in parts; the old `InsightOutput` stays for the old prompt."""
    ket_luan: str
    phat_hien: list[str]
    luu_y: str
    gia_thuyet: str
    next_questions: list[str]


class ReportPlanOutput(BaseModel):
    """Storytelling report plan (T18a): a title and the analyses to run, overview first."""
    title: str
    questions: list[str]


class ReportSectionOutput(BaseModel):
    finding: int  # 1-based number of the finding this section tells
    heading: str
    text: str


class ReportOutput(BaseModel):
    title: str
    summary: list[str]
    context: str
    sections: list[ReportSectionOutput]
    checks: list[str]
    recommendations: list[str]
    limitations: list[str]


class ReportMarkdown(BaseModel):
    """T60b: the report as one Markdown text, for a writer that cannot stream."""
    markdown: str


class Decision(BaseModel):
    title: str
    basis: str
    action: str
    kpi: str
    priority: Literal["Cao", "Trung bình", "Thấp"]


class DecisionsOutput(BaseModel):
    decisions: list[Decision]


PAGE_NOTE_CHARS = 500
PAGE_NOTES = 10


class PageContext(BaseModel):
    """T60b: what the user wrote on the Overview page; read for wording only, never a source of numbers."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(default="", max_length=200)
    subtitle: str = Field(default="", max_length=500)
    notes: list[Annotated[str, Field(max_length=PAGE_NOTE_CHARS)]] = Field(default_factory=list, max_length=PAGE_NOTES)

    @model_validator(mode="after")
    def drop_empty_notes(self) -> PageContext:
        self.notes = [note for note in self.notes if note.strip()]
        return self

    @property
    def empty(self) -> bool:
        return not (self.title or self.subtitle or self.notes)


ChartKind = Literal[
    "barV", "barH", "stackedBar", "groupedBar", "line", "area", "scatter", "pie", "heatmap", "histogram", "boxplot",
    "kpi", "table",
]


class ChartChannelOut(BaseModel):
    channel: Literal["x", "y", "color", "size"]
    field: str
    aggregate: Literal["none", "sum", "mean", "count", "min", "max"]


class ChartEditOutput(BaseModel):
    """Chart edited by an instruction (T17d). Channels are a list so strict JSON schemas work on every provider."""
    chart_kind: ChartKind
    channels: list[ChartChannelOut]
    explanation: str


class ExplainOutput(BaseModel):
    summary: str
    steps: list[str]


class StartersOutput(BaseModel):
    questions: list[str]


class SQLCandidate(BaseModel):
    sql: str
    rationale: str = ""


class ColumnRef(BaseModel):
    name: str
    dtype: str


class FollowUp(BaseModel):
    result_id: str
    question: str
    sql: str
    columns: list[ColumnRef]


class SafetyVerdict(BaseModel):
    ok: bool
    reason: str = ""
    # True for mistakes the model can fix (unparseable SQL, unknown table, several statements).
    # Writes, forbidden functions and other schemas stay final and never enter the repair loop.
    repairable: bool = False


class ExecutionResult(BaseModel):
    columns: list[str] = Field(default_factory=list)
    column_types: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    error: str | None = None
    elapsed_ms: float = 0.0


class Attempt(BaseModel):
    sql: str
    stage: Literal["initial", "repair"]
    error: str | None = None
    safety_rejected: bool = False
    shape_rejected: bool = False
    lint_rejected: bool = False


class Usage(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    llm_ms: float = 0.0

    def add(self, other: Usage) -> None:
        self.calls += other.calls
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.llm_ms += other.llm_ms


class ColumnProfile(BaseModel):
    name: str
    duckdb_type: str
    kind: str
    meaning: str = ""
    meaning_source: Literal["workspace", "general", "none"] = "none"
    is_key: bool = False
    null_count: int = 0
    null_pct: float = 0.0
    distinct_count: int = 0
    min: str | None = None
    max: str | None = None
    mean: float | None = None
    outlier_count: int | None = None
    outlier_bounds: list[float] | None = None
    outliers_below: int = 0
    outliers_above: int = 0
    top_values: list[str] = Field(default_factory=list)


class TableProfile(BaseModel):
    name: str
    description: str = ""
    row_count: int = 0
    primary_key: list[str] = Field(default_factory=list)
    duplicate_rows: int = 0
    duplicate_keys: int = 0
    columns: list[ColumnProfile] = Field(default_factory=list)


class DataDocument(BaseModel):
    """Data description document (T21a): every number comes from DuckDB, none from the model."""
    summary: list[str] = Field(default_factory=list)
    tables: list[TableProfile] = Field(default_factory=list)
    relations: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    conventions: list[str] = Field(default_factory=list)


class Answer(BaseModel):
    question: str
    parent_id: str | None = None
    plan: AnalysisPlan | None = None
    sql: str | None = None
    result: ExecutionResult | None = None
    attempts: list[Attempt] = Field(default_factory=list)
    stats: dict[str, Any] = Field(default_factory=dict)
    insight: str = ""
    insight_source: str = ""  # "llm", "llm_retry", "llm_list" (T56h) or "facts"
    insight_parts: dict[str, Any] | None = None  # T53b: ket_luan, phat_hien, luu_y, gia_thuyet
    insight_dropped: int = 0  # T53b: sentences removed by the number check
    insight_drops: list[dict[str, str]] = Field(default_factory=list)  # T58c: {part, reason, text} per dropped sentence
    insight_fallback_reason: str = ""  # T56h: why the facts-only text was used (number_mismatch, wrong_anchor, ...)
    insight_chart_kind: str = ""  # T56b: the kind of chart the V3 insight was written for ("" for V0 and V2)
    insight_warnings: list[str] = Field(default_factory=list)  # T56b: V3 findings that name no visible element
    insight_anchor: dict[str, int] = Field(default_factory=dict)  # T56b: written, kept, anchored, wrong findings
    next_questions: list[str] = Field(default_factory=list)
    facts: list[str] = Field(default_factory=list)
    chart_spec: dict[str, Any] | None = None
    rag_answer: str | None = None
    document: DataDocument | None = None
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)
    knowledge_used: list[str] = Field(default_factory=list)
    knowledge_ids: list[str] = Field(default_factory=list)
    knowledge_top: list[str] = Field(default_factory=list)  # T26g: up to 3 most relevant ids, for display only
    exemplar_ids: list[str] = Field(default_factory=list)  # T23b: few-shot examples shown to the SQL stage
    usage: Usage = Field(default_factory=Usage)
    timings_ms: dict[str, float] = Field(default_factory=dict)


EventType = Literal[
    "schema", "knowledge", "plan", "document", "sql", "repair", "result", "stats", "insight", "chart", "rag", "error",
    "done", "report_plan", "report_step", "report", "report_writing", "report_delta", "report_reset",
]


class Event(BaseModel):
    type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)
