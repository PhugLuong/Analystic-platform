from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from viqa.bench.cases import load_cases
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import ColumnInfo, ForeignKey, SchemaContext, SQLCandidate, TableInfo
from viqa.knowledge import KnowledgeStore
from viqa.knowledge.store import BUILTIN_DIR
from viqa.llm import FakeLLM
from viqa.manifest import load_manifest
from viqa.pipeline import Pipeline
from viqa.sqllint import lint

ROOT = Path(__file__).resolve().parents[1]


def _olist_schema() -> SchemaContext:
    manifest = load_manifest(ROOT / "bench" / "retail" / "manifest.yaml")
    tables = [
        TableInfo(name=name, primary_key=info.get("primary_key", []),
                  columns=[ColumnInfo(name=col, dtype="VARCHAR") for col in info.get("columns", {})])
        for name, info in manifest["tables"].items()
    ]
    return SchemaContext(tables=tables, foreign_keys=[ForeignKey(**fk) for fk in manifest["foreign_keys"]])


OLIST = _olist_schema()
CASES = load_cases(ROOT / "bench" / "retail" / "cases.yaml")


def _superstore() -> SchemaContext:
    def table(name: str, *cols: str) -> TableInfo:
        return TableInfo(name=name, columns=[ColumnInfo(name=c, dtype="VARCHAR") for c in cols])

    return SchemaContext(
        tables=[table("central", "row_id", "product_id", "region", "sales"),
                table("product", "product_id", "region", "name")],
        foreign_keys=[ForeignKey(table="central", column="product_id", ref_table="product", ref_column="product_id",
                                 columns=["product_id", "region"], ref_columns=["product_id", "region"])],
    )


def _msg(finding):
    return finding.message if finding else None


def test_wrong_join_keys_are_flagged():
    mt20 = ("SELECT AVG(r.review_score) FROM customers c JOIN order_reviews r ON c.customer_id = r.order_id")
    message = _msg(lint(mt20, OLIST, "Điểm đánh giá trung bình của khách hàng"))
    assert message and "customers.customer_id = order_reviews.order_id" in message and "không khớp khóa nào" in message
    mt05 = "SELECT COUNT(*) FROM customers WHERE customer_unique_id IN (SELECT customer_id FROM orders)"
    message = _msg(lint(mt05, OLIST, "Số khách hàng có đơn"))
    assert message and "customers.customer_unique_id = orders.customer_id" in message
    assert "Các khóa nối hợp lệ liên quan" in message and "Viết lại truy vấn nối" in message


def test_attribute_comparison_that_is_not_a_join_is_ignored():
    sql = ("SELECT 1 FROM sellers s, customers c WHERE s.seller_state = c.customer_state")
    assert lint(sql, OLIST, "x") is None


def test_same_name_columns_join_even_without_a_declared_foreign_key():
    sql = "SELECT 1 FROM order_payments p JOIN order_reviews r ON p.order_id = r.order_id"
    assert lint(sql, OLIST, "x") is None


def test_aliases_are_resolved_and_where_equalities_count():
    sql = "SELECT 1 FROM customers a, order_reviews b WHERE a.customer_id = b.order_id"
    assert lint(sql, OLIST, "x") is not None
    assert lint("SELECT 1 FROM orders o JOIN order_items i ON o.order_id = i.order_id", OLIST, "x") is None
    self_join = "SELECT 1 FROM orders a JOIN orders b ON a.customer_id = b.order_id"
    assert lint(self_join, OLIST, "x") is None


def test_unparseable_sql_and_schema_without_foreign_keys_give_none():
    assert lint("SELEC FROM ((", OLIST, "x") is None
    bare = SchemaContext(tables=OLIST.tables)
    assert lint("SELECT 1 FROM customers c JOIN order_reviews r ON c.customer_id = r.order_id", bare, "x") is None


@pytest.mark.parametrize("case", [c for c in CASES if c.gold_sql], ids=lambda c: c.id)
def test_gold_sql_is_never_flagged(case):
    assert lint(case.gold_sql, OLIST, case.question) is None


def test_unrequested_status_filter():
    st13 = "SELECT COUNT(*) FROM orders o WHERE o.order_status = 'delivered'"
    message = _msg(lint(st13, OLIST, "Có bao nhiêu đơn được trả góp 3 kỳ?"))
    assert message and message.startswith("Truy vấn lọc orders.order_status theo trạng thái")
    assert lint(st13, OLIST, "Doanh thu theo tháng") is None
    assert lint("SELECT COUNT(*) FROM orders WHERE order_status = 'canceled'", OLIST, "Đếm đơn bị hủy") is None
    assert lint("SELECT COUNT(*) FROM orders WHERE order_status = 'canceled'", OLIST, "Đếm đơn canceled") is None
    in_list = "SELECT COUNT(*) FROM orders WHERE order_status NOT IN ('canceled', 'unavailable')"
    assert lint(in_list, OLIST, "Có bao nhiêu đơn hàng?") is not None


def test_ban_matches_whole_word_only():
    sql = "SELECT COUNT(*) FROM orders WHERE order_status = 'delivered'"
    assert lint(sql, OLIST, "Số đơn theo bang") is not None
    assert lint(sql, OLIST, "Số đơn trên bàn làm việc") is not None
    assert lint(sql, OLIST, "Sản phẩm bán nhiều nhất") is None
    assert lint(sql, OLIST, "San pham ban nhieu nhat") is None


def test_composite_key_must_be_complete():
    schema = _superstore()
    partial = "SELECT SUM(c.sales) FROM central c JOIN product p ON c.product_id = p.product_id"
    message = _msg(lint(partial, schema, "Tổng doanh thu"))
    assert message == (
        "Phép nối central với product phải đủ: central.product_id = product.product_id "
        "AND central.region = product.region."
    )
    full = partial + " AND c.region = p.region"
    assert lint(full, schema, "Tổng doanh thu") is None


GOOD = "SELECT COUNT(*) AS n FROM orders"
BAD = "SELECT COUNT(*) AS n FROM orders WHERE order_status = 'delivered'"
LINT_QUESTION = "Có bao nhiêu đơn hàng?"


@pytest.fixture()
def catalog(tmp_path):
    path = tmp_path / "status.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE orders (order_id INTEGER, order_status VARCHAR);"
                "INSERT INTO orders VALUES (1, 'delivered'), (2, 'canceled'), (3, 'shipped')")
    con.close()
    cat = Catalog(str(path))
    yield cat
    cat.close()


def _run(catalog, scripted, **settings):
    llm = FakeLLM([SQLCandidate(sql=s) for s in scripted])
    base = dict(max_repairs=2, row_limit=100, query_timeout_s=5, planner=False)
    base.update(settings)
    answer = Pipeline(catalog, llm, Settings(**base)).run(LINT_QUESTION)
    return answer, llm


def test_pipeline_repairs_once_with_the_lint_message(catalog):
    answer, llm = _run(catalog, [BAD, GOOD])
    assert answer.sql == GOOD and answer.error is None
    assert [a.stage for a in answer.attempts] == ["initial", "repair"]
    assert answer.attempts[0].lint_rejected and answer.attempts[0].stage == "initial"
    assert not answer.attempts[1].lint_rejected
    assert len(llm.calls) == 2 and "Truy vấn lọc orders.order_status" in llm.calls[1][0]["content"]


def test_pipeline_runs_anyway_with_warning_when_repair_is_still_linted(catalog):
    answer, llm = _run(catalog, [BAD, BAD + " AND 1 = 1", GOOD])
    assert answer.result is not None and answer.error is None
    assert answer.sql == BAD + " AND 1 = 1"
    assert sum(a.lint_rejected for a in answer.attempts) == 1
    assert len(llm.calls) == 2  # exactly one lint-caused repair
    assert answer.warnings == ["Truy vấn có lọc theo trạng thái mà câu hỏi không nêu; hãy kiểm lại phạm vi số liệu."]


def test_pipeline_no_lint_when_no_repairs_or_switch_off(catalog):
    for extra in ({"max_repairs": 0}, {"sql_lint": False}):
        answer, llm = _run(catalog, [BAD], **extra)
        assert answer.sql == BAD and len(llm.calls) == 1
        assert not any(a.lint_rejected for a in answer.attempts) and answer.warnings == []


def test_sql_lint_switch_from_environment(monkeypatch):
    assert Settings().sql_lint is True
    monkeypatch.setenv("VIQA_SQL_LINT", "0")
    assert Settings().sql_lint is False


def test_dong_nghia_has_bang_line():
    body = KnowledgeStore(BUILTIN_DIR, None).get("ban_le/dong_nghia").body
    assert "Bang" in body and "tiểu bang" in body and "customer_state" in body
