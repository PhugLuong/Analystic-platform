"""Explain a result's SQL in plain Vietnamese (T17d), using only the tables the query reads."""
from __future__ import annotations

import re
from collections.abc import Iterable

from viqa import prompts
from viqa.contracts import ExplainOutput, SchemaContext, Usage
from viqa.llm import LLMClient

MAX_STEPS = 6
_NUMBERING = re.compile(r"^\s*(?:bước\s*)?\d+\s*[.):-]\s*", re.IGNORECASE)  # the client numbers the steps


def explain_sql(
    llm: LLMClient, question: str, sql: str, schema: SchemaContext, tables: Iterable[str] = (),
) -> tuple[ExplainOutput, Usage]:
    wanted = set(tables)
    subset = schema.model_copy(update={
        "tables": [table for table in schema.tables if not wanted or table.name in wanted],
        "foreign_keys": [fk for fk in schema.foreign_keys
                         if not wanted or (fk.table in wanted and fk.ref_table in wanted)],
        "knowledge": [],
    })
    system = prompts.render("explain", schema=subset.to_prompt())
    output, usage = llm.complete(
        [{"role": "system", "content": system},
         {"role": "user", "content": f"Câu hỏi: {question}\n\nSQL:\n{sql}"}],
        ExplainOutput,
    )
    steps = [_NUMBERING.sub("", step).strip() for step in output.steps if step.strip()][:MAX_STEPS]
    return ExplainOutput(summary=output.summary.strip(), steps=steps), usage
