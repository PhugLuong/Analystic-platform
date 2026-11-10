import math
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from viqa.api.serialize import column_kind, computed_columns, jsonable
from viqa.config import Settings
from viqa.contracts import Answer, ExecutionResult, SQLCandidate
from viqa.executor import execute
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline


def test_jsonable_column_kind_and_computed_columns_cover_supported_values():
    assert jsonable(None) is None
    assert jsonable(True) is True
    assert jsonable(3) == 3
    assert jsonable(1.5) == 1.5
    assert jsonable(float("nan")) is None
    assert jsonable(float("inf")) is None
    assert jsonable(Decimal("12.30")) == 12.3
    assert jsonable(datetime(2020, 1, 2, 3, 4, 5)) == "2020-01-02T03:04:05"
    assert jsonable(date(2020, 1, 2)) == "2020-01-02"
    assert jsonable(time(3, 4, 5)) == "03:04:05"
    assert jsonable(timedelta(seconds=2.5)) == 2.5
    assert jsonable(b"\x00\xff") == "00ff"
    assert jsonable(object()).startswith("<object object at")

    assert column_kind("DECIMAL(10,2)") == "num"
    assert column_kind("bigint") == "num"
    assert column_kind("TIMESTAMP WITH TIME ZONE") == "time"
    assert column_kind("VARCHAR") == "str"
    assert column_kind("BOOLEAN") == "bool"

    assert computed_columns("SELECT SUM(x) AS a, b FROM t", 2) == [True, False]
    assert computed_columns("SELECT t.b FROM t", 1) == [False]
    assert computed_columns("WITH x AS (SELECT a FROM t) SELECT a + 1 AS n FROM x", 1) == [True]
    assert computed_columns("SELECT a FROM t UNION ALL SELECT b FROM u", 1) == [False]
    assert computed_columns("SELECT * FROM t", 3) == [False, False, False]
    assert computed_columns("SELECT FROM", 2) == [False, False]
    assert computed_columns("SELECT a, b FROM t", 1) == [False]


def test_computed_columns_unaliases_plain_and_aggregate_expressions():
    assert computed_columns("SELECT b AS c, SUM(x) AS s FROM t", 2) == [False, True]


def test_computed_columns_uses_left_branch_of_set_operation():
    sql = "SELECT a FROM t UNION ALL SELECT SUM(x) FROM t"

    assert computed_columns(sql, 1) == [False]
    assert computed_columns("SELECT SUM(x) FROM t UNION ALL SELECT a FROM t", 1) == [True]


def test_executor_sets_column_types_and_default_result_remains_valid(catalog):
    result = execute(
        catalog,
        "SELECT CAST(12.30 AS DECIMAL(10,2)) AS amount, product_name FROM products LIMIT 1",
        10,
        5,
    )
    assert result.columns == ["amount", "product_name"]
    assert result.column_types == ["DECIMAL(10,2)", "VARCHAR"]
    assert ExecutionResult().column_types == []


def test_pipeline_stream_into_matches_stream_and_preserves_python_values(catalog):
    sql = "SELECT CAST(12.30 AS DECIMAL(10,2)) AS amount"
    settings = Settings(max_repairs=0, planner=False)
    streamed = list(Pipeline(catalog, FakeLLM([SQLCandidate(sql=sql)]), settings).stream("q"))
    answer = Answer(question="q")
    into = list(Pipeline(catalog, FakeLLM([SQLCandidate(sql=sql)]), settings).stream_into(answer))

    assert [event.type for event in into] == [event.type for event in streamed]
    assert answer.result is not None
    assert isinstance(answer.result.rows[0][0], Decimal)
    assert math.isclose(float(answer.result.rows[0][0]), 12.3)
