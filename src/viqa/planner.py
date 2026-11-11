"""Planner stage: decide scope and describe the intended analysis."""
from __future__ import annotations

from viqa import prompts
from viqa.contracts import AnalysisPlan, FollowUp, PlannerOutput, SchemaContext, Usage
from viqa.followup import prepend_follow_up
from viqa.llm import LLMClient


def plan_question(
    llm: LLMClient, question: str, schema: SchemaContext, follow_up: FollowUp | None = None,
) -> tuple[AnalysisPlan, Usage]:
    system = prompts.render("planner", schema=schema.to_prompt())
    output, usage = llm.complete(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": prepend_follow_up(question, follow_up)},
        ],
        PlannerOutput,
    )
    allowed = schema.table_names()
    values = output.model_dump()
    values["tables"] = [name for name in output.tables if name in allowed]
    return AnalysisPlan.model_validate(values), usage
