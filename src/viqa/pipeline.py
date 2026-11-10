"""Orchestrates the stages and streams Events. Stages not built yet are listed in planning/ROADMAP.md."""
from __future__ import annotations

import time
from collections.abc import Iterator

from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import Answer, Attempt, Event
from viqa.executor import execute
from viqa.knowledge import KnowledgeStore, domain_context
from viqa.llm import LLMClient, LLMError
from viqa.planner import plan_question
from viqa.repair import repair_sql
from viqa.safety import check_read_only
from viqa.sqlgen import generate_sql


class Pipeline:
    def __init__(
        self,
        catalog: Catalog,
        llm: LLMClient,
        settings: Settings | None = None,
        knowledge: KnowledgeStore | None = None,
    ):
        self.catalog = catalog
        self.llm = llm
        self.settings = settings or Settings()
        # Tier-A domain knowledge is used only when a store is given and the switch is on,
        # so callers without a store (and VIQA_KNOWLEDGE=0) keep the exact pre-T09 prompts.
        self.knowledge = knowledge if self.settings.knowledge else None

    def run(self, question: str) -> Answer:
        """Consume the stream and return the final Answer (used by the benchmark)."""
        answer = Answer(question=question)
        for _ in self._stream(answer):
            pass
        return answer

    def stream(self, question: str) -> Iterator[Event]:
        yield from self._stream(Answer(question=question))

    def stream_into(self, answer: Answer) -> Iterator[Event]:
        yield from self._stream(answer)

    def _stream(self, answer: Answer) -> Iterator[Event]:
        started = time.perf_counter()
        try:
            yield from self._stages(answer)
        except LLMError as err:
            answer.usage.add(err.usage)
            answer.error = str(err)
            yield Event(type="error", payload={"message": answer.error})
        answer.timings_ms["total"] = (time.perf_counter() - started) * 1000
        yield Event(type="done", payload={"answer": answer.model_dump(mode="json")})

    def _stages(self, answer: Answer) -> Iterator[Event]:
        question = answer.question
        schema = self.catalog.schema_context()
        yield Event(type="schema", payload={"tables": sorted(schema.table_names())})
        model_schema = schema if self.settings.prompt_conventions else schema.model_copy(update={"conventions": []})
        if self.knowledge is not None:
            items = domain_context(self.knowledge, question, self.settings.knowledge_top_k)
            if items:
                answer.knowledge_used = [item.title for item in items]
                model_schema = model_schema.model_copy(update={"knowledge": [item.prompt_line() for item in items]})
                summary = [{"id": item.id, "title": item.title, "always_apply": item.always_apply} for item in items]
                yield Event(type="knowledge", payload={"items": summary})

        if self.settings.planner:
            answer.plan, usage = plan_question(self.llm, question, model_schema)
            answer.usage.add(usage)
            yield Event(type="plan", payload=answer.plan.model_dump(mode="json"))
            if not answer.plan.in_scope:
                return

        candidate, usage = generate_sql(self.llm, question, model_schema, answer.plan)
        answer.usage.add(usage)
        sql, stage = candidate.sql, "initial"
        previous_error: str | None = None
        for attempt_no in range(self.settings.max_repairs + 1):
            payload: dict[str, object] = {"sql": sql, "attempt": attempt_no}
            if stage == "repair":
                payload["error"] = previous_error or ""
            yield Event(type="sql" if stage == "initial" else "repair", payload=payload)
            verdict = check_read_only(sql, schema.table_names())
            if not verdict.ok and not verdict.repairable:
                # Writes, forbidden functions and other schemas are final: never repaired.
                answer.attempts.append(Attempt(sql=sql, stage=stage, error=verdict.reason, safety_rejected=True))
                answer.error = verdict.reason
                yield Event(type="error", payload={"message": verdict.reason, "safety": True})
                return
            if not verdict.ok:
                # Unparseable SQL, unknown tables or several statements: a model mistake, so repair it
                # like an execution error (shares the max_repairs budget).
                answer.attempts.append(Attempt(sql=sql, stage=stage, error=verdict.reason))
                if attempt_no == self.settings.max_repairs:
                    answer.error = verdict.reason
                    yield Event(type="error", payload={"message": verdict.reason})
                    return
                candidate, usage = repair_sql(self.llm, question, model_schema, sql, verdict.reason)
                answer.usage.add(usage)
                previous_error = verdict.reason
                sql, stage = candidate.sql, "repair"
                continue
            result = execute(self.catalog, sql, self.settings.row_limit, self.settings.query_timeout_s)
            if result.error is None:
                shape_error = self._shape_error(answer, result.row_count)
                answer.attempts.append(Attempt(
                    sql=sql, stage=stage, error=shape_error, shape_rejected=shape_error is not None,
                ))
                if shape_error is not None and attempt_no < self.settings.max_repairs:
                    candidate, usage = repair_sql(self.llm, question, model_schema, sql, shape_error)
                    answer.usage.add(usage)
                    previous_error = shape_error
                    sql, stage = candidate.sql, "repair"
                    continue
                answer.sql, answer.result = sql, result
                if shape_error is not None:
                    answer.warnings.append(shape_error)
                yield Event(type="result", payload=result.model_dump(mode="json"))
                return
            answer.attempts.append(Attempt(sql=sql, stage=stage, error=result.error))
            if attempt_no == self.settings.max_repairs:
                answer.error = result.error
                yield Event(type="error", payload={"message": result.error})
                return
            candidate, usage = repair_sql(self.llm, question, model_schema, sql, result.error)
            answer.usage.add(usage)
            previous_error = result.error
            sql, stage = candidate.sql, "repair"

    def _shape_error(self, answer: Answer, row_count: int) -> str | None:
        if not (self.settings.planner and self.settings.shape_check and answer.plan):
            return None
        if answer.plan.answer_shape != "single_value" or row_count == 1:
            return None
        return (
            f"Câu hỏi cần đúng một dòng kết quả nhưng truy vấn trả về {row_count} dòng. "
            "Gộp thành một dòng (ví dụ bọc truy vấn con rồi COUNT/SUM ở ngoài, hoặc bỏ GROUP BY thừa)."
        )
