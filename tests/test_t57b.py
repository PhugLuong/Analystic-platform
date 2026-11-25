from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
import yaml

from tests.test_t05b import planner_output
from tests.test_t34 import column_info, load, values
from viqa import prompts
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import AnalysisPlan, Answer, SQLCandidate
from viqa.executor import execute
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.resultshape import grouping_cue, ranking_metric_missing

# --- A1. grouping cue ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("question", [
    "Với mỗi loại cơ sở, doanh thu là bao nhiêu?",
    "Giá trị trung bình lương theo từng phòng ban",
    "Chi phí khác nhau thế nào giữa các vị trí?",
    "Mỗi khu vực chiếm bao nhiêu phần trăm doanh thu?",
])
def test_grouping_cue_found(question):
    assert grouping_cue(question)


@pytest.mark.parametrize("question", [
    "Doanh số trung bình mỗi nhà hàng là bao nhiêu?",
    "Mỗi khách hàng chỉ tính một lần, có bao nhiêu khách?",
    "Doanh thu theo thời gian ra sao?",
    "Doanh thu quý này so với cùng kỳ năm trước",
    "Mỗi vụ trung bình có bao nhiêu người bị thương?",
])
def test_grouping_cue_not_found(question):
    assert grouping_cue(question) is None


def test_grouping_cue_names_the_item():
    assert grouping_cue("Lương trung bình theo từng phòng ban") == "phòng ban"


def _run(catalog, question, sql, plan, *more, repairs=1):
    llm = FakeLLM([planner_output(**plan), SQLCandidate(sql=sql), *more])
    settings = Settings(planner=True, shape_check=True, max_repairs=repairs)
    return Pipeline(catalog, llm, settings).run(question), llm


def test_one_numeric_row_for_grouped_question_is_rejected(catalog):
    good = SQLCandidate(sql="SELECT department_id, COUNT(*) AS n FROM products GROUP BY 1")
    plan = {"answer_shape": "comparison", "dimensions": []}
    bad = "SELECT COUNT(*) AS n FROM products"
    answer, _ = _run(catalog, "Số sản phẩm theo từng phòng ban", bad, plan, good)
    assert answer.attempts[0].shape_rejected and "GROUP BY phòng ban" in answer.attempts[0].error
    assert answer.result.row_count == 2


def test_one_row_comparison_without_cue_is_kept(catalog):
    plan = {"answer_shape": "comparison", "dimensions": ["năm"]}
    one = "SELECT COUNT(*) AS a, COUNT(*) + 1 AS b FROM products"
    answer, llm = _run(catalog, "So sánh doanh thu 2017 và 2018", one, plan)
    assert not answer.attempts[0].shape_rejected and len(llm.calls) == 2


def test_single_value_is_never_checked_for_grouping(catalog):
    plan = {"answer_shape": "single_value"}
    answer, _ = _run(catalog, "Tổng số sản phẩm là bao nhiêu", "SELECT COUNT(*) FROM products", plan)
    assert not answer.attempts[0].shape_rejected


# --- A2. ranking metric ------------------------------------------------------------------------------------------

def test_ranking_without_metric_column(catalog):
    plan = {"answer_shape": "ranking", "dimensions": []}
    bad = "SELECT product_name FROM products GROUP BY product_name ORDER BY COUNT(*) DESC"
    good = SQLCandidate(
        sql="SELECT product_name, COUNT(*) AS n FROM products GROUP BY product_name ORDER BY COUNT(*) DESC")
    answer, _ = _run(catalog, "Sản phẩm xếp theo mã", bad, plan, good)
    assert answer.attempts[0].shape_rejected and "ORDER BY" in answer.attempts[0].error
    answer, llm = _run(catalog, "Sản phẩm xếp theo mã", good.sql, plan)
    assert not answer.attempts[0].shape_rejected and len(llm.calls) == 2


def test_ranking_metric_missing_unit():
    text = ["VARCHAR"]
    assert ranking_metric_missing("SELECT n FROM t GROUP BY n ORDER BY SUM(sales) DESC", text) == "SUM(sales)"
    assert ranking_metric_missing("SELECT n FROM t ORDER BY sales DESC", text) == "sales"
    both = ["VARCHAR", "BIGINT"]
    assert ranking_metric_missing("SELECT n, SUM(s) AS total FROM t GROUP BY n ORDER BY total DESC", both) is None
    assert ranking_metric_missing("SELECT n FROM t ORDER BY n", text) is None
    assert ranking_metric_missing("SELECT n FROM t ORDER BY 1", text) is None
    real = {"sales": "DOUBLE", "product_id": "INTEGER", "order_date": "DATE", "name": "VARCHAR",
            "subscribers": "BIGINT"}
    top = "SELECT n FROM t ORDER BY {} LIMIT 5"
    assert ranking_metric_missing(top.format("sales DESC"), text, real) == "sales"  # 1: ranking, numeric column
    assert ranking_metric_missing(top.format("subscribers DESC"), text, real, "list") == "subscribers"  # 2
    assert ranking_metric_missing(top.format("product_id"), text, real, "list") is None  # 3: code-like
    assert ranking_metric_missing(top.format("product_id DESC"), text, real, "ranking") is None
    assert ranking_metric_missing(top.format("order_date DESC"), text, real, "list") is None  # 4: date
    assert ranking_metric_missing(top.format("sales"), text, real, "list") is None  # ascending list: plain sort
    assert ranking_metric_missing(top.format("name"), text, real) is None
    with_metric = ["VARCHAR", "DOUBLE"]
    assert ranking_metric_missing("SELECT n, sales FROM t ORDER BY sales DESC", with_metric, real) is None  # 5
    assert ranking_metric_missing("SELECT n FROM t ORDER BY sales DESC", both) is None


# --- A3. count without LIMIT -------------------------------------------------------------------------------------

def test_requested_count_without_limit(catalog):
    plan = {"answer_shape": "list", "dimensions": []}
    sql = "SELECT product_name FROM order_products JOIN products USING (product_id)"  # 5 rows
    answer, _ = _run(catalog, "Hai sản phẩm nào được mua nhất", sql, plan, SQLCandidate(sql=sql + " LIMIT 2"))
    assert answer.attempts[0].shape_rejected and "LIMIT 2" in answer.attempts[0].error
    answer, llm = _run(catalog, "Những sản phẩm nào phổ biến nhất", sql, plan)
    assert not answer.attempts[0].shape_rejected and len(llm.calls) == 2


# --- A4. time labels ---------------------------------------------------------------------------------------------

@pytest.fixture()
def dated(tmp_path):
    def build(dates):
        path = tmp_path / f"d{len(dates)}_{dates[0]}.duckdb"
        con = duckdb.connect(str(path))
        con.execute("CREATE TABLE sales (d DATE, amount INTEGER)")
        for day in dates:
            con.execute("INSERT INTO sales VALUES (?, 5)", [day])
        con.close()
        return Catalog(path)
    return build


def _shape(cat, question, sql, shape="trend"):
    plan = AnalysisPlan(**{**planner_output(answer_shape=shape).model_dump(), "question_type": "analyze"})
    answer = Answer(question=question, plan=plan)
    pipe = Pipeline(cat, FakeLLM([]), Settings(planner=True, shape_check=True))
    result = execute(cat, sql, 100, 5)
    assert result.error is None, result.error
    return pipe._shape_error(answer, result.row_count, result, sql)


def test_weekday_number_label(dated):
    cat = dated(["2022-01-03", "2022-01-04"])
    bad = "SELECT dayofweek(d) AS dow, SUM(amount) AS s FROM sales GROUP BY dayofweek(d)"
    assert "dayname" in _shape(cat, "Doanh thu theo thứ trong tuần", bad)
    good = "SELECT dayname(d) AS ten, dayofweek(d) AS dow, SUM(amount) AS s FROM sales GROUP BY 1, 2"
    assert _shape(cat, "Doanh thu theo thứ trong tuần", good) is None
    for variant in ("isodow(d)", "EXTRACT(dow FROM d)", "strftime(d, '%w')"):
        sql = f"SELECT {variant} AS k, SUM(amount) AS s FROM sales GROUP BY 1"
        assert "dayname" in _shape(cat, "Doanh thu theo thứ trong tuần", sql), variant


def test_month_number_merges_years(dated):
    two = dated(["2021-01-15", "2022-02-20", "2022-03-01"])
    sql = "SELECT month(d) AS m, SUM(amount) AS s FROM sales GROUP BY month(d) ORDER BY m"
    assert "date_trunc" in _shape(two, "Doanh thu theo từng tháng", sql)
    assert _shape(two, "Doanh thu của các tháng trong năm", sql) is None
    one = dated(["2022-01-15", "2022-12-31"])
    assert _shape(one, "Doanh thu theo từng tháng", sql) is None
    both = "SELECT year(d) AS y, month(d) AS m, SUM(amount) AS s FROM sales GROUP BY 1, 2"
    assert _shape(two, "Doanh thu theo từng tháng", both) is None
    trunc = "SELECT date_trunc('month', d) AS m, SUM(amount) AS s FROM sales GROUP BY 1"
    assert _shape(two, "Doanh thu theo từng tháng", trunc) is None


# --- C. m/d/Y dates on import --------------------------------------------------------------------------------------

def test_month_first_dates_with_and_without_time(tmp_path):
    con, table, meta = load(tmp_path, "a.csv", "Mã,Ngày\nA,3/25/2022 19:19\nB,12/31/2021 08:05\n")
    assert column_info(con, table)["ngay"] == "TIMESTAMP"
    assert str(values(con, table, "ngay")[0]) == "2022-03-25 19:19:00"
    assert "tháng/ngày/năm" in meta["columns"]["ngay"]
    con, table, _ = load(tmp_path / "b", "a.csv", "Mã,Ngày\nA,3/25/2022\nB,12/31/2021\n")
    assert column_info(con, table)["ngay"] == "DATE"
    assert [str(v) for v in values(con, table, "ngay")] == ["2022-03-25", "2021-12-31"]


def test_day_first_and_ambiguous_dates_stay_day_first(tmp_path):
    con, table, meta = load(tmp_path, "a.csv", "Mã,Ngày\nA,25/03/2022\nB,01/02/2022\n")
    assert [str(v) for v in values(con, table, "ngay")] == ["2022-03-25", "2022-02-01"]
    con, table, meta = load(tmp_path / "c", "a.csv", "Mã,Ngày\nA,25/3/2022 7:30\nB,1/2/2022 8:00\n")
    assert [str(v) for v in values(con, table, "ngay")] == ["2022-03-25 07:30:00", "2022-02-01 08:00:00"]
    assert "ngày/tháng/năm" in meta["columns"]["ngay"]
    con, table, _ = load(tmp_path / "b", "a.csv", "Mã,Ngày\nA,03/04/2022\nB,05/06/2022\n")
    assert [str(v) for v in values(con, table, "ngay")] == ["2022-04-03", "2022-06-05"]


def test_ambiguous_dates_with_time_pick_day_first(tmp_path):
    con, table, meta = load(tmp_path, "a.csv", "Mã,Ngày\nA,3/4/2022 7:30\nB,5/6/2022 8:00\n")
    assert [str(v) for v in values(con, table, "ngay")] == ["2022-04-03 07:30:00", "2022-06-05 08:00:00"]
    assert "ngày/tháng/năm" in meta["columns"]["ngay"]


def test_mixed_orders_stay_text(tmp_path):
    con, table, _ = load(tmp_path, "a.csv", "Mã,Ngày\nA,25/03/2022\nB,03/25/2022\n")
    assert column_info(con, table)["ngay"] == "VARCHAR"


# --- B. prompt rules ----------------------------------------------------------------------------------------------

def test_sql_prompt_has_the_new_rules():
    text = prompts.render("sql", schema="S", examples="")
    for keyword in ("arg_min", "arg_max", "phần trăm thay đổi", "UNION ALL"):
        assert keyword in text


# --- vòng 2: strong cue for single_value, weekday alias through a subquery ---------------------------------------

BENCH = Path(__file__).resolve().parents[1] / "bench"


def _bench_cases():
    found = []

    def walk(node):
        if isinstance(node, dict):
            if "question" in node and "id" in node:
                found.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for path in sorted(BENCH.rglob("cases*.yaml")):
        walk(yaml.safe_load(path.read_text(encoding="utf-8")))
    return found


def test_strong_cue_accepts_the_grouped_single_value_questions():
    assert grouping_cue("Giá trị trung bình theo từng phòng ban là bao nhiêu?", strong=True) == "phòng ban"
    assert grouping_cue("Với mỗi loại cơ sở, lượng điện trung bình là bao nhiêu?", strong=True) == "loại cơ sở"
    assert grouping_cue("Doanh thu theo thời gian", strong=True) is None
    assert grouping_cue("Doanh thu theo kênh", strong=True) is None  # a bare "theo X" is not strong
    assert grouping_cue("Doanh thu theo kênh") == "kênh"


def test_strong_cue_ignores_ever_and_per_unit_phrases():
    ids = {"rw30", "rw31", "rw32", "mt20", "d2_16", "vs11", "vd13", "rw57"}
    cases = {case["id"]: case["question"] for case in _bench_cases() if case["id"] in ids}
    assert set(cases) == ids
    for case_id, question in cases.items():
        assert grouping_cue(question, strong=True) is None, case_id


def test_strong_cue_is_silent_for_every_bench_question_without_group_by():
    checked = 0
    for case in _bench_cases():
        gold = str(case.get("gold_sql") or "")
        if gold and "group by" not in gold.lower():
            checked += 1
            assert grouping_cue(str(case["question"]), strong=True) is None, case["id"]
    assert checked > 50


def test_ever_before_a_verb_is_not_a_grouping():
    assert grouping_cue("Có bao nhiêu khách hàng từng đặt đơn?") is None
    assert grouping_cue("Có bao nhiêu khách chưa từng mua?") is None
    assert grouping_cue("Từng phòng ban có bao nhiêu nhân viên?") == "phòng ban"  # at the start it is a cue


def test_single_value_with_strong_cue_and_one_numeric_row_is_rejected(catalog):
    plan = {"answer_shape": "single_value"}
    good = SQLCandidate(sql="SELECT department_id, COUNT(*) AS n FROM products GROUP BY 1")
    answer, _ = _run(catalog, "Số sản phẩm theo từng phòng ban là bao nhiêu?", "SELECT COUNT(*) FROM products",
                     plan, good)
    assert answer.attempts[0].shape_rejected and "GROUP BY phòng ban" in answer.attempts[0].error
    answer, llm = _run(catalog, "Có bao nhiêu sản phẩm từng được mua?", "SELECT COUNT(*) FROM products", plan)
    assert not answer.attempts[0].shape_rejected and len(llm.calls) == 2


def test_weekday_number_through_a_subquery_alias(dated):
    cat = dated(["2022-01-02", "2022-01-03", "2022-01-04", "2022-01-05"])  # T59a: a Sunday, so the WHERE keeps a row
    nested = ("SELECT day_of_week, AVG(amount) AS a FROM (SELECT strftime(d, '%w') AS day_of_week, amount FROM sales) "
              "GROUP BY day_of_week")
    assert "dayname" in _shape(cat, "Doanh thu trung bình theo thứ", nested)
    named = ("SELECT day_of_week, AVG(amount) AS a FROM (SELECT dayname(d) AS day_of_week, amount FROM sales) "
             "GROUP BY day_of_week")
    assert _shape(cat, "Doanh thu trung bình theo thứ", named) is None
    where_only = "SELECT amount, COUNT(*) AS n FROM sales WHERE dayofweek(d) IN (0, 6) GROUP BY amount"
    assert _shape(cat, "Các ngày cuối tuần có bao nhiêu đơn", where_only) is None
