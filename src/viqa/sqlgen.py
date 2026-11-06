"""Stage 3: generate one SELECT. Baseline prompt; the planner-aware version is task T04."""
from __future__ import annotations

from viqa import prompts
from viqa.contracts import AnalysisPlan, SchemaContext, SQLCandidate, Usage
from viqa.llm import LLMClient


def generate_sql(llm: LLMClient, question: str, schema: SchemaContext,
                 plan: AnalysisPlan | None = None) -> tuple[SQLCandidate, Usage]:
    system = prompts.render("sql", schema=schema.to_prompt())
    user = question if plan is None else f"{question}\n\nKế hoạch phân tích:\n{plan.model_dump_json(indent=2)}"
    return llm.complete([{"role": "system", "content": system}, {"role": "user", "content": user}], SQLCandidate)
