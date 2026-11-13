"""Stage 3: generate one SELECT. Baseline prompt; the planner-aware version is task T04."""
from __future__ import annotations

from viqa import prompts
from viqa.contracts import ROUTING_FIELDS, AnalysisPlan, FollowUp, SchemaContext, SQLCandidate, Usage
from viqa.followup import prepend_follow_up
from viqa.llm import LLMClient


def generate_sql(llm: LLMClient, question: str, schema: SchemaContext,
                 plan: AnalysisPlan | None = None,
                 follow_up: FollowUp | None = None, examples: str = "") -> tuple[SQLCandidate, Usage]:
    system = prompts.render("sql", schema=schema.to_prompt(), examples=examples)
    user = question if plan is None else (
        f"{question}\n\nKế hoạch phân tích:\n{plan.model_dump_json(indent=2, exclude=set(ROUTING_FIELDS))}"
    )
    return llm.complete(
        [{"role": "system", "content": system}, {"role": "user", "content": prepend_follow_up(user, follow_up)}],
        SQLCandidate,
    )
