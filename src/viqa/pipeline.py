"""Orchestrates the stages and streams Events. Stages not built yet are listed in planning/ROADMAP.md."""
from __future__ import annotations

import time
from collections.abc import Iterator

from viqa.catalog import Catalog
from viqa.chart import is_ordered, recommend_chart
from viqa.chart_vocab import PLAIN_KINDS, chart_vocab
from viqa.config import Settings
from viqa.contracts import Answer, Attempt, Event, ExecutionResult, FollowUp, SchemaContext
from viqa.describe import describe_data, document_result
from viqa.executor import execute
from viqa.fanout import check_fanout
from viqa.followup import FollowUpCompositionError, compose_followup
from viqa.insight import column_meanings, compute_facts, display_names, write_insight, write_insight_v2
from viqa.insight_v3 import write_insight_v3
from viqa.knowledge import KnowledgeStore, domain_context, method_context
from viqa.knowledge.exemplars import insight_examples, sql_examples
from viqa.knowledge.fields import FieldDictionary, fill_general
from viqa.knowledge.styles import default_bank
from viqa.llm import LLMClient, LLMError
from viqa.planner import plan_question
from viqa.repair import repair_sql
from viqa.resultshape import (
    grouping_cue,
    is_numeric_type,
    limit_value,
    missing_label_column,
    month_number_dates,
    quarter_number_dates,
    ranking_metric_missing,
    requested_count,
    spans_over_a_year,
    weekday_number_group,
)
from viqa.safety import check_read_only
from viqa.sqlfix import parenthesize_union_branches
from viqa.sqlgen import generate_sql
from viqa.sqllint import LintFinding, lint
from viqa.valuecheck import check_values

_EMPTY_RESULT_MESSAGE = (
    "Truy vấn chạy được nhưng trả về 0 dòng. Kiểm tra lại: định dạng ngày (strftime cần mã %Y, %m), "
    "giá trị so sánh có đúng như trong dữ liệu (chữ hoa/thường, dấu), và điều kiện JOIN, WHERE có loại hết "
    "các dòng không. Nếu câu hỏi thật sự có đáp án rỗng thì giữ nguyên truy vấn."
)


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

    def run(self, question: str, allow_clarify: bool = False) -> Answer:
        """Consume the stream and return the final Answer (used by the benchmark)."""
        answer = Answer(question=question)
        for _ in self._stream(answer, allow_clarify=allow_clarify):
            pass
        return answer

    def stream(self, question: str, allow_clarify: bool = False) -> Iterator[Event]:
        yield from self._stream(Answer(question=question), allow_clarify=allow_clarify)

    def stream_into(self, answer: Answer, follow_up: FollowUp | None = None,
                    stop_on_report: bool = False, allow_clarify: bool = False) -> Iterator[Event]:
        """With `stop_on_report`, a question the planner classes as "report" stops after the plan so the caller
        can hand it to the report agent (T18a); otherwise a report request runs as one analysis."""
        yield from self._stream(answer, follow_up, stop_on_report, allow_clarify)

    def _stream(self, answer: Answer, follow_up: FollowUp | None = None,
                stop_on_report: bool = False, allow_clarify: bool = False) -> Iterator[Event]:
        started = time.perf_counter()
        try:
            yield from self._stages(answer, follow_up, stop_on_report, allow_clarify)
        except LLMError as err:
            answer.usage.add(err.usage)
            answer.error = str(err)
            yield Event(type="error", payload={"message": answer.error})
        answer.timings_ms["total"] = (time.perf_counter() - started) * 1000
        yield Event(type="done", payload={"answer": answer.model_dump(mode="json")})

    def _stages(self, answer: Answer, follow_up: FollowUp | None = None,
                stop_on_report: bool = False, allow_clarify: bool = False) -> Iterator[Event]:
        question = answer.question
        schema = self.catalog.schema_context()
        if self.knowledge is not None:  # D17: general field meanings fill only columns the workspace left empty
            schema, _ = fill_general(schema, FieldDictionary.builtin())
        yield Event(type="schema", payload={"tables": sorted(schema.table_names())})
        model_schema = schema if self.settings.prompt_conventions else schema.model_copy(update={"conventions": []})
        if self.knowledge is not None:
            items = domain_context(self.knowledge, question, self.settings.knowledge_top_k)
            if items:
                answer.knowledge_used = [item.title for item in items]
                answer.knowledge_ids = [item.id for item in items]
                ranked = self.knowledge.search(question, tier="domain", k=3, min_score=1.0,
                                               mode=self.knowledge.ranked_mode())
                shown = set(answer.knowledge_ids)
                answer.knowledge_top = [item.id for item, _ in ranked if item.id in shown][:3]
                model_schema = model_schema.model_copy(update={"knowledge": [item.prompt_line() for item in items]})
                summary = [{"id": item.id, "title": item.title, "always_apply": item.always_apply} for item in items]
                yield Event(type="knowledge", payload={"items": summary})

        if self.settings.planner:
            # T18c: asking back needs the caller's say-so and the switch; the benchmark and report steps never do.
            may_clarify = self.settings.clarify and allow_clarify
            answer.plan, usage = plan_question(self.llm, question, model_schema, follow_up, may_clarify)
            answer.usage.add(usage)
            yield Event(type="plan", payload=answer.plan.model_dump(mode="json"))
            if not answer.plan.in_scope:
                return
            if answer.plan.question_type == "clarify":
                return  # the choices travel in the plan; no SQL and no insight until the user picks one
            if answer.plan.question_type == "describe":
                # D10: a question about the data itself gets the description document, not SQL or a chart.
                answer.document = describe_data(self.catalog, schema, answer.plan.tables)
                answer.result = document_result(answer.document)
                yield Event(type="document", payload={
                    "tables": [table.name for table in answer.document.tables], "issues": len(answer.document.issues),
                })
                return
            if answer.plan.question_type == "report" and stop_on_report:
                return  # T18a: the API runs the report agent; sub-analyses never stop here

        examples = []
        if self.knowledge is not None and self.settings.exemplars:
            examples = self.knowledge.exemplars.search(question, self.settings.exemplars_k)
            answer.exemplar_ids = [example.id for example in examples]
        candidate, usage = generate_sql(self.llm, question, model_schema, answer.plan, follow_up,
                                        sql_examples(examples))
        answer.usage.add(usage)
        sql, stage = candidate.sql, "initial"
        previous_error: str | None = None
        lint_used = False  # T29b: at most one repair per question is caused by the lint
        empty_used = False  # T59a: at most one repair per question is caused by an empty result
        for attempt_no in range(self.settings.max_repairs + 1):
            sql = parenthesize_union_branches(sql) or sql  # T58b: deterministic, not a repair
            payload: dict[str, object] = {"sql": sql, "attempt": attempt_no}
            if stage == "repair":
                payload["error"] = previous_error or ""
            yield Event(type="sql" if stage == "initial" else "repair", payload=payload)
            try:
                composed_sql = (
                    compose_followup(follow_up.sql, follow_up.result_id, sql)
                    if follow_up is not None
                    else sql
                )
            except FollowUpCompositionError as error:
                message = str(error)
                answer.attempts.append(Attempt(sql=sql, stage=stage, error=message))
                if attempt_no == self.settings.max_repairs:
                    answer.error = message
                    yield Event(type="error", payload={"message": message})
                    return
                candidate, usage = repair_sql(self.llm, question, model_schema, sql, message, follow_up)
                answer.usage.add(usage)
                previous_error = message
                sql, stage = candidate.sql, "repair"
                continue
            verdict = check_read_only(composed_sql, schema.table_names())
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
                candidate, usage = repair_sql(self.llm, question, model_schema, sql, verdict.reason, follow_up)
                answer.usage.add(usage)
                previous_error = verdict.reason
                sql, stage = candidate.sql, "repair"
                continue
            lint_warning: LintFinding | None = None
            if self.settings.sql_lint and self.settings.max_repairs > 0:
                lint_warning = lint(sql, schema, question)
                if lint_warning is None and self.settings.sql_value_check:
                    lint_warning = check_values(sql, schema, self.catalog.cursor())  # T38b
                if lint_warning is None and self.settings.sql_fanout_check:
                    lint_warning = check_fanout(sql, schema, self.catalog.cursor())  # T59b
                if lint_warning is not None and not lint_used and attempt_no < self.settings.max_repairs:
                    lint_used = True
                    lint_error = lint_warning.message
                    answer.attempts.append(Attempt(sql=sql, stage=stage, error=lint_error, lint_rejected=True))
                    candidate, usage = repair_sql(self.llm, question, model_schema, sql, lint_error, follow_up)
                    answer.usage.add(usage)
                    previous_error = lint_error
                    sql, stage = candidate.sql, "repair"
                    continue
            result = execute(self.catalog, composed_sql, self.settings.row_limit, self.settings.query_timeout_s)
            if result.error is None:
                shape_error = self._shape_error(answer, result.row_count, result, composed_sql)
                if shape_error == _EMPTY_RESULT_MESSAGE:
                    if empty_used or attempt_no >= self.settings.max_repairs:
                        shape_error = None  # keep the empty result; no further repair, no warning
                    else:
                        empty_used = True
                answer.attempts.append(Attempt(
                    sql=sql, stage=stage, error=shape_error, shape_rejected=shape_error is not None,
                ))
                if shape_error is not None and attempt_no < self.settings.max_repairs:
                    candidate, usage = repair_sql(self.llm, question, model_schema, sql, shape_error, follow_up)
                    answer.usage.add(usage)
                    previous_error = shape_error
                    sql, stage = candidate.sql, "repair"
                    continue
                answer.sql, answer.result = composed_sql, result
                if shape_error is not None:
                    answer.warnings.append(shape_error)
                if lint_warning is not None:
                    answer.warnings.append(lint_warning.user_message)
                yield Event(type="result", payload=result.model_dump(mode="json"))
                answer.chart_spec = recommend_chart(result, answer.plan, question, is_ordered(composed_sql))
                yield from self._insight(answer, model_schema)
                return
            answer.attempts.append(Attempt(sql=sql, stage=stage, error=result.error))
            if attempt_no == self.settings.max_repairs:
                answer.error = result.error
                yield Event(type="error", payload={"message": result.error})
                return
            candidate, usage = repair_sql(self.llm, question, model_schema, sql, result.error, follow_up)
            answer.usage.add(usage)
            previous_error = result.error
            sql, stage = candidate.sql, "repair"

    def _insight(self, answer: Answer, schema: SchemaContext) -> Iterator[Event]:
        """T17b: facts from the rows, then one LLM call to word them; a failed call never fails the answer."""
        if not self.settings.insight or answer.result is None or not answer.result.rows:
            return
        facts = compute_facts(answer.result, answer.plan, answer.question, answer.sql or "", column_meanings(schema))
        if not facts.lines:
            return
        answer.facts = facts.lines
        yield Event(type="stats", payload={"facts": facts.lines})
        methods = method_context(self.knowledge, "analyze", answer.question) if self.knowledge is not None else []
        if self.settings.insight_style >= 3:  # T56b: the note follows the chart that is drawn
            styles = self.knowledge.styles if self.knowledge is not None else default_bank()
            vocab = chart_vocab(answer.chart_spec, answer.result, facts, column_meanings(schema),
                                styles.chart_vocabulary)
            cards = (styles.search_chart(answer.question, vocab.kind, facts.shape)
                     if self.settings.insight_cards and vocab.kind not in PLAIN_KINDS else [])  # T56i: no layout cards
            names = display_names(list(answer.result.columns), answer.plan)
            insight = write_insight_v3(self.llm, answer.question, facts, schema, names, methods, cards, vocab)
            answer.insight_chart_kind, answer.insight_anchor = insight.chart_kind, insight.anchor
            answer.insight_warnings = insight.notes
        elif self.settings.insight_style:  # T53b: the analyst's parts, with style cards when they are on
            cards = []
            if self.settings.insight_cards:
                styles = self.knowledge.styles if self.knowledge is not None else default_bank()
                cards = styles.search(answer.question, facts.shape)
            names = display_names(list(answer.result.columns), answer.plan)
            insight = write_insight_v2(self.llm, answer.question, facts, schema, names, methods, cards)
        else:
            bank = self.knowledge.exemplars if self.knowledge is not None else None
            examples = [ex for ex in map(bank.get, answer.exemplar_ids) if ex is not None] if bank is not None else []
            insight = write_insight(self.llm, answer.question, facts, schema, methods, insight_examples(examples))
        answer.usage.add(insight.usage)
        answer.insight, answer.insight_source = insight.text, insight.source
        answer.insight_parts, answer.insight_dropped = insight.parts, insight.dropped
        answer.insight_drops = insight.drops
        answer.next_questions = insight.next_questions
        answer.insight_fallback_reason = insight.fallback_reason
        if insight.warning:
            answer.warnings.append(insight.warning)
        yield Event(type="insight", payload={
            "text": insight.text, "source": insight.source, "next_questions": insight.next_questions,
            "parts": insight.parts, "dropped": insight.dropped,
        })

    def _shape_error(self, answer: Answer, row_count: int, result: ExecutionResult | None = None,
                     sql: str = "") -> str | None:
        if not (self.settings.planner and self.settings.shape_check and answer.plan):
            return None
        shape = answer.plan.answer_shape
        if row_count == 0:  # T59a: a query that runs but returns nothing is usually a wrong filter
            return _EMPTY_RESULT_MESSAGE
        if shape == "single_value":
            if row_count == 1:
                cue = grouping_cue(answer.question, strong=True)  # T57b: "theo từng X" answered by one row of numbers
                if (cue and result is not None and result.column_types
                        and all(is_numeric_type(dtype) for dtype in result.column_types)):
                    return self._grouping_message(cue)
                return self._time_label_error(answer.question, sql)  # T59a
            return (
                f"Câu hỏi cần đúng một dòng kết quả nhưng truy vấn trả về {row_count} dòng. "
                "Gộp thành một dòng (ví dụ bọc truy vấn con rồi COUNT/SUM ở ngoài, hoặc bỏ GROUP BY thừa)."
            )
        cue = grouping_cue(answer.question)  # T57b: a grouped question answered by one row of numbers
        if (cue and row_count == 1 and result is not None and result.column_types
                and all(is_numeric_type(dtype) for dtype in result.column_types)):
            return self._grouping_message(cue)
        if shape not in ("ranking", "list", "comparison"):
            return self._time_label_error(answer.question, sql)
        dims = answer.plan.dimensions
        one_row_comparison = shape == "comparison" and row_count == 1  # T55f: one row has no items to name
        if dims and row_count > 0 and not one_row_comparison and result is not None and result.columns and (
            missing_label_column(
                result.columns, result.column_types, dims,
            )
        ):
            names = ", ".join(dims)
            return (
                f"Câu hỏi so sánh theo {names} nhưng kết quả không có cột tên mục. "
                f"SELECT thêm cột {names} và GROUP BY theo cột đó; giữ nguyên chỉ số."
            )
        wanted = requested_count(answer.question)
        if wanted is not None and sql:
            limit = limit_value(sql)
            if limit is not None and limit != wanted:
                return f"Câu hỏi hỏi đúng {wanted} mục; dùng LIMIT {wanted}."
            if limit is None and row_count > wanted:
                return f"Câu hỏi hỏi đúng {wanted} mục nhưng truy vấn trả về {row_count} dòng; dùng LIMIT {wanted}."
        if shape in ("ranking", "list") and sql and result is not None and result.column_types:
            hidden = ranking_metric_missing(sql, result.column_types, self._table_columns(), shape)
            if hidden:
                return (
                    "Bảng xếp hạng chỉ có cột tên, không thấy chỉ số dùng để xếp. "
                    f"SELECT thêm cột dùng để xếp hạng (biểu thức ở ORDER BY: {hidden}) và giữ ORDER BY."
                )
        return self._time_label_error(answer.question, sql)

    @staticmethod
    def _grouping_message(cue: str) -> str:
        return (
            f"Câu hỏi hỏi theo từng {cue} nhưng kết quả chỉ có một dòng toàn số. "
            f"GROUP BY {cue} và SELECT cột {cue}; giữ nguyên chỉ số."
        )

    def _table_columns(self) -> dict[str, str] | None:
        catalog = getattr(self, "catalog", None)
        if catalog is None:
            return None
        found: dict[str, str] = {}
        for table in catalog.schema_context().tables:
            for column in table.columns:
                found.setdefault(column.name.lower(), column.dtype)
        return found

    def _time_label_error(self, question: str, sql: str) -> str | None:
        """T57b: weekday numbers need dayname(); a numeric month without the year merges the years of a long range."""
        if not sql:
            return None
        if weekday_number_group(sql):
            return (
                "Thứ trong tuần đang là số (0–6) nên khó đọc. "
                "Dùng dayname(cột_ngày) làm nhãn: "
                "`SELECT dayname(cột_ngày) AS thu, … GROUP BY dayname(cột_ngày), isodow(cột_ngày) "
                "ORDER BY isodow(cột_ngày)`. Mọi biểu thức dùng trong ORDER BY phải có trong GROUP BY."
            )
        for finder, message in (
            (month_number_dates,
             "Dữ liệu trải trên nhiều năm nhưng truy vấn nhóm theo số tháng nên gộp tháng của các năm. "
             "Dùng date_trunc('month', cột_ngày) để nhóm và làm nhãn."),
            (quarter_number_dates,
             "Dữ liệu trải trên nhiều năm nhưng truy vấn nhóm theo số quý nên gộp quý của các năm. "
             "Dùng date_trunc('quarter', cột_ngày) để nhóm và làm nhãn, "
             "hoặc nhóm theo cả year(cột_ngày) và quarter(cột_ngày)."),
        ):
            pairs = finder(sql, question)
            if not pairs:
                continue
            try:
                cursor = self.catalog.cursor()
                known = self.catalog.schema_context()
            except Exception:  # noqa: BLE001 - the date-range probe is best effort
                return None
            names = {x.name.lower() for x in known.tables}
            for alias, column in pairs:
                tables = [t.name for t in known.tables if any(c.name.lower() == column.lower() for c in t.columns)
                          and (not alias or alias == t.name.lower() or alias not in names)]
                if spans_over_a_year(cursor, tables, column):
                    return message
        return None
