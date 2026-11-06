"""Stage 5: self-correction. Feeds the failed SQL and the DuckDB error back to the model."""
from __future__ import annotations

from viqa import prompts
from viqa.contracts import SchemaContext, SQLCandidate, Usage
from viqa.llm import LLMClient


def repair_sql(llm: LLMClient, question: str, schema: SchemaContext, sql: str,
               error: str) -> tuple[SQLCandidate, Usage]:
    content = prompts.render("repair", schema=schema.to_prompt(), question=question, sql=sql, error=error[:2000])
    return llm.complete([{"role": "user", "content": content}], SQLCandidate)
