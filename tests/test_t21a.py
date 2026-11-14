"""T21a: question types (describe / analyze / report / out_of_scope) and the data description document."""
from __future__ import annotations

import duckdb
import pytest

from viqa import prompts
from viqa.bench.cases import BenchCase
from viqa.bench.metrics import summarize
from viqa.bench.runner import _record
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import Answer, ClarifyPlannerOutput, PlannerOutput, SQLCandidate
from viqa.describe import describe_data, document_result
from viqa.executor import execute
from viqa.knowledge.fields import GENERAL_MARK
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.planner import to_plan
from viqa.sqlgen import generate_sql

SALES_DDL = """
CREATE TABLE sales (sale_id INTEGER, store_id INTEGER, amount DOUBLE, channel VARCHAR, note VARCHAR,
                    rating INTEGER);
INSERT INTO sales VALUES
  (1, 1, 10, 'web', NULL, 5), (2, 1, 11, 'web', NULL, 5), (3, 2, 12, 'shop', NULL, 5), (4, 2, 13, 'web', NULL, 5),
  (5, 1, 14, 'shop', NULL, 5), (6, 2, 15, 'web', NULL, 5), (7, 1, 16, 'app', 'x', 4), (8, 1, 17, 'web', NULL, 4),
  (9, 2, 18, 'shop', NULL, 4), (10, 1, 19, 'web', NULL, 4), (11, 2, -500, 'web', NULL, 1),
  (12, 2, 1000, 'web', NULL, 4), (12, 2, 1000, 'web', NULL, 4);
CREATE TABLE stores (store_id INTEGER, city VARCHAR);
INSERT INTO stores VALUES (1, 'Hà Nội'), (2, 'Huế');
"""
SALES_MANIFEST = {
    "tables": {
        "sales": {"primary_key": ["sale_id"], "description_vi": "Giao dịch bán.",
                  "columns": {"amount": "Số tiền", "channel": f"Kênh bán {GENERAL_MARK}", "note": 'Cột "note"'}},
        "stores": {"primary_key": ["store_id"], "description_vi": 'Dữ liệu tải lên từ file "stores.csv"'},
    },
    "foreign_keys": [{"table": "sales", "column": "store_id", "ref_table": "stores", "ref_column": "store_id"}],
    "conventions_vi": ["Doanh thu là tổng amount."],
}


@pytest.fixture()
def sales(tmp_path):
    path = tmp_path / "sales.duckdb"
    con = duckdb.connect(str(path))
    con.execute(SALES_DDL)
    con.close()
    cat = Catalog(path, manifest=SALES_MANIFEST)
    yield cat
    cat.close()


def planner(**updates) -> PlannerOutput:
    values = {
        "question_type": "analyze", "scope_reason": "", "intent": "Đếm", "tables": ["sales"], "metrics": [],
        "dimensions": [], "filters": [], "answer_shape": "other", "suggestions": [],
    }
    values.update(updates)
    return ClarifyPlannerOutput(**values)  # T18c: valid for both planner schemas


def test_planner_prompt_is_neutral_to_any_dataset():
    text = prompts.load("planner")
    # T03b: the Olist-only line made profit questions out of scope on data that has a profit column.
    assert "chỉ có giá bán" not in text and "Olist" not in text and "delivered" not in text
    for kind in ('"describe"', '"analyze"', '"report"', '"out_of_scope"'):
        assert kind in text
    assert "không có cột tương ứng" in text


def test_plan_derives_scope_and_keeps_suggestions_only_for_refusals(sales):
    schema = sales.schema_context()
    refused = to_plan(planner(question_type="out_of_scope", tables=[], suggestions=[" A ", "", "B", "C", "D"]), schema)
    assert refused.in_scope is False and refused.suggestions == ["A", "B", "C"]
    answered = to_plan(planner(suggestions=["Không nên có"], tables=["sales", "ghost"]), schema)
    assert answered.in_scope is True and answered.suggestions == [] and answered.tables == ["sales"]
    for kind in ("describe", "report"):
        assert to_plan(planner(question_type=kind), schema).in_scope is True


def test_sql_prompt_does_not_carry_routing_fields(sales):
    plan = to_plan(planner(question_type="report"), sales.schema_context())
    llm = FakeLLM([SQLCandidate(sql="SELECT 1")])
    generate_sql(llm, "Báo cáo doanh thu", sales.schema_context(), plan)
    user = llm.calls[0][1]["content"]
    assert '"intent": "Đếm"' in user
    assert "question_type" not in user and "suggestions" not in user


def test_profile_counts_nulls_duplicates_outliers_and_skips_keys(sales):
    document = describe_data(sales, sales.schema_context())
    table = next(item for item in document.tables if item.name == "sales")
    columns = {column.name: column for column in table.columns}
    assert table.row_count == 13 and table.duplicate_rows == 1 and table.duplicate_keys == 1
    amount = columns["amount"]
    assert amount.outlier_count == 3 and (amount.outliers_below, amount.outliers_above) == (1, 2)
    assert amount.outlier_bounds == [3.0, 27.0] and amount.min == "-500.0" and amount.max == "1000.0"
    assert columns["rating"].distinct_count == 3 and columns["rating"].outlier_count is None  # a scale, not a measure
    assert columns["sale_id"].is_key and columns["sale_id"].outlier_count is None
    assert columns["store_id"].is_key and columns["store_id"].outlier_count is None  # foreign key
    assert columns["note"].null_count == 12 and round(columns["note"].null_pct, 1) == 92.3
    assert columns["channel"].top_values == ["web", "shop", "app"]
    assert (amount.meaning_source, columns["channel"].meaning_source, columns["note"].meaning_source) == (
        "workspace", "general", "none")
    assert columns["channel"].meaning == "Kênh bán"
    assert next(item for item in document.tables if item.name == "stores").description == ""
    issues = "\n".join(document.issues)
    assert "Khóa chính của bảng sales (sale_id) bị lặp ở 1 dòng." in issues
    assert "Bảng sales có 1 dòng trùng lặp hoàn toàn." in issues
    assert "Cột sales.note thiếu 92,3% giá trị (12 dòng)." in issues
    assert ("Cột sales.amount có 3 giá trị ngoại lai theo quy tắc IQR "
            "(1 giá trị nhỏ hơn 3, 2 giá trị lớn hơn 27).") in issues
    assert document.issues[-1].startswith("6 cột chưa có ý nghĩa")
    assert document.relations == ["sales.store_id → stores.store_id"]
    assert document.conventions == ["Doanh thu là tổng amount."]
    assert document.summary[0] == "Dữ liệu gồm 2 bảng, tổng 15 dòng và 8 cột."
    assert "Bảng sales: 13 dòng, 6 cột; Giao dịch bán." in document.summary


def test_profile_only_the_asked_tables(sales):
    document = describe_data(sales, sales.schema_context(), ["stores", "ghost"])
    assert [table.name for table in document.tables] == ["stores"]
    assert document.summary[0].startswith("Phần dữ liệu được hỏi gồm 1 bảng")
    assert [table.name for table in describe_data(sales, sales.schema_context(), ["ghost"]).tables] == [
        "sales", "stores"]


def test_describe_question_returns_the_document_without_sql(sales):
    llm = FakeLLM([planner(question_type="describe", tables=[])])
    events = list(Pipeline(sales, llm, Settings(planner=True, knowledge=False)).stream("Mô tả dữ liệu này"))
    assert [event.type for event in events] == ["schema", "plan", "document", "done"]
    assert len(llm.calls) == 1
    answer = Answer.model_validate(events[-1].payload["answer"])
    assert answer.sql is None and answer.attempts == [] and answer.document is not None
    assert answer.result is not None and answer.result.columns[:2] == ["bang", "cot"]
    assert answer.result.row_count == 8
    assert events[2].payload == {"tables": ["sales", "stores"], "issues": len(answer.document.issues)}


def test_report_question_still_runs_as_an_analysis(sales):
    llm = FakeLLM([planner(question_type="report"), SQLCandidate(sql="SELECT SUM(amount) AS s FROM sales")])
    events = list(Pipeline(sales, llm, Settings(planner=True, knowledge=False)).stream("Viết báo cáo doanh thu"))
    assert [event.type for event in events] == ["schema", "plan", "sql", "result", "done"]


def test_api_records_question_type_and_document(catalog, monkeypatch, tmp_path):
    from tests.test_api_app import create_session, events, make_client

    def factory(_):
        return FakeLLM([planner(question_type="describe", tables=["products"])])

    settings = Settings(row_limit=100, max_repairs=1, planner=True, knowledge=False)
    with make_client(catalog, monkeypatch, tmp_path, factory, settings=settings) as client:
        sid = create_session(client)
        stream = events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Bảng sản phẩm gồm những gì?"}))
    assert [name for name, _ in stream] == ["schema", "plan", "document", "answer", "end"]
    assert stream[1][1]["question_type"] == "describe"
    record = stream[-2][1]
    assert record["question_type"] == "describe" and record["status"] == "ok"
    assert record["tables_used"] == ["products"] and record["sql"] is None
    assert record["document"]["tables"][0]["name"] == "products"
    assert [column["name"] for column in record["columns"]][:2] == ["bang", "cot"]


def test_bench_counts_a_describe_route_as_not_executed(catalog, tmp_path):
    case = BenchCase(id="c1", question="q", group="single_table", split="dev", gold_sql="SELECT COUNT(*) FROM products")
    document = describe_data(catalog, catalog.schema_context(), ["products"])
    answer = Answer(question="q", plan=to_plan(planner(question_type="describe"), catalog.schema_context()),
                    document=document, result=document_result(document))
    gold = execute(catalog, case.gold_sql, 100, 10)
    record = _record(case, answer, gold, 1)
    assert record.executed is False and record.correct is False and record.question_type_pred == "describe"
    path = tmp_path / "cases.jsonl"
    path.write_text(record.model_dump_json() + "\n", encoding="utf-8")
    assert summarize(path)["overall"]["n_describe_pred"] == 1


def test_one_sided_outliers_are_stated_once_in_vietnamese_number_style():
    from viqa.contracts import ColumnProfile, TableProfile
    from viqa.describe import _issues

    column = ColumnProfile(name="price", duckdb_type="DOUBLE", kind="num", meaning="Giá", meaning_source="workspace",
                           outlier_count=4551, outliers_above=4551, outlier_bounds=[-2100.0, 4300.4])
    issues = _issues([TableProfile(name="items", row_count=10000, columns=[column])])
    assert issues == ["Cột items.price có 4.551 giá trị lớn hơn 4.300 (ngoại lai theo quy tắc IQR)."]
