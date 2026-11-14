"""T18c: clarifying questions with choices; off (and always in the benchmark) the planner is unchanged."""
from __future__ import annotations

from tests.test_api_app import create_session, events, make_client
from viqa import prompts
from viqa.api.devfake import CLARIFY_CHOICES, CLARIFY_REQUEST, ScriptedLLM
from viqa.bench import runner as bench_runner
from viqa.bench.cases import BenchCase
from viqa.bench.runner import OracleLLM, run_benchmark
from viqa.config import Settings
from viqa.contracts import ClarifyPlannerOutput, PlannerOutput, SQLCandidate
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.planner import plan_question

CHOICES = ["Khách hàng nào có số đơn nhiều nhất?", "Khách hàng nào có doanh thu cao nhất?",
           "Khách hàng nào mua lại nhiều nhất?"]
COUNT_SQL = "SELECT COUNT(*) AS n FROM products"


def planner(cls=ClarifyPlannerOutput, **updates):
    values = {
        "question_type": "analyze", "scope_reason": "", "intent": "Đếm", "tables": [], "metrics": [],
        "dimensions": [], "filters": [], "answer_shape": "single_value", "suggestions": [],
    }
    values.update(updates)
    return cls(**values)


def clarify(choices=CHOICES, cls=ClarifyPlannerOutput):
    return planner(cls, question_type="clarify", scope_reason="Bạn muốn xếp theo tiêu chí nào?", intent="",
                   answer_shape="other", suggestions=list(choices))


class SpyLLM:
    """Records (schema, system prompt) of every call and answers from a script."""

    def __init__(self, script):
        self.inner = FakeLLM(script)
        self.seen: list[tuple[type, str]] = []

    def complete(self, messages, schema):
        self.seen.append((schema, messages[0]["content"]))
        return self.inner.complete(messages, schema)


def prompt_of(catalog, allow):
    llm = SpyLLM([planner()])
    schema = catalog.schema_context()
    plan_question(llm, "Có bao nhiêu sản phẩm?", schema, allow_clarify=allow)
    return llm.seen[0], schema


def test_switch_off_planner_prompt_and_schema_are_unchanged(catalog):
    (schema_cls, system), schema = prompt_of(catalog, False)
    assert schema_cls is PlannerOutput
    assert system == prompts.render("planner", schema=schema.to_prompt())
    assert "clarify" not in system


def test_switch_on_inserts_the_clarify_section_before_the_last_line(catalog):
    (schema_cls, system), schema = prompt_of(catalog, True)
    base = prompts.render("planner", schema=schema.to_prompt())
    assert schema_cls is ClarifyPlannerOutput
    assert '"clarify"' in system and system.endswith("Trả về JSON đúng lược đồ.\n")
    assert system.startswith(base.removesuffix("Trả về JSON đúng lược đồ.\n"))


def test_benchmark_never_asks_back_even_with_the_env_switch_on(catalog, tmp_path, monkeypatch):
    monkeypatch.setenv("VIQA_CLARIFY", "1")
    seen = []

    class Spy(Pipeline):
        def __init__(self, catalog, llm, settings=None, knowledge=None):
            seen.append(settings)
            super().__init__(catalog, llm, settings, knowledge)

    monkeypatch.setattr(bench_runner, "Pipeline", Spy)
    settings = Settings(max_repairs=1, row_limit=100, query_timeout_s=5, planner=True, insight=False)
    assert settings.clarify is True
    case = BenchCase(id="q1", question="Có bao nhiêu sản phẩm?", group="single_table", split="dev",
                     gold_sql=COUNT_SQL)
    llm = SpyLLM([planner(PlannerOutput), SQLCandidate(sql=COUNT_SQL)])
    meta = {"model": "fake", "cases_sha256": "c", "prompt_sha256": {"sql.md": "p"}, "split": "dev"}
    run_benchmark([case], catalog, lambda _: llm, settings, tmp_path / "run", meta=meta)
    assert [item.clarify for item in seen] == [False]
    assert llm.seen[0][0] is PlannerOutput and "clarify" not in llm.seen[0][1]
    assert OracleLLM(case).complete([], PlannerOutput)[0].question_type == "analyze"


def test_pipeline_stops_after_the_planner_when_the_model_asks_back(catalog):
    llm = SpyLLM([clarify()])
    pipeline = Pipeline(catalog, llm, Settings(planner=True, knowledge=False, insight=True))
    stream = list(pipeline.stream("Khách hàng tốt nhất là ai?", allow_clarify=True))
    assert [event.type for event in stream] == ["schema", "plan", "done"]
    plan = stream[1].payload
    assert plan["question_type"] == "clarify" and plan["in_scope"] is True and plan["suggestions"] == CHOICES
    assert len(llm.seen) == 1  # no SQL call, no insight call
    answer = stream[-1].payload["answer"]
    assert answer["sql"] is None and answer["insight"] == ""


def test_pipeline_ignores_a_clarify_request_when_the_switch_is_off(catalog):
    llm = SpyLLM([planner(), SQLCandidate(sql=COUNT_SQL)])
    pipeline = Pipeline(catalog, llm, Settings(planner=True, knowledge=False, insight=False, clarify=False))
    answer = pipeline.run("Có bao nhiêu sản phẩm?", allow_clarify=True)
    assert llm.seen[0][0] is PlannerOutput and answer.sql == COUNT_SQL


def test_one_choice_is_no_choice_and_the_question_is_answered(catalog):
    llm = SpyLLM([clarify(["Chỉ một cách hiểu", "  Chỉ một cách hiểu "]), SQLCandidate(sql=COUNT_SQL)])
    pipeline = Pipeline(catalog, llm, Settings(planner=True, knowledge=False, insight=False))
    answer = pipeline.run("Có bao nhiêu sản phẩm?", allow_clarify=True)
    assert answer.plan.question_type == "analyze" and answer.plan.scope_reason == "" and answer.plan.suggestions == []
    assert answer.sql == COUNT_SQL and answer.result is not None


def test_choices_are_capped_at_four_and_deduplicated(catalog):
    llm = SpyLLM([clarify(["a ", "b", "a", "", "c", "d", "e"])])
    plan, _ = plan_question(llm, "Câu hỏi", catalog.schema_context(), allow_clarify=True)
    assert plan.suggestions == ["a", "b", "c", "d"]


def ask(client, sid, **body):
    return events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Khách hàng tốt nhất là ai?", **body}))


def test_api_streams_plan_then_a_clarify_answer_and_no_clarify_skips_it(catalog, monkeypatch, tmp_path):
    spies = []

    def factory(_):
        spies.append(SpyLLM([clarify()] if len(spies) == 0 else [planner(PlannerOutput), SQLCandidate(sql=COUNT_SQL)]))
        return spies[-1]

    settings = Settings(row_limit=100, max_repairs=1, planner=True, knowledge=False, insight=False)
    with make_client(catalog, monkeypatch, tmp_path, factory, settings=settings) as client:
        sid = create_session(client)
        stream = ask(client, sid)
        picked = ask(client, sid, no_clarify=True)

    assert [name for name, _ in stream] == ["schema", "plan", "answer", "end"]
    record = stream[2][1]
    assert record["status"] == "clarify" and record["question_type"] == "clarify" and record["sql"] is None
    assert record["plan"]["scope_reason"] == "Bạn muốn xếp theo tiêu chí nào?"
    assert record["plan"]["suggestions"] == CHOICES
    assert spies[0].seen[0][0] is ClarifyPlannerOutput
    assert spies[1].seen[0][0] is PlannerOutput and "clarify" not in spies[1].seen[0][1]
    assert picked[-2][1]["status"] == "ok"


def test_report_sub_steps_never_stop_at_clarify(catalog, monkeypatch, tmp_path):
    from tests.test_t18a import REQUEST, chat_script  # noqa: PLC0415

    seen: list[type] = []

    class Spy(SpyLLM):
        def complete(self, messages, schema):
            seen.append(schema)
            return super().complete(messages, schema)

    def factory(_):
        return Spy(chat_script())

    settings = Settings(row_limit=100, max_repairs=1, planner=True, knowledge=False, report_steps=3)
    with make_client(catalog, monkeypatch, tmp_path, factory, settings=settings) as client:
        sid = create_session(client)
        client.post(f"/api/sessions/{sid}/ask", json={"question": REQUEST})
    planners = [item for item in seen if item in (PlannerOutput, ClarifyPlannerOutput)]
    assert planners[0] is ClarifyPlannerOutput  # the top-level question may ask back
    assert planners[1:] and all(item is PlannerOutput for item in planners[1:])  # report steps never do


def test_dev_fake_asks_back_with_a_scripted_choice():
    llm = ScriptedLLM()
    value, _ = llm.complete([{"role": "user", "content": CLARIFY_REQUEST}], ClarifyPlannerOutput)
    assert value.question_type == "clarify" and value.suggestions == CLARIFY_CHOICES
    assert "Tổng doanh thu theo cửa hàng" in CLARIFY_CHOICES
    plain, _ = llm.complete([{"role": "user", "content": CLARIFY_REQUEST}], PlannerOutput)
    assert plain.question_type == "analyze"
