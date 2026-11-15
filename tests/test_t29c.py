from __future__ import annotations

from pathlib import Path

import pytest
from test_t29b import OLIST, _msg

from viqa.bench.cases import load_cases
from viqa.config import Settings
from viqa.contracts import ColumnInfo, ForeignKey, SchemaContext, TableInfo, partition_groups
from viqa.knowledge import KnowledgeStore
from viqa.knowledge.store import BUILTIN_DIR
from viqa.manifest import load_manifest
from viqa.sqllint import lint
from viqa.workspaces import SourceFile, import_workspace

ROOT = Path(__file__).resolve().parents[1]


def _table(name: str, *columns: str) -> TableInfo:
    return TableInfo(name=name, columns=[ColumnInfo(name=c, dtype="VARCHAR") for c in columns])


def _parts() -> SchemaContext:
    return SchemaContext(
        tables=[
            _table("sales_a", "order_id", "item_id", "amount"),
            _table("sales_b", "order_id", "item_id", "amount"),
            _table("sales_c", "order_id", "item_id", "amount"),
            _table("items", "item_id", "name"),
        ],
        foreign_keys=[ForeignKey(table="sales_a", column="item_id", ref_table="items", ref_column="item_id")],
    )


# ---- 1. same-structure tables ------------------------------------------------------------------------------------

def test_partition_groups_need_same_column_order_and_three_columns():
    tables = [
        _table("b", "x", "y", "z"), _table("a", "x", "y", "z"),
        _table("order_swapped", "y", "x", "z"),
        _table("small_1", "x", "y"), _table("small_2", "x", "y"),
        _table("p", "k", "v", "w"), _table("q", "k", "v", "w"),
    ]
    assert partition_groups(tables) == [["a", "b"], ["p", "q"]]
    assert partition_groups([_table("a", "x", "y", "z"), _table("b", "z", "y", "x")]) == []
    assert partition_groups([_table("a", "x", "y", "z")]) == []


def test_prompt_lists_partition_group_before_foreign_keys():
    prompt = _parts().to_prompt()
    line = (
        "Các bảng cùng cấu trúc (các phần của cùng một dữ liệu): sales_a, sales_b, sales_c. "
        "Câu hỏi về toàn bộ dữ liệu thì gộp bằng UNION ALL các bảng này trước rồi mới nối hoặc lọc; "
        "chỉ nối trực tiếp các bảng này với nhau khi câu hỏi so sánh hoặc tìm điểm chung giữa các phần."
    )
    assert line + "\nKhóa ngoại:\n" in prompt
    bare = SchemaContext(tables=[_table("a", "x", "y", "z"), _table("b", "x", "y", "z")])
    assert bare.to_prompt().endswith("\n" + line.replace("sales_a, sales_b, sales_c", "a, b"))


def test_prompt_without_group_is_unchanged():
    assert partition_groups(OLIST.tables) == []
    assert "cùng cấu trúc" not in OLIST.to_prompt()
    context = SchemaContext(tables=[_table("a", "x", "y")], foreign_keys=[])
    assert context.to_prompt() == "Bảng a (0 dòng)\n  - x VARCHAR\n  - y VARCHAR"


def test_joining_partitions_is_flagged_with_both_messages():
    sql = ("SELECT COUNT(*) FROM items i JOIN sales_a a ON i.item_id = a.item_id "
           "JOIN sales_b b ON i.item_id = b.item_id")
    finding = lint(sql, _parts(), "Tổng số đơn")
    assert finding is not None
    assert finding.message == (
        "Các bảng sales_a, sales_b cùng cấu trúc (các phần của cùng một dữ liệu) nhưng đang được nối qua bảng "
        "khác, nên số dòng bị nhân chéo. Câu hỏi về toàn bộ dữ liệu thì gộp bằng "
        "(SELECT * FROM sales_a UNION ALL SELECT * FROM sales_b …) rồi mới nối với bảng khác."
    )
    assert finding.user_message == "Truy vấn nối các bảng cùng cấu trúc với nhau thay vì gộp; kết quả có thể sai."
    assert lint("SELECT 1 FROM sales_a, sales_c", _parts(), "x") is not None


def test_direct_equality_between_parts_is_a_valid_common_point_query():
    common = "SELECT COUNT(DISTINCT a.item_id) FROM sales_a a JOIN sales_b b ON a.item_id = b.item_id"
    assert lint(common, _parts(), "Khách mua ở cả hai phần") is None
    where_form = "SELECT COUNT(*) FROM sales_a a, sales_b b WHERE a.item_id = b.item_id"
    assert lint(where_form, _parts(), "x") is None
    chain = ("SELECT COUNT(*) FROM sales_a a JOIN sales_b b ON a.item_id = b.item_id "
             "JOIN sales_c c ON b.item_id = c.item_id")
    assert lint(chain, _parts(), "x") is None
    split = ("SELECT COUNT(*) FROM sales_a a JOIN sales_b b ON a.item_id = b.item_id "
             "JOIN items i ON i.item_id = a.item_id JOIN sales_c c ON c.item_id = i.item_id")
    assert lint(split, _parts(), "x") is not None  # c is tied to a/b only through items
    assert lint("SELECT 1 FROM sales_a a JOIN sales_b b ON a.item_id = b.item_id, sales_c c", _parts(), "x") is not None

def test_partitions_in_separate_union_branches_are_fine():
    sql = ("SELECT SUM(amount) FROM (SELECT * FROM sales_a UNION ALL SELECT * FROM sales_b) u "
           "JOIN items i ON u.item_id = i.item_id")
    assert lint(sql, _parts(), "x") is None
    assert lint("SELECT amount FROM sales_a UNION ALL SELECT amount FROM sales_b", _parts(), "x") is None
    assert lint("SELECT 1 FROM sales_a x JOIN sales_a y ON x.order_id = y.order_id", _parts(), "x") is None


# ---- 4. every SELECT scope ---------------------------------------------------------------------------------------

BAD_JOIN = "SELECT c.customer_id FROM customers c JOIN order_reviews r ON c.customer_id = r.order_id"


def test_wrong_join_inside_a_cte_is_flagged():
    sql = f"WITH x AS ({BAD_JOIN}) SELECT COUNT(*) FROM x"
    message = _msg(lint(sql, OLIST, "q"))
    assert message and "customers.customer_id = order_reviews.order_id" in message


def test_wrong_join_in_derived_table_and_in_subquery_is_flagged():
    derived = f"SELECT COUNT(*) FROM ({BAD_JOIN}) t"
    assert lint(derived, OLIST, "q") is not None
    nested = f"SELECT 1 FROM orders WHERE customer_id IN (SELECT c.customer_id FROM ({BAD_JOIN}) c)"
    assert lint(nested, OLIST, "q") is not None
    inside_in = ("SELECT 1 FROM orders WHERE order_id IN "
                 "(SELECT r.order_id FROM customers c JOIN order_reviews r ON c.customer_id = r.order_id)")
    assert lint(inside_in, OLIST, "q") is not None


def test_partition_join_inside_a_cte_is_flagged():
    sql = ("WITH x AS (SELECT a.order_id FROM items i JOIN sales_a a ON i.item_id = a.item_id "
           "JOIN sales_b b ON i.item_id = b.item_id) SELECT * FROM x")
    assert lint(sql, _parts(), "q") is not None


def test_each_scope_uses_its_own_aliases():
    ok = ("WITH a AS (SELECT o.order_id FROM orders o JOIN order_items i ON o.order_id = i.order_id) "
          "SELECT COUNT(*) FROM a JOIN order_reviews r ON a.order_id = r.order_id")
    assert lint(ok, OLIST, "q") is None
    # alias `c` means customers in the CTE and orders outside; neither join is wrong
    reuse = ("WITH x AS (SELECT c.customer_id FROM customers c) "
             "SELECT 1 FROM x JOIN orders c ON x.customer_id = c.customer_id")
    assert lint(reuse, OLIST, "q") is None


def test_composite_key_check_runs_inside_a_cte():
    schema = SchemaContext(
        tables=[_table("central", "row_id", "product_id", "region"), _table("product", "product_id", "region")],
        foreign_keys=[ForeignKey(table="central", column="product_id", ref_table="product", ref_column="product_id",
                                 columns=["product_id", "region"], ref_columns=["product_id", "region"])],
    )
    sql = "WITH x AS (SELECT 1 FROM central c JOIN product p ON c.product_id = p.product_id) SELECT * FROM x"
    assert "phải đủ" in (_msg(lint(sql, schema, "q")) or "")


def _bird_schema(db: str) -> SchemaContext:
    manifest = load_manifest(ROOT / "bench" / "bird" / db / "manifest.yaml")
    tables = [
        TableInfo(name=name, primary_key=info.get("primary_key", []),
                  columns=[ColumnInfo(name=col, dtype="VARCHAR") for col in info.get("columns", {})])
        for name, info in manifest["tables"].items()
    ]
    return SchemaContext(tables=tables, foreign_keys=[ForeignKey(**fk) for fk in manifest["foreign_keys"]])


BIRD_CASES = [
    (db, case)
    for db in ("superstore", "car_retails")
    for case in load_cases(ROOT / "bench" / "bird" / db / "cases.yaml") if case.gold_sql
]


@pytest.mark.parametrize("db,case", BIRD_CASES, ids=[f"{db}-{case.id}" for db, case in BIRD_CASES])
def test_bird_gold_sql_is_never_flagged(db, case):
    assert lint(case.gold_sql, _bird_schema(db), case.question) is None


# ---- 2. knowledge card -------------------------------------------------------------------------------------------

def test_reading_card_is_always_applied():
    item = KnowledgeStore(BUILTIN_DIR, None).get("kinh_doanh_chung/doc_cau_hoi")
    assert item.tier == "domain" and item.always_apply
    assert item.title == "Đọc đúng ngưỡng, nhóm và phạm vi trong câu hỏi"
    assert "`>= N`" in item.body and "COUNT(DISTINCT" in item.body
    assert "không gồm chính N" in item.body and "con số" in item.body
    assert "year(" not in item.body
    period = KnowledgeStore(BUILTIN_DIR, None).get("kinh_doanh_chung/khoang_thoi_gian")
    assert "year(cột)" in period.body and "month(cột)" in period.body and "quy ước" in period.body
    assert "chữ hoa, chữ thường theo dữ liệu" in item.body


# ---- 3. foreign keys by name suffix ------------------------------------------------------------------------------

def _import(tmp_path: Path, files: dict[str, str]) -> dict:
    sources = []
    for name, content in files.items():
        path = tmp_path / f"src_{name}"
        path.write_bytes(content.encode("utf-8"))
        sources.append(SourceFile(path, name))
    root = tmp_path / "root"
    workspace = import_workspace(sources, root, "Suffix")
    return load_manifest(root / workspace["id"] / "manifest.yaml")


def _pairs(manifest: dict) -> set[tuple[str, str, str, str]]:
    return {(f["table"], f["column"], f["ref_table"], f["ref_column"]) for f in manifest["foreign_keys"]}


def test_suffix_rule_links_prefixed_column_to_long_key(tmp_path):
    manifest = _import(tmp_path, {
        "staff.csv": "employee_number,name\n1,An\n2,Binh\n3,Chi\n",
        "clients.csv": "client_no,sales_rep_employee_number\n10,1\n11,2\n12,2\n",
    })
    assert ("clients", "sales_rep_employee_number", "staff", "employee_number") in _pairs(manifest)


def test_suffix_rule_ignores_short_keys(tmp_path):
    manifest = _import(tmp_path, {
        "kinds.csv": "k_no,label\n1,A\n2,B\n3,C\n",
        "things.csv": "thing_no,main_k_no\n10,1\n11,2\n12,3\n",
    })
    assert not any(f["ref_table"] == "kinds" for f in manifest["foreign_keys"])


def test_column_matching_several_parents_keeps_the_longest_key(tmp_path):
    manifest = _import(tmp_path, {
        "people.csv": "customer_number,name\n1,An\n2,Binh\n3,Chi\n",
        "lines.csv": "number,label\n1,A\n2,B\n3,C\n4,D\n5,E\n",
        "orders.csv": "order_no,customer_number\n10,1\n11,2\n12,3\n",
    })
    targets = {(f["ref_table"], f["ref_column"]) for f in manifest["foreign_keys"] if f["table"] == "orders"}
    assert targets == {("people", "customer_number")}


# ---- 6. timeout --------------------------------------------------------------------------------------------------

def test_llm_timeout_default_is_120(monkeypatch):
    monkeypatch.delenv("VIQA_LLM_TIMEOUT_S", raising=False)
    assert Settings().llm_timeout_s == 120
    monkeypatch.setenv("VIQA_LLM_TIMEOUT_S", "30")
    assert Settings().llm_timeout_s == 30
