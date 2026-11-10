"""Planner stage: decide scope and describe the intended analysis."""
from __future__ import annotations

from viqa import prompts
from viqa.contracts import AnalysisPlan, PlannerOutput, SchemaContext, Usage
from viqa.llm import LLMClient


def plan_question(
    llm: LLMClient, question: str, schema: SchemaContext,
) -> tuple[AnalysisPlan, Usage]:
    system = prompts.render("planner", schema=schema.to_prompt())
    output, usage = llm.complete(
        [{"role": "system", "content": system}, {"role": "user", "content": question}],
        PlannerOutput,
    )
    allowed = schema.table_names()
    values = output.model_dump()
    values["tables"] = [name for name in output.tables if name in allowed]
    return AnalysisPlan.model_validate(values), usage
