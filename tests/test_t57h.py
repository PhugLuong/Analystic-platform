from __future__ import annotations

import re

import duckdb
import pytest

from tests.test_t57b import _bench_cases
from viqa.pipeline import Pipeline
from viqa.resultshape import month_number_dates

MONTH_SQL = "SELECT month(order_purchase_timestamp) AS m, COUNT(*) FROM orders GROUP BY 1"


@pytest.mark.parametrize("question", [
    "Gộp tất cả các năm, mỗi tháng từ tháng 1 đến tháng 12 có bao nhiêu đơn?",
    "Gộp các năm lại, mỗi tháng có bao nhiêu đơn?",
    "Gộp mọi năm, số đơn mỗi tháng?",
    "Gộp năm lại thì mỗi tháng có bao nhiêu đơn?",
    "Số đơn mỗi tháng, bất kể năm nào?",
    "Số đơn mỗi tháng, không phân biệt năm",
    "Số đơn mỗi tháng, không kể năm",
    "Số đơn từ tháng 1 đến tháng 12",
    "Số đơn từ tháng 1 tới tháng 12",
    "Từ tháng 1 … tháng 12 mỗi tháng bao nhiêu đơn?",
    "Mỗi tháng trong năm có bao nhiêu đơn?",
    "Tháng nào trong năm có nhiều đơn nhất?",
    "Orders per month of year",
    "Orders per month across all years",
    "Orders per month regardless of year",
    "GỘP TẤT CẢ CÁC NĂM, mỗi tháng bao nhiêu đơn?",
])
def test_month_of_year_wording_is_exempt(question):
    assert month_number_dates(MONTH_SQL, question) == []


@pytest.mark.parametrize("question", [
    "Số đơn theo từng tháng?",
    "Doanh thu theo tháng?",
    "Mỗi tháng có bao nhiêu đơn?",
    "Số đơn hằng tháng?",
])
def test_plain_month_wording_is_still_blocked(question):
    assert month_number_dates(MONTH_SQL, question)


def test_weekday_hint_sql_runs_on_duckdb():
    pipe = Pipeline.__new__(Pipeline)
    sql = "SELECT dayofweek(d) AS dow FROM t GROUP BY dayofweek(d)"
    hint = pipe._time_label_error("Doanh thu theo thứ", sql)
    assert hint
    template = re.search(r"`([^`]+)`", hint).group(1)
    query = template.replace("…", "SUM(amount) AS s").replace("cột_ngày", "d")
    head, rest = query.split(" GROUP BY ", 1)
    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT DATE '2022-01-03' + CAST(i AS INTEGER) AS d, 1 AS amount FROM range(14) r(i)")
    rows = con.execute(f"{head} FROM t GROUP BY {rest}").fetchall()
    assert len(rows) == 7
    assert {r[0] for r in rows} == {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"}


def test_bench_gold_month_groups_are_not_blocked():
    checked = 0
    violations = []
    for case in _bench_cases():
        gold = str(case.get("gold_sql") or "")
        if not gold:
            continue
        checked += 1
        if month_number_dates(gold, str(case["question"])):
            violations.append(case["id"])
    assert checked > 50
    assert not violations, violations
