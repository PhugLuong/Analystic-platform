from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
import yaml

from tests.test_t05b import planner_output
from viqa.config import Settings
from viqa.contracts import SQLCandidate
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.sqlfix import parenthesize_union_branches

ROOT = Path(__file__).resolve().parents[1]


def _con():
    con = duckdb.connect(":memory:")
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES ('a', 5), ('b', 9), ('c', 1), ('d', 3)) v(a, b)")
    return con


FIX_CASES = [
    "SELECT a, b FROM t ORDER BY b DESC LIMIT 1\nUNION ALL\nSELECT a, b FROM t ORDER BY b ASC LIMIT 1",
    "SELECT a, b FROM t ORDER BY b LIMIT 1 UNION ALL SELECT a, b FROM t ORDER BY b DESC LIMIT 1",
    "SELECT a, b FROM (SELECT * FROM t) ORDER BY b DESC LIMIT 1 UNION ALL SELECT a, b FROM t ORDER BY b LIMIT 1",
    "WITH x AS (SELECT * FROM t) SELECT a, b FROM x ORDER BY b DESC LIMIT 1 UNION ALL "
    "SELECT a, b FROM x ORDER BY b LIMIT 1",
    "SELECT a, b FROM t ORDER BY b DESC LIMIT 1 UNION ALL SELECT a, b FROM t ORDER BY b ASC LIMIT 1;",
    "select a, b from t order by b desc limit 1 union all select a, b from t order by b asc limit 1",
    "SELECT a, b FROM t ORDER BY b * 2 DESC LIMIT 1 UNION ALL SELECT a, b FROM t ORDER BY b * 2 LIMIT 1",
    "SELECT a, b FROM t ORDER BY b DESC LIMIT 1 UNION ALL SELECT a, b FROM t WHERE a = 'c' UNION ALL "
    "SELECT a, b FROM t ORDER BY b LIMIT 1",
]


def _rows(sql):
    return sorted(_con().execute(sql).fetchall())


def test_two_branches_order_limit():
    sql = FIX_CASES[0]
    fixed = parenthesize_union_branches(sql)
    assert fixed == (
        "(SELECT a, b FROM t ORDER BY b DESC LIMIT 1)\nUNION ALL\n(SELECT a, b FROM t ORDER BY b ASC LIMIT 1)"
    )
    with pytest.raises(duckdb.ParserException):
        _con().execute(sql)
    assert _rows(fixed) == [("b", 9), ("c", 1)]


def test_limit_only():
    sql = "SELECT a, b FROM t LIMIT 1 UNION ALL SELECT a, b FROM t LIMIT 1"
    fixed = parenthesize_union_branches(sql)
    assert fixed == "(SELECT a, b FROM t LIMIT 1) UNION ALL (SELECT a, b FROM t LIMIT 1)"
    assert len(_rows(fixed)) == 2


def test_with_prefix_stays_in_front():
    fixed = parenthesize_union_branches(FIX_CASES[3])
    assert fixed.startswith("WITH x AS (SELECT * FROM t) (SELECT a, b FROM x ORDER BY b DESC LIMIT 1)")
    assert _rows(fixed) == [("b", 9), ("c", 1)]


def test_three_branches():
    fixed = parenthesize_union_branches(FIX_CASES[7])
    assert "UNION ALL SELECT a, b FROM t WHERE a = 'c' UNION ALL" in fixed  # middle branch untouched
    assert _rows(fixed) == [("b", 9), ("c", 1), ("c", 1)]


def test_trailing_semicolon_removed():
    fixed = parenthesize_union_branches(FIX_CASES[4])
    assert not fixed.endswith(";")
    assert _rows(fixed) == [("b", 9), ("c", 1)]


def test_lowercase():
    fixed = parenthesize_union_branches(FIX_CASES[5])
    assert fixed == "(select a, b from t order by b desc limit 1) union all (select a, b from t order by b asc limit 1)"
    assert _rows(fixed) == [("b", 9), ("c", 1)]


def test_order_by_expression():
    fixed = parenthesize_union_branches(FIX_CASES[6])
    assert _rows(fixed) == [("b", 9), ("c", 1)]


def test_subquery_branch():
    fixed = parenthesize_union_branches(FIX_CASES[2])
    assert _rows(fixed) == [("b", 9), ("c", 1)]


@pytest.mark.parametrize("sql", [
    "SELECT a, b FROM t",
    "(SELECT a, b FROM t ORDER BY b DESC LIMIT 1) UNION ALL (SELECT a, b FROM t ORDER BY b LIMIT 1)",
    "SELECT a, b FROM t UNION ALL SELECT a, b FROM t ORDER BY b",
    "SELECT a, b FROM t UNION ALL SELECT a, b FROM t ORDER BY b LIMIT 2;",
    "SELECT * FROM (SELECT a, b FROM t ORDER BY b LIMIT 1 ) UNION ALL SELECT a, b FROM t",
    "WITH u AS ((SELECT a, b FROM t LIMIT 1) UNION ALL (SELECT a, b FROM t LIMIT 1)) SELECT * FROM u ORDER BY b",
    "SELECT a, b FROM t WHERE a IN (SELECT a FROM t ORDER BY b LIMIT 1 ) UNION ALL SELECT a, b FROM t",
    "SELECT 'x UNION ALL y' AS s, b FROM t LIMIT 1",
    'SELECT a AS "UNION", b FROM t ORDER BY b LIMIT 1',
    "SELECT a, b FROM t ORDER BY b LIMIT 1 -- UNION ALL SELECT 1",
    "SELECT a, b, ROW_NUMBER() OVER (ORDER BY b) AS r FROM t UNION ALL SELECT a, b, 1 FROM t",
])
def test_left_unchanged(sql):
    assert parenthesize_union_branches(sql) is None


def test_every_bench_gold_is_unchanged():
    files = sorted((ROOT / "bench").glob("**/cases*.yaml"))
    assert files
    checked = 0
    for path in files:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        cases = data.get("cases", data) if isinstance(data, dict) else data
        for case in cases or []:
            gold = case.get("gold_sql") if isinstance(case, dict) else None
            if isinstance(gold, str):
                checked += 1
                assert parenthesize_union_branches(gold) is None, (path.name, case.get("id"))
    assert checked > 50


def test_pipeline_fixes_union_without_repair(catalog):
    bad = "SELECT product_id FROM products ORDER BY product_id DESC LIMIT 1 UNION ALL " \
          "SELECT product_id FROM products ORDER BY product_id ASC LIMIT 1"
    llm = FakeLLM([planner_output(answer_shape="list"), SQLCandidate(sql=bad)])
    answer = Pipeline(catalog, llm, Settings(planner=True, max_repairs=1)).run("Sản phẩm cao nhất và thấp nhất?")
    assert answer.error is None and answer.result.row_count == 2
    assert len(answer.attempts) == 1 and answer.attempts[0].stage == "initial"
    assert answer.sql.startswith("(SELECT") and ") UNION ALL (" in answer.sql
    assert answer.attempts[0].sql == answer.sql
    assert len(llm.calls) == 2
