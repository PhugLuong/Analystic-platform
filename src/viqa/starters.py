"""Starter questions for a workspace (T17d): one LLM call, cached by the hash of the schema prompt."""
from __future__ import annotations

import hashlib

from viqa import prompts
from viqa.contracts import SchemaContext, StartersOutput, Usage
from viqa.llm import LLMClient

MAX_STARTERS = 6


def schema_sha(schema: SchemaContext) -> str:
    """Changes whenever tables, descriptions or conventions change, so cached starters are regenerated."""
    return hashlib.sha256(schema.to_prompt().encode("utf-8")).hexdigest()


def suggest_starters(llm: LLMClient, schema: SchemaContext) -> tuple[list[str], Usage]:
    system = prompts.render("starters", schema=schema.model_copy(update={"knowledge": []}).to_prompt())
    output, usage = llm.complete(
        [{"role": "system", "content": system},
         {"role": "user", "content": "Gợi ý câu hỏi khởi đầu cho dữ liệu này."}],
        StartersOutput,
    )
    seen: set[str] = set()
    questions: list[str] = []
    for text in output.questions:
        question = text.strip()
        if question and question.casefold() not in seen:
            seen.add(question.casefold())
            questions.append(question)
    return questions[:MAX_STARTERS], usage
