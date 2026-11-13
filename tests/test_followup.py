from __future__ import annotations

from viqa import prompts
from viqa.config import Settings
from viqa.contracts import (
    Answer,
    ColumnInfo,
    ColumnRef,
    FollowUp,
    PlannerOutput,
    SchemaContext,
    SQLCandidate,
    TableInfo,
)
from viqa.followup import FollowUpCompositionError, compose_followup
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.planner import plan_question
from viqa.repair import repair_sql
from viqa.sqlgen import generate_sql


def _schema() -> SchemaContext:
    return SchemaContext(
        tables=[TableInfo(name="sales", columns=[ColumnInfo(name="amount", dtype="DOUBLE")])]
    )


def test_none_follow_up_preserves_all_existing_messages_byte_for_byte() -> None:
    schema = _schema()
    question = "Tổng doanh thu là bao nhiêu?"

    planner_llm = FakeLLM([
        PlannerOutput(
            question_type="analyze",
            scope_reason="",
            intent="sum",
            tables=["sales"],
            metrics=["amount"],
            dimensions=[],
            filters=[],
            answer_shape="single_value",
            suggestions=[],
        )
    ])
    plan_question(planner_llm, question, schema, follow_up=None)
    assert planner_llm.calls == [[
        {"role": "system", "content": prompts.render("planner", schema=schema.to_prompt())},
        {"role": "user", "content": question},
    ]]

    sql_llm = FakeLLM([SQLCandidate(sql="SELECT SUM(amount) FROM sales")])
    generate_sql(sql_llm, question, schema, plan=None, follow_up=None)
    assert sql_llm.calls == [[
        {"role": "system", "content": prompts.render("sql", schema=schema.to_prompt(), examples="")},
        {"role": "user", "content": question},
    ]]

    repair_llm = FakeLLM([SQLCandidate(sql="SELECT SUM(amount) FROM sales")])
    repair_sql(repair_llm, question, schema, "SELECT nope FROM sales", "Binder Error", follow_up=None)
    assert repair_llm.calls == [[{
        "role": "user",
        "content": prompts.render(
            "repair",
            schema=schema.to_prompt(),
            question=question,
            sql="SELECT nope FROM sales",
            error="Binder Error",
        ),
    }]]


def test_compose_followup_prepends_parent_cte_and_removes_trailing_semicolons() -> None:
    sql = compose_followup(
        "SELECT amount FROM sales ORDER BY amount DESC LIMIT 10;",
        "kq_3",
        "SELECT * FROM kq_3 LIMIT 3;",
    )

    assert sql == (
        "WITH kq_3 AS (SELECT amount FROM sales ORDER BY amount DESC LIMIT 10) "
        "SELECT * FROM kq_3 LIMIT 3"
    )


def test_compose_followup_puts_parent_before_existing_ctes() -> None:
    sql = compose_followup(
        "WITH source AS (SELECT amount FROM sales) SELECT * FROM source",
        "kq_2",
        "WITH positive AS (SELECT * FROM kq_2 WHERE amount > 0) SELECT * FROM positive",
    )

    assert sql.startswith("WITH kq_2 AS (")
    assert sql.index("kq_2 AS") < sql.index("positive AS")


def test_compose_followup_leaves_child_that_does_not_use_parent_unchanged() -> None:
    child = "SELECT amount FROM sales;"

    assert compose_followup("SELECT * FROM sales;", "kq_9", child) == "SELECT amount FROM sales"


def test_compose_followup_rejects_child_cte_that_redefines_parent_alias() -> None:
    child = "WITH kq_3 AS (SELECT * FROM sales) SELECT * FROM kq_3"

    try:
        compose_followup("SELECT * FROM sales", "kq_3", child)
    except FollowUpCompositionError as error:
        assert str(error) == "Không định nghĩa lại bảng tạm kq_3"
    else:
        raise AssertionError("CTE con trùng alias cha phải là lỗi sửa được")


def _parent(result_id: str, answer: Answer) -> FollowUp:
    assert answer.sql is not None and answer.result is not None
    return FollowUp(
        result_id=result_id,
        question=answer.question,
        sql=answer.sql,
        columns=[
            ColumnRef(name=name, dtype=dtype)
            for name, dtype in zip(answer.result.columns, answer.result.column_types, strict=True)
        ],
    )


def test_pipeline_runs_follow_up_on_parent_and_keeps_model_sql_in_attempt(catalog) -> None:
    child_sql = "SELECT * FROM kq_1 LIMIT 2"
    llm = FakeLLM([
        SQLCandidate(sql="SELECT product_id, product_name FROM products ORDER BY product_id"),
        SQLCandidate(sql=child_sql),
    ])
    pipeline = Pipeline(catalog, llm, Settings(planner=False, max_repairs=1, knowledge=False))
    first = pipeline.run("Liệt kê sản phẩm")
    second = Answer(question="Chỉ lấy 2 dòng đầu", parent_id="kq_1")

    list(pipeline.stream_into(second, _parent("kq_1", first)))

    assert second.result is not None and second.result.row_count == 2
    assert second.sql is not None and second.sql.startswith("WITH kq_1 AS (")
    assert second.attempts[0].sql == child_sql
    assert second.parent_id == "kq_1"


def test_pipeline_runs_three_level_follow_up_chain(catalog) -> None:
    llm = FakeLLM([
        SQLCandidate(sql="SELECT product_id, product_name FROM products ORDER BY product_id"),
        SQLCandidate(sql="SELECT * FROM kq_1 LIMIT 2"),
        SQLCandidate(sql="SELECT * FROM kq_2 ORDER BY product_id DESC LIMIT 1"),
    ])
    pipeline = Pipeline(catalog, llm, Settings(planner=False, max_repairs=1, knowledge=False))
    first = pipeline.run("Liệt kê sản phẩm")
    second = Answer(question="Chỉ lấy 2 dòng đầu", parent_id="kq_1")
    list(pipeline.stream_into(second, _parent("kq_1", first)))
    third = Answer(question="Lấy mã lớn nhất trong hai dòng", parent_id="kq_2")

    list(pipeline.stream_into(third, _parent("kq_2", second)))

    assert second.result is not None and third.result is not None
    assert third.result.rows == [second.result.rows[-1]]
    assert third.sql is not None and "WITH kq_2 AS (WITH kq_1 AS" in third.sql


def test_pipeline_repairs_child_that_redefines_parent_alias(catalog) -> None:
    llm = FakeLLM([
        SQLCandidate(sql="WITH kq_1 AS (SELECT * FROM products) SELECT * FROM kq_1"),
        SQLCandidate(sql="SELECT * FROM kq_1 LIMIT 1"),
    ])
    pipeline = Pipeline(catalog, llm, Settings(planner=False, max_repairs=1, knowledge=False))
    answer = Answer(question="Chỉ lấy một dòng", parent_id="kq_1")
    parent = FollowUp(
        result_id="kq_1",
        question="Liệt kê sản phẩm",
        sql="SELECT product_id, product_name FROM products",
        columns=[ColumnRef(name="product_id", dtype="INTEGER"), ColumnRef(name="product_name", dtype="VARCHAR")],
    )

    list(pipeline.stream_into(answer, parent))

    assert answer.result is not None and answer.result.row_count == 1
    assert len(answer.attempts) == 2
    assert answer.attempts[0].error == "Không định nghĩa lại bảng tạm kq_1"


def test_pipeline_repairs_unparseable_follow_up_sql(catalog) -> None:
    llm = FakeLLM([
        SQLCandidate(sql="SELECT ??? FROM kq_1"),
        SQLCandidate(sql="SELECT * FROM kq_1 LIMIT 1"),
    ])
    pipeline = Pipeline(catalog, llm, Settings(planner=False, max_repairs=1, knowledge=False))
    answer = Answer(question="Chỉ lấy một dòng", parent_id="kq_1")
    parent = FollowUp(
        result_id="kq_1", question="Liệt kê sản phẩm",
        sql="SELECT product_id, product_name FROM products",
        columns=[ColumnRef(name="product_id", dtype="INTEGER"), ColumnRef(name="product_name", dtype="VARCHAR")],
    )

    list(pipeline.stream_into(answer, parent))

    assert answer.result is not None and answer.result.row_count == 1
    assert len(answer.attempts) == 2 and answer.attempts[0].error
