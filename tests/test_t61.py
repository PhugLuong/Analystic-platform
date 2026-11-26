"""T61: SUM of a lookup attribute over event rows is not a fan-out, a one-row result keeps its label, and a text
that lost its Vietnamese marks is dropped."""
from __future__ import annotations

import os
from pathlib import Path

import duckdb
import pytest

from viqa.bench.cases import load_cases
from viqa.catalog import Catalog
from viqa.chart import recommend_chart
from viqa.contracts import (
    AnalysisPlan,
    ColumnInfo,
    ExecutionResult,
    ForeignKey,
    InsightOutputV2,
    SchemaContext,
    TableInfo,
)
from viqa.fanout import check_fanout
from viqa.insight import compute_facts, missing_diacritics, numbers_supported
from viqa.insight_v3 import write_insight_v3
from viqa.llm import FakeLLM
from viqa.manifest import load_manifest
from viqa.report import check_markdown

ROOT = Path(__file__).resolve().parents[1]


def _table(name: str, cols: list[str], pk: list[str]) -> TableInfo:
    return TableInfo(name=name, columns=[ColumnInfo(name=c, dtype="INTEGER") for c in cols], primary_key=pk)


# ---- 1, 2: fan-out ---------------------------------------------------------------------------------------------------

BRIDGE = SchemaContext(
    tables=[_table("orders", ["order_id"], ["order_id"]),
            _table("lines", ["order_id", "product_id"], ["order_id", "product_id"]),
            _table("prices", ["product_id", "price"], ["product_id"])],
    foreign_keys=[ForeignKey(table="lines", column="order_id", ref_table="orders", ref_column="order_id"),
                  ForeignKey(table="lines", column="product_id", ref_table="prices", ref_column="product_id")])
DETAIL = SchemaContext(
    tables=[_table("orders", ["order_id", "total"], ["order_id"]),
            _table("items", ["order_id", "item_no"], ["order_id", "item_no"])],
    foreign_keys=[ForeignKey(table="items", column="order_id", ref_table="orders", ref_column="order_id")])


@pytest.fixture()
def con():
    db = duckdb.connect()
    db.execute("CREATE TABLE orders (order_id INTEGER, total INTEGER)")
    db.execute("INSERT INTO orders VALUES (1, 10), (2, 20)")
    db.execute("CREATE TABLE lines (order_id INTEGER, product_id INTEGER)")
    db.execute("INSERT INTO lines VALUES (1, 1), (2, 1), (2, 2)")
    db.execute("CREATE TABLE prices (product_id INTEGER, price INTEGER)")
    db.execute("INSERT INTO prices VALUES (1, 5), (2, 7)")
    db.execute("CREATE TABLE items (order_id INTEGER, item_no INTEGER)")
    db.execute("INSERT INTO items VALUES (1, 1), (1, 2), (2, 1)")
    yield db
    db.close()


def test_sum_of_a_lookup_price_over_bridge_rows_is_not_flagged(con):
    sql = "SELECT SUM(p.price) FROM prices p JOIN lines l ON l.product_id = p.product_id"
    assert check_fanout(sql, BRIDGE, con) is None
    assert check_fanout(sql.replace("SUM", "AVG"), BRIDGE, con) is not None


def test_sum_over_a_true_detail_table_is_still_flagged_with_the_price_hint(con):
    finding = check_fanout("SELECT SUM(o.total) FROM orders o JOIN items i ON i.order_id = o.order_id", DETAIL, con)
    assert finding is not None
    assert "đơn giá" in finding.message and finding.message.endswith("giữ nguyên truy vấn.")


def test_a_bridge_without_a_key_and_a_lookup_found_by_data_are_exempt(con):
    no_key = SchemaContext(
        tables=[_table("lines", ["order_id", "product_id"], []), _table("prices", ["product_id", "price"], [])],
        foreign_keys=[])
    sql = "SELECT SUM(p.price) FROM prices p JOIN lines l ON l.product_id = p.product_id"
    assert check_fanout(sql, no_key, con) is None  # product_id is unique in prices (probe); lines has no key


def test_old_olist_style_payment_times_items_is_still_flagged(con):
    con.execute("CREATE TABLE order_items (order_id INTEGER, order_item_id INTEGER, price INTEGER)")
    con.execute("INSERT INTO order_items VALUES (1, 1, 5), (1, 2, 6)")
    con.execute("CREATE TABLE order_payments (order_id INTEGER, payment_sequential INTEGER, value INTEGER)")
    con.execute("INSERT INTO order_payments VALUES (1, 1, 5), (1, 2, 6)")
    schema = SchemaContext(
        tables=[_table("order_items", ["order_id", "order_item_id", "price"], ["order_id", "order_item_id"]),
                _table("order_payments", ["order_id", "payment_sequential", "value"],
                       ["order_id", "payment_sequential"])],
        foreign_keys=[ForeignKey(table="order_payments", column="order_id", ref_table="order_items",
                                 ref_column="order_id")])
    sql = "SELECT SUM(i.price) FROM order_items i JOIN order_payments p ON p.order_id = i.order_id"
    assert check_fanout(sql, schema, con) is not None


# ---- indirect: the lookup and the events meet on the same key through a middle table --------------------------------

CHAIN = SchemaContext(
    tables=[_table("departments", ["department_id"], ["department_id"]),
            _table("products", ["product_id", "department_id"], ["product_id"]),
            _table("prices", ["product_id", "price"], ["product_id"]),
            _table("lines", ["order_id", "product_id"], ["order_id", "product_id"])],
    foreign_keys=[ForeignKey(table="lines", column="order_id", ref_table="orders", ref_column="order_id"),
                  ForeignKey(table="lines", column="product_id", ref_table="prices", ref_column="product_id")])
OWNER_SQL = ("SELECT t1.department_id, SUM(t3.price * 1) AS total FROM departments AS t1 "
             "JOIN products AS t2 ON t1.department_id = t2.department_id "
             "JOIN lines AS t4 ON t2.product_id = t4.product_id "
             "JOIN prices AS t3 ON t2.product_id = t3.product_id GROUP BY t1.department_id")


def test_indirect_join_on_the_same_key_is_not_flagged_for_sum(con):
    con.execute("CREATE TABLE departments (department_id INTEGER)")
    con.execute("INSERT INTO departments VALUES (1), (2)")
    con.execute("CREATE TABLE products (product_id INTEGER, department_id INTEGER)")
    con.execute("INSERT INTO products VALUES (1, 1), (2, 2)")
    assert check_fanout(OWNER_SQL, CHAIN, con) is None
    assert check_fanout(OWNER_SQL.replace("SUM(", "AVG("), CHAIN, con) is not None


def test_indirect_true_detail_is_still_flagged(con):
    con.execute("CREATE TABLE shipments (order_id INTEGER)")
    con.execute("INSERT INTO shipments VALUES (1), (2)")
    schema = SchemaContext(
        tables=[*DETAIL.tables, _table("shipments", ["order_id"], ["order_id"])], foreign_keys=DETAIL.foreign_keys)
    sql = ("SELECT SUM(o.total) FROM orders o JOIN shipments s ON s.order_id = o.order_id "
           "JOIN items i ON i.order_id = s.order_id")
    assert check_fanout(sql, schema, con) is not None


# ---- 4: gold scan ----------------------------------------------------------------------------------------------------

DATA = Path(os.environ.get("VIQA_EXT_DATA", ROOT.parent / "data"))
OLIST_DB = Path(os.environ.get("VIQA_OLIST_DB", DATA / "olist.duckdb"))
VNSTORE_DB = Path(os.environ.get("VIQA_VNSTORE_DB", DATA / "vnstore.duckdb"))


def _flagged(db: Path, manifest: Path, files: list[Path]) -> set[str]:
    catalog = Catalog(db, manifest=load_manifest(manifest))
    try:
        schema = catalog.schema_context()
        out = set()
        for path in files:
            for case in load_cases(path):
                if case.split == "dev" and case.gold_sql and check_fanout(case.gold_sql, schema, catalog.cursor()):
                    out.add(f"{path.name}:{case.id}")
        return out
    finally:
        catalog.close()


def test_gold_scan_flags_no_more_than_before(capsys, monkeypatch):
    from viqa import fanout
    retail, vn = ROOT / "bench" / "retail", ROOT / "bench" / "vnstore"
    runs = []
    if OLIST_DB.is_file():
        runs.append((OLIST_DB, retail / "manifest.yaml", [retail / "cases.yaml", retail / "cases_dev2.yaml"]))
    if VNSTORE_DB.is_file():
        runs.append((VNSTORE_DB, vn / "manifest.yaml", [vn / "cases_dev.yaml"]))
    if not runs:
        pytest.skip("không có file CSDL")
    for run in runs:
        after = _flagged(*run)
        with monkeypatch.context() as patch:
            patch.setattr(fanout, "_lookup_times_events", lambda *args: False)  # the T59b behaviour
            before = _flagged(*run)
        with capsys.disabled():
            print(f"\n[T61 gold {run[0].name}] before={len(before)} after={len(after)} "
                  f"changed={sorted(before ^ after)}")
        assert after <= before


# ---- 5, 6: one row with a label --------------------------------------------------------------------------------------

def _single(rows=None, columns=None):
    columns = columns or [("department", "VARCHAR"), ("total_revenue", "DOUBLE")]
    rows = rows if rows is not None else [["snacks", 52584.59]]
    return ExecutionResult(columns=[c for c, _ in columns], column_types=[t for _, t in columns], rows=rows,
                           row_count=len(rows))


def test_one_row_with_a_label_leads_with_the_label():
    question = "Bộ phận nào có tổng doanh thu lớn nhất?"
    facts = compute_facts(_single(), AnalysisPlan(answer_shape="single_value"), question)
    assert facts.lines[0] == "department: snacks."
    assert facts.named["nhan"].value == "snacks"
    assert numbers_supported("snacks dẫn đầu với 52.584,59", facts, question)
    assert numbers_supported("snacks: 52.584,59", facts, question)
    assert not numbers_supported("snacks: 1.234,5", facts, question)


def test_one_row_with_numbers_only_is_unchanged():
    facts = compute_facts(_single([[52584.59]], [("total_revenue", "DOUBLE")]), None, "Tổng doanh thu?")
    assert "nhan" not in facts.named and not any(line.startswith("department") for line in facts.lines)


def test_one_row_chart_keeps_kpi_and_names_the_label():
    spec = recommend_chart(_single(), AnalysisPlan(answer_shape="single_value"), "q")
    assert spec["chartKind"] == "kpi" and spec["reason"] == "Một mục"
    assert spec["channels"] == {"y": {"field": "total_revenue", "aggregate": "none"},
                                "x": {"field": "department", "aggregate": "none"}}
    plain = recommend_chart(_single([[1.5]], [("n", "DOUBLE")]), None, "q")
    assert plain["reason"] == "Một giá trị" and set(plain["channels"]) == {"y"}


# ---- 7: lost diacritics ----------------------------------------------------------------------------------------------

def test_missing_diacritics():
    assert missing_diacritics("Tong doanh thu dat 52.584,59")
    assert not missing_diacritics("Tổng doanh thu đạt 52.584,59")
    assert not missing_diacritics("Tong doanh thu")  # one word is not enough
    assert not missing_diacritics("Chỉ số `tong dat` của cột ban_hang")  # quoted and identifier
    facts = compute_facts(_single([["Nam", 5.0]], [("ban_hang", "VARCHAR"), ("tong", "DOUBLE")]), None, "q")
    assert missing_diacritics("Nam dat tong 5")
    assert not missing_diacritics("Nam dat tong 5", facts, "q")  # tong is a column, Nam an item


def test_a_conclusion_without_marks_is_dropped_for_the_facts():
    data = _single()
    question = "Bộ phận nào có tổng doanh thu lớn nhất?"
    facts = compute_facts(data, AnalysisPlan(answer_shape="single_value"), question)
    bad = InsightOutputV2(ket_luan="Tong doanh thu dat 52.584,59 o snacks.", phat_hien=[], luu_y="", gia_thuyet="",
                          next_questions=["Q1"])
    llm = FakeLLM([bad, bad])
    insight = write_insight_v3(llm, question, facts, SchemaContext(tables=[]))
    assert insight.source == "facts" and insight.fallback_reason == "no_diacritics"
    assert any("thiếu dấu tiếng Việt" in drop["reason"] for drop in insight.drops)
    sentence = InsightOutputV2(ket_luan="Snacks dẫn đầu với 52.584,59.",
                               phat_hien=["Co the do gia tri cao, 52.584,59."],
                               luu_y="", gia_thuyet="", next_questions=["Q1"])
    insight = write_insight_v3(FakeLLM([sentence]), question, facts, SchemaContext(tables=[]))
    assert insight.parts["phat_hien"] == [] and insight.dropped == 1
    assert insight.drops[0]["reason"] == "thiếu dấu tiếng Việt"


def test_report_paragraph_without_marks_is_not_kept():
    text = "# Report\n\nTong doanh thu dat 5 theo cac thang.\n\n- Co the tang 5.\n"
    checked = check_markdown(text, [], "5")
    assert "Tong doanh thu" not in checked.markdown and "Co the tang" not in checked.markdown


# ---- T61b: sequence columns used as quantities -----------------------------------------------------------------------

from viqa.config import Settings  # noqa: E402
from viqa.contracts import SQLCandidate  # noqa: E402
from viqa.pipeline import Pipeline  # noqa: E402
from viqa.sqllint import lint  # noqa: E402


def _col(name: str, desc: str = "") -> ColumnInfo:
    return ColumnInfo(name=name, dtype="INTEGER", description_vi=desc)


SEQ = SchemaContext(
    tables=[
        TableInfo(name="op", columns=[_col("order_id"), _col("product_id"),
                                      _col("add_to_cart_order", "Thứ tự sản phẩm được thêm vào giỏ hàng"),
                                      _col("quantity", "Số lượng")], primary_key=["order_id", "product_id"]),
        TableInfo(name="p", columns=[_col("product_id"), _col("price")], primary_key=["product_id"]),
        TableInfo(name="order_items", columns=[_col("order_id"), _col("order_item_id"), _col("price")],
                  primary_key=["order_id", "order_item_id"]),
        TableInfo(name="bare", columns=[_col("order_id"), _col("n", "Thứ tự dòng trong đơn"), _col("price")]),
    ])


@pytest.mark.parametrize("sql", [
    "SELECT SUM(p.price * op.add_to_cart_order) FROM op JOIN p ON p.product_id = op.product_id",
    "SELECT SUM(i.price * i.order_item_id) FROM order_items i",
    "SELECT AVG(op.add_to_cart_order) FROM op",
    "SELECT SUM((price) * (n * 2)) FROM bare",
])
def test_sequence_column_used_as_a_quantity_is_flagged(sql):
    finding = lint(sql, SEQ, "Tổng doanh thu?")
    assert finding is not None and "là số thứ tự" in finding.message and "COUNT(*)" in finding.message
    assert finding.user_message


@pytest.mark.parametrize("sql", [
    "SELECT MAX(add_to_cart_order) FROM op",
    "SELECT COUNT(*) FROM op WHERE add_to_cart_order = 1",
    "SELECT COUNT(*) FROM op",
    "SELECT SUM(p.price * op.quantity) FROM op JOIN p ON p.product_id = op.product_id",
    "SELECT product_id FROM op ORDER BY add_to_cart_order",
])
def test_sequence_rule_leaves_other_uses_alone(sql):
    assert lint(sql, SEQ, "Tổng doanh thu?") is None


def test_sequence_rule_skips_a_column_the_question_names():
    assert lint("SELECT SUM(add_to_cart_order) FROM op", SEQ, "Tổng add_to_cart_order là bao nhiêu?") is None


def test_gold_has_no_sequence_finding():
    runs = []
    retail, vn = ROOT / "bench" / "retail", ROOT / "bench" / "vnstore"
    if OLIST_DB.is_file():
        runs.append((OLIST_DB, retail / "manifest.yaml", [retail / n for n in (
            "cases.yaml", "cases_dev2.yaml", "cases_holdout.yaml", "cases_holdout2.yaml", "cases_holdout4.yaml")]))
    if VNSTORE_DB.is_file():
        runs.append((VNSTORE_DB, vn / "manifest.yaml", [vn / n for n in (
            "cases.yaml", "cases_dev.yaml", "cases_holdout4.yaml")]))
    if not runs:
        pytest.skip("không có file CSDL")
    from viqa.sqllint import _sequence_message
    bad = []
    for db, manifest, files in runs:
        catalog = Catalog(db, manifest=load_manifest(manifest))
        try:
            schema = catalog.schema_context()
            for path in files:
                for case in load_cases(path):
                    if case.gold_sql:
                        import sqlglot
                        tree = sqlglot.parse_one(case.gold_sql, read="duckdb")
                        if _sequence_message(tree, schema, case.question):
                            bad.append(f"{path.name}:{case.id}")
        finally:
            catalog.close()
    assert bad == []


def test_pipeline_repairs_a_sequence_column_product(tmp_path):
    path = tmp_path / "s.duckdb"
    db = duckdb.connect(str(path))
    db.execute("CREATE TABLE op (order_id INTEGER, product_id INTEGER, add_to_cart_order INTEGER)")
    db.execute("INSERT INTO op VALUES (1, 1, 1), (1, 2, 2)")
    db.execute("CREATE TABLE p (product_id INTEGER, price INTEGER)")
    db.execute("INSERT INTO p VALUES (1, 5), (2, 7)")
    db.close()
    catalog = Catalog(str(path))
    bad = "SELECT SUM(p.price * op.add_to_cart_order) AS t FROM op JOIN p ON p.product_id = op.product_id"
    good = "SELECT SUM(p.price) AS t FROM op JOIN p ON p.product_id = op.product_id"
    llm = FakeLLM([SQLCandidate(sql=bad), SQLCandidate(sql=good)])
    settings = Settings(max_repairs=2, row_limit=100, query_timeout_s=5, planner=False)
    answer = Pipeline(catalog, llm, settings).run("Tổng doanh thu là bao nhiêu?")
    catalog.close()
    assert answer.sql == good and answer.error is None
    assert answer.attempts[0].lint_rejected and not answer.attempts[1].lint_rejected
