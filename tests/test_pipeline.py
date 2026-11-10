from viqa.config import Settings
from viqa.contracts import SQLCandidate
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline

SETTINGS = Settings(max_repairs=2, row_limit=100, query_timeout_s=5, planner=False)
QUESTION = "Sản phẩm nào được đặt nhiều nhất?"
GOOD_SQL = ("SELECT p.product_name, COUNT(*) AS so_lan FROM order_products op "
            "JOIN products p ON p.product_id = op.product_id GROUP BY 1 ORDER BY 2 DESC LIMIT 1")


def test_happy_path_streams_events_and_returns_answer(catalog):
    llm = FakeLLM([SQLCandidate(sql=GOOD_SQL)])
    events = list(Pipeline(catalog, llm, SETTINGS).stream(QUESTION))
    assert [e.type for e in events] == ["schema", "sql", "result", "done"]
    answer = Pipeline(catalog, FakeLLM([SQLCandidate(sql=GOOD_SQL)]), SETTINGS).run(QUESTION)
    assert answer.result.rows == [["Banana", 3]]
    assert [a.stage for a in answer.attempts] == ["initial"]
    assert answer.usage.calls == 1


def test_execution_error_is_repaired_with_error_feedback(catalog):
    llm = FakeLLM([SQLCandidate(sql="SELECT product_nam FROM products"), SQLCandidate(sql=GOOD_SQL)])
    answer = Pipeline(catalog, llm, SETTINGS).run(QUESTION)
    assert answer.error is None and answer.sql == GOOD_SQL
    assert [a.stage for a in answer.attempts] == ["initial", "repair"]
    assert answer.attempts[0].error
    repair_prompt = llm.calls[1][0]["content"]
    assert "product_nam" in repair_prompt and answer.attempts[0].error[:40] in repair_prompt


def test_repairs_stop_after_max_repairs(catalog):
    bad = SQLCandidate(sql="SELECT nope FROM orders")
    llm = FakeLLM([bad, bad, bad])
    answer = Pipeline(catalog, llm, SETTINGS).run(QUESTION)
    assert answer.result is None and answer.error
    assert len(answer.attempts) == 3 and len(llm.calls) == 3


def test_safety_rejection_is_final_and_not_repaired(catalog):
    llm = FakeLLM([SQLCandidate(sql="DELETE FROM orders")])
    answer = Pipeline(catalog, llm, SETTINGS).run(QUESTION)
    assert answer.attempts[0].safety_rejected
    assert answer.result is None and len(llm.calls) == 1


def test_llm_failure_becomes_error_event_not_exception(catalog):
    answer = Pipeline(catalog, FakeLLM([]), SETTINGS).run(QUESTION)
    assert answer.error and "hết kịch bản" in answer.error
