from __future__ import annotations

import pytest

from tests.test_t05b import planner_output
from tests.test_t57b import _bench_cases, _run, dated  # noqa: F401 - dated is a fixture
from viqa.config import Settings
from viqa.contracts import AnalysisPlan, Answer, SQLCandidate
from viqa.executor import execute
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.resultshape import month_number_dates, quarter_number_dates
from viqa.sqllint import _bare_date_format, lint

# --- 1. date formats without % -------------------------------------------------------------------------------------


def _lint(catalog, sql):
    return lint(sql, catalog.schema_context(), "Số đơn theo tháng")


@pytest.mark.parametrize("sql,literal", [
    ("SELECT strftime('YYYY-MM', order_dow) FROM orders", "YYYY-MM"),
    ("SELECT strftime(order_dow, 'YYYY') FROM orders", "YYYY"),
    ("SELECT strptime(order_dow, 'DD/MM/YYYY') FROM orders", "DD/MM/YYYY"),
    ("WITH c AS (SELECT strftime(order_dow, 'YYYY') AS y FROM orders) SELECT y FROM c", "YYYY"),
    ("SELECT * FROM orders WHERE strftime(order_dow, 'YYYY') = '2018'", "YYYY"),
])
def test_date_format_without_percent_is_flagged(catalog, sql, literal):
    finding = _lint(catalog, sql)
    assert finding is not None
    assert f"'{literal}'" in finding.message and "%Y-%m" in finding.message
    assert finding.user_message


@pytest.mark.parametrize("sql", [
    "SELECT strftime(order_dow, '%Y-%m') FROM orders",
    "SELECT strftime(order_dow, '%Y') FROM orders",
    "SELECT order_id FROM orders WHERE user_id = 7",
])
def test_good_date_format_is_not_flagged(catalog, sql):
    assert _lint(catalog, sql) is None


def test_bench_gold_has_no_bare_date_format():
    import sqlglot

    checked = 0
    flagged = []
    for case in _bench_cases():
        gold = str(case.get("gold_sql") or "")
        if not gold:
            continue
        checked += 1
        try:
            tree = sqlglot.parse_one(gold, read="duckdb")
        except Exception:  # noqa: BLE001 - an unparseable gold is not this test's business
            continue
        if _bare_date_format(tree):
            flagged.append(case["id"])
    assert checked > 50
    assert not flagged, flagged


# --- 2. empty result -----------------------------------------------------------------------------------------------

EMPTY = "SELECT product_id FROM products WHERE product_name = 'YYYY'"
FULL = "SELECT product_id FROM products"


def _empty_run(catalog, *more, planner=True):
    first = [planner_output(answer_shape="list")] if planner else []
    llm = FakeLLM([*first, SQLCandidate(sql=EMPTY), *more])
    settings = Settings(planner=planner, shape_check=True, sql_lint=False, max_repairs=2)
    return Pipeline(catalog, llm, settings).run("Liệt kê các sản phẩm"), llm


def test_empty_result_is_repaired_once(catalog):
    answer, _ = _empty_run(catalog, SQLCandidate(sql=FULL))
    assert answer.attempts[0].shape_rejected and "0 dòng" in answer.attempts[0].error
    assert answer.result.row_count == 3


def test_genuinely_empty_result_stops_after_one_repair(catalog):
    answer, llm = _empty_run(catalog, SQLCandidate(sql=EMPTY), SQLCandidate(sql=FULL))
    assert answer.result.row_count == 0
    assert len(answer.attempts) == 2 and not answer.attempts[1].shape_rejected
    assert answer.attempts[1].error is None
    assert not answer.warnings
    assert len(llm.calls) == 3  # planner, sql, one repair; the spare FULL answer is never asked for


def test_empty_result_is_not_checked_without_planner(catalog):
    answer, llm = _empty_run(catalog, planner=False)
    assert answer.result.row_count == 0 and not answer.attempts[0].shape_rejected
    assert len(llm.calls) == 1


def test_empty_result_message_for_single_value(catalog):
    plan = {"answer_shape": "single_value"}
    answer, _ = _run(catalog, "Đơn nào của khách 99?", "SELECT order_id FROM orders WHERE user_id = 99", plan,
                     SQLCandidate(sql=FULL))
    assert "0 dòng" in answer.attempts[0].error and answer.result.row_count == 3


# --- 3. time rules on one row --------------------------------------------------------------------------------------


def _shape(cat, question, sql, shape):
    plan = AnalysisPlan(**{**planner_output(answer_shape=shape).model_dump(), "question_type": "analyze"})
    answer = Answer(question=question, plan=plan)
    pipe = Pipeline(cat, FakeLLM([]), Settings(planner=True, shape_check=True))
    result = execute(cat, sql, 100, 5)
    assert result.error is None, result.error
    return pipe._shape_error(answer, result.row_count, result, sql)


def test_single_value_weekday_number_is_flagged(dated):  # noqa: F811
    cat = dated(["2022-01-03", "2022-01-04"])
    sql = "SELECT dayofweek(d) AS dow FROM sales GROUP BY dayofweek(d) ORDER BY SUM(amount) DESC LIMIT 1"
    assert "dayname" in _shape(cat, "Thứ mấy bán nhiều nhất?", sql, "single_value")
    assert _shape(cat, "Có bao nhiêu dòng bán?", "SELECT count(*) FROM sales", "single_value") is None


# --- 4. month wording ----------------------------------------------------------------------------------------------


def _long(dated):  # noqa: F811
    return dated([f"{2021 + (m - 1) // 12}-{(m - 1) % 12 + 1:02d}-15" for m in range(1, 14)])


def test_month_trend_wording_is_blocked_on_long_data(dated):  # noqa: F811
    cat = _long(dated)
    sql = "SELECT month(d) AS m, COUNT(*) AS n FROM sales GROUP BY month(d) ORDER BY m"
    assert "date_trunc('month'" in _shape(cat, "Số đơn biến động thế nào qua các tháng?", sql, "trend")
    assert _shape(cat, "Tháng nào trong năm có nhiều đơn nhất?", sql, "trend") is None
    assert month_number_dates(sql, "Số đơn biến động thế nào qua các tháng?")


# --- 5. quarter ----------------------------------------------------------------------------------------------------

QUESTION = "Doanh thu theo từng quý?"
QUARTER_SQL = "SELECT quarter(d) AS q, SUM(amount) AS s FROM sales GROUP BY quarter(d)"


def test_quarter_number_is_flagged_on_long_data(dated):  # noqa: F811
    message = _shape(_long(dated), QUESTION, QUARTER_SQL, "trend")
    assert message and "date_trunc('quarter'" in message and "số quý" in message


@pytest.mark.parametrize("sql,question", [
    ("SELECT year(d) AS y, quarter(d) AS q, SUM(amount) FROM sales GROUP BY 1, 2", QUESTION),
    ("SELECT quarter(d) AS q, SUM(amount) FROM sales WHERE year(d) = 2021 GROUP BY quarter(d)", QUESTION),
    (QUARTER_SQL, "Quý nào trong năm có doanh thu cao nhất?"),
    (QUARTER_SQL, "Doanh thu quý 1 đến quý 4, gộp các năm"),
])
def test_quarter_exemptions(dated, sql, question):  # noqa: F811
    assert _shape(_long(dated), question, sql, "trend") is None


def test_quarter_is_quiet_on_short_data(dated):  # noqa: F811
    cat = dated(["2022-01-15", "2022-06-30"])
    assert _shape(cat, QUESTION, QUARTER_SQL, "trend") is None


def test_quarter_extract_forms():
    for variant in ("extract(quarter FROM d)", "date_part('quarter', d)"):
        sql = f"SELECT {variant} AS q, COUNT(*) FROM sales GROUP BY 1"
        assert quarter_number_dates(sql, QUESTION), variant


# --- 6. gold report (information only) ------------------------------------------------------------------------------


def test_gold_time_rule_report(capsys):
    month, quarter = [], []
    for case in _bench_cases():
        gold = str(case.get("gold_sql") or "")
        if not gold:
            continue
        question = str(case["question"])
        if month_number_dates(gold, question):
            month.append(case["id"])
        if quarter_number_dates(gold, question):
            quarter.append(case["id"])
    with capsys.disabled():
        print(f"\nT59a gold flagged: month={len(month)} {month} quarter={len(quarter)} {quarter}")
