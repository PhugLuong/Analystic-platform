"""Data contracts shared by every pipeline stage.

Rule: new fields must have defaults so older producers keep working.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ColumnInfo(BaseModel):
    name: str
    dtype: str
    samples: list[Any] = Field(default_factory=list)
    description_vi: str = ""


class TableInfo(BaseModel):
    name: str
    columns: list[ColumnInfo]
    row_count: int = 0
    primary_key: list[str] = Field(default_factory=list)
    description_vi: str = ""


class ForeignKey(BaseModel):
    table: str
    column: str
    ref_table: str
    ref_column: str


class SchemaContext(BaseModel):
    tables: list[TableInfo]
    foreign_keys: list[ForeignKey] = Field(default_factory=list)
    conventions: list[str] = Field(default_factory=list)
    # Domain knowledge retrieved for the current question (tier A, task T09); empty = section omitted.
    knowledge: list[str] = Field(default_factory=list)

    def table_names(self) -> set[str]:
        return {t.name for t in self.tables}

    def to_prompt(self) -> str:
        """Compact, deterministic text form for LLM prompts."""
        lines: list[str] = []
        for t in self.tables:
            head = f"Bảng {t.name} ({t.row_count} dòng)"
            if t.primary_key:
                head += f", khóa chính: {', '.join(t.primary_key)}"
            if t.description_vi:
                head += f" — {t.description_vi}"
            lines.append(head)
            for c in t.columns:
                line = f"  - {c.name} {c.dtype}"
                if c.description_vi:
                    line += f": {c.description_vi}"
                if c.samples:
                    line += f" | ví dụ: {', '.join(repr(s) for s in c.samples)}"
                lines.append(line)
        if self.foreign_keys:
            lines.append("Khóa ngoại:")
            for fk in self.foreign_keys:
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


class AnalysisPlan(BaseModel):
    in_scope: bool = True
    scope_reason: str = ""
    intent: str = ""
    tables: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    dimensions: list[str] = Field(default_factory=list)
    filters: list[str] = Field(default_factory=list)
    answer_shape: Literal["single_value", "list", "ranking", "trend", "comparison", "other"] = "other"
    notes: str = ""


class PlannerOutput(BaseModel):
    in_scope: bool
    scope_reason: str
    intent: str
    tables: list[str]
    metrics: list[str]
    dimensions: list[str]
    filters: list[str]
    answer_shape: Literal["single_value", "list", "ranking", "trend", "comparison", "other"]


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


class Answer(BaseModel):
    question: str
    parent_id: str | None = None
    plan: AnalysisPlan | None = None
    sql: str | None = None
    result: ExecutionResult | None = None
    attempts: list[Attempt] = Field(default_factory=list)
    stats: dict[str, Any] = Field(default_factory=dict)
    insight: str = ""
    chart_spec: dict[str, Any] | None = None
    rag_answer: str | None = None
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)
    knowledge_used: list[str] = Field(default_factory=list)
    knowledge_ids: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    timings_ms: dict[str, float] = Field(default_factory=dict)


EventType = Literal[
    "schema", "knowledge", "plan", "sql", "repair", "result", "stats", "insight", "chart", "rag", "error", "done",
]


class Event(BaseModel):
    type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)
