"""Tier B knowledge inferred for an uploaded workspace (task T22, decision D12).

After an upload the model reads the schema, sample values and the matching tier-A domain items,
then proposes Vietnamese descriptions for tables and columns, the business concept a column maps
to, and a few business rules. Proposals are stored next to the workspace and only reach the
manifest once the user accepts them; fields the user already edited are never proposed.
"""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from viqa import prompts
from viqa.contracts import SchemaContext, TableInfo, Usage
from viqa.knowledge import KnowledgeStore, domain_context
from viqa.llm import LLMClient

MAX_DESCRIPTION = 200
MAX_CONVENTIONS = 5
MAX_CONVENTION = 300
KNOWLEDGE_K = 8
MAX_COLUMNS_PER_CALL = 40
# Per-call budget for inference: a 40-column answer is about 2.5k tokens (the default answer budget is 1.2k).
INFER_MAX_OUTPUT_TOKENS = 4096
INFER_TIMEOUT_S = 180.0


class TableNote(BaseModel):
    table: str
    description_vi: str


class ColumnNote(BaseModel):
    table: str
    column: str
    description_vi: str
    concept: str = ""


class ConventionNote(BaseModel):
    text: str
    reason: str = ""


class InferredNotes(BaseModel):
    """Cleaned proposals stored next to the workspace (flat: one entry per table, column, rule)."""

    tables: list[TableNote] = Field(default_factory=list)
    columns: list[ColumnNote] = Field(default_factory=list)
    conventions: list[ConventionNote] = Field(default_factory=list)


class ColumnProposal(BaseModel):
    column: str
    description_vi: str
    concept: str


class TableProposal(BaseModel):
    table: str
    description_vi: str
    columns: list[ColumnProposal]


class InferOutput(BaseModel):
    """What the model must return. Every field is required and columns sit inside their table:
    with optional flat lists Gemini answered with table descriptions only (checked 11/11)."""

    tables: list[TableProposal]
    conventions: list[ConventionNote]

    def flatten(self) -> InferredNotes:
        return InferredNotes(
            tables=[TableNote(table=t.table, description_vi=t.description_vi) for t in self.tables],
            columns=[ColumnNote(table=t.table, column=c.column, description_vi=c.description_vi, concept=c.concept)
                     for t in self.tables for c in t.columns],
            conventions=list(self.conventions),
        )


def _clip(text: str, limit: int) -> str:
    value = re.sub(r"\s+", " ", text).strip()
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def knowledge_query(schema: SchemaContext) -> str:
    """Retrieval query for tier A: every table and column name, with underscores split into words."""
    names = [t.name for t in schema.tables] + [c.name for t in schema.tables for c in t.columns]
    return " ".join(name.replace("_", " ") for name in names)


def build_messages(schema: SchemaContext, knowledge: list[str]) -> list[dict[str, str]]:
    system = prompts.render("infer", max_description=str(MAX_DESCRIPTION), max_conventions=str(MAX_CONVENTIONS))
    parts = [f"Lược đồ dữ liệu:\n{schema.model_copy(update={'conventions': [], 'knowledge': []}).to_prompt()}"]
    if knowledge:
        parts.append("Tri thức nghiệp vụ chung có thể liên quan:\n" + "\n".join(f"- {line}" for line in knowledge))
    return [{"role": "system", "content": system}, {"role": "user", "content": "\n\n".join(parts)}]


def clean_notes(
    notes: InferredNotes, schema: SchemaContext, edited: dict[str, list[str]] | None = None,
) -> InferredNotes:
    """Keep only proposals that name real tables/columns the user has not edited; dedupe and clip."""
    edited = edited or {}
    edited_tables = set(edited.get("tables", []))
    edited_columns = set(edited.get("columns", []))
    columns_by_table = {t.name: {c.name for c in t.columns} for t in schema.tables}
    tables: list[TableNote] = []
    seen_tables: set[str] = set()
    for note in notes.tables:
        description = _clip(note.description_vi, MAX_DESCRIPTION)
        if note.table in columns_by_table and note.table not in edited_tables and note.table not in seen_tables \
                and description:
            tables.append(TableNote(table=note.table, description_vi=description))
            seen_tables.add(note.table)
    columns: list[ColumnNote] = []
    seen_columns: set[str] = set()
    for note in notes.columns:
        key = f"{note.table}.{note.column}"
        description = _clip(note.description_vi, MAX_DESCRIPTION)
        if note.column in columns_by_table.get(note.table, set()) and key not in edited_columns \
                and key not in seen_columns and description:
            columns.append(ColumnNote(table=note.table, column=note.column, description_vi=description,
                                      concept=_clip(note.concept, 60)))
            seen_columns.add(key)
    conventions: list[ConventionNote] = []
    for note in notes.conventions:
        text = _clip(note.text, MAX_CONVENTION)
        if text and text not in {c.text for c in conventions} and len(conventions) < MAX_CONVENTIONS:
            conventions.append(ConventionNote(text=text, reason=_clip(note.reason, MAX_CONVENTION)))
    return InferredNotes(tables=tables, columns=columns, conventions=conventions)


def chunk_tables(schema: SchemaContext, max_columns: int = MAX_COLUMNS_PER_CALL) -> list[SchemaContext]:
    """Split the schema into groups of whole tables with at most `max_columns` columns each.

    A wide schema in one call overflows the output budget (BIRD superstore: 6 tables, 50 columns, the
    JSON was cut off, checked 11/11). Foreign keys stay in every group so the model still sees joins.
    """
    groups: list[list[TableInfo]] = [[]]
    count = 0
    for table in schema.tables:
        if groups[-1] and count + len(table.columns) > max_columns:
            groups.append([])
            count = 0
        groups[-1].append(table)
        count += len(table.columns)
    return [schema.model_copy(update={"tables": tables}) for tables in groups if tables]


def infer_notes(llm: LLMClient, schema: SchemaContext, store: KnowledgeStore | None = None,
                edited: dict[str, list[str]] | None = None) -> tuple[InferredNotes, Usage]:
    """One LLM call per table group: schema + samples + matching tier-A items -> cleaned proposals."""
    knowledge = [item.prompt_line() for item in domain_context(store, knowledge_query(schema), KNOWLEDGE_K)] \
        if store is not None else []
    usage = Usage()
    merged = InferredNotes()
    for part in chunk_tables(schema):
        raw, part_usage = llm.complete(build_messages(part, knowledge), InferOutput)
        usage.add(part_usage)
        flat = raw.flatten()
        merged.tables.extend(flat.tables)
        merged.columns.extend(flat.columns)
        merged.conventions.extend(flat.conventions)
    return clean_notes(merged, schema, edited), usage


_WORDS = {"ma": "Mã", "id": "mã", "ten": "Tên", "ngay": "Ngày", "so": "Số", "gia": "Giá", "tong": "Tổng"}


def heuristic_notes(schema: SchemaContext, edited: dict[str, list[str]] | None = None) -> InferredNotes:
    """Deterministic proposals for the development (fake LLM) mode: names turned into readable words."""
    def readable(name: str) -> str:
        words = [w for w in re.split(r"[_\s]+", name) if w]
        text = " ".join(_WORDS.get(w.lower(), w) for w in words) or name
        return text[0].upper() + text[1:]

    notes = InferredNotes(
        tables=[TableNote(table=t.name, description_vi=f"Bảng {readable(t.name).lower()}") for t in schema.tables],
        columns=[ColumnNote(table=t.name, column=c.name, description_vi=readable(c.name))
                 for t in schema.tables for c in t.columns],
    )
    return clean_notes(notes, schema, edited)


def apply_selection(notes: InferredNotes, accept: dict[str, Any]) -> dict[str, Any]:
    """Turn accepted proposals into the `update_notes` payload. A concept is kept in the description."""
    tables = set(accept.get("tables", []))
    columns = set(accept.get("columns", []))
    conventions = set(accept.get("conventions", []))
    payload: dict[str, Any] = {"tables": {}}
    for note in notes.tables:
        if note.table in tables:
            payload["tables"].setdefault(note.table, {})["description_vi"] = note.description_vi
    for note in notes.columns:
        if f"{note.table}.{note.column}" in columns:
            description = note.description_vi
            if note.concept and note.concept.casefold() not in description.casefold():
                description = _clip(f"{description} (khái niệm: {note.concept})", 500)
            payload["tables"].setdefault(note.table, {}).setdefault("columns", {})[note.column] = description
    chosen = [note.text for index, note in enumerate(notes.conventions) if index in conventions]
    if chosen:
        payload["conventions_vi"] = chosen
    return payload
