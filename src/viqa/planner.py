"""Planner stage: classify the question (T21a), decide scope and describe the intended analysis."""
from __future__ import annotations

from viqa import prompts
from viqa.contracts import AnalysisPlan, FollowUp, PlannerOutput, SchemaContext, Usage
from viqa.followup import prepend_follow_up
from viqa.llm import LLMClient

MAX_SUGGESTIONS = 3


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
    return to_plan(output, schema), usage


def to_plan(output: PlannerOutput, schema: SchemaContext) -> AnalysisPlan:
    allowed = schema.table_names()
    values = output.model_dump()
    values["tables"] = [name for name in output.tables if name in allowed]
    values["in_scope"] = output.question_type != "out_of_scope"
    # Suggestions answer a refusal only; an in-scope answer never carries them.
    values["suggestions"] = (
        [text.strip() for text in output.suggestions if text.strip()][:MAX_SUGGESTIONS]
        if output.question_type == "out_of_scope"
        else []
    )
    return AnalysisPlan.model_validate(values)
