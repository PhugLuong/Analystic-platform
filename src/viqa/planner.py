"""Planner stage: classify the question (T21a), decide scope and describe the intended analysis."""
from __future__ import annotations

from viqa import prompts
from viqa.contracts import AnalysisPlan, ClarifyPlannerOutput, FollowUp, PlannerOutput, SchemaContext, Usage
from viqa.followup import prepend_follow_up
from viqa.llm import LLMClient

MAX_SUGGESTIONS = 3
MAX_CLARIFY_CHOICES = 4
_PROMPT_TAIL = "Trả về JSON đúng lược đồ."


def planner_prompt(schema: SchemaContext, allow_clarify: bool = False) -> str:
    system = prompts.render("planner", schema=schema.to_prompt())
    if not allow_clarify:
        return system
    head, tail, rest = system.rpartition(_PROMPT_TAIL)
    return head + prompts.load("planner_clarify").rstrip("\n") + "\n\n" + tail + rest


def plan_question(
    llm: LLMClient, question: str, schema: SchemaContext, follow_up: FollowUp | None = None,
    allow_clarify: bool = False,
) -> tuple[AnalysisPlan, Usage]:
    system = planner_prompt(schema, allow_clarify)
    output, usage = llm.complete(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": prepend_follow_up(question, follow_up)},
        ],
        ClarifyPlannerOutput if allow_clarify else PlannerOutput,
    )
    return to_plan(output, schema), usage


def to_plan(output: PlannerOutput | ClarifyPlannerOutput, schema: SchemaContext) -> AnalysisPlan:
    allowed = schema.table_names()
    values = output.model_dump()
    values["tables"] = [name for name in output.tables if name in allowed]
    values["in_scope"] = output.question_type != "out_of_scope"
    # Suggestions answer a refusal only; an in-scope answer never carries them (but a clarifying question's choices).
    values["suggestions"] = (
        [text.strip() for text in output.suggestions if text.strip()][:MAX_SUGGESTIONS]
        if output.question_type == "out_of_scope"
        else []
    )
    if output.question_type == "clarify":
        choices = list(dict.fromkeys(text.strip() for text in output.suggestions if text.strip()))[:MAX_CLARIFY_CHOICES]
        if len(choices) >= 2:
            values["suggestions"] = choices
        else:  # one reading is no choice: answer the question as asked
            values.update(question_type="analyze", scope_reason="", suggestions=[])
    return AnalysisPlan.model_validate(values)
