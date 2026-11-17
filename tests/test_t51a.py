"""T51a: a hand-built chart whose fields come from several tables, joined along the workspace relations."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.test_api_workspaces import csv_upload, model_registry
from tests.test_t50a import _factory, chart, f, session
from viqa.api.app import create_app
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.manifest import load_manifest
from viqa.manual_chart import build_chart, join_steps
from viqa.workspaces import ImportLimits, WorkspaceRegistry

ROOT = Path(__file__).resolve().parents[1]
OLIST_DB = Path(os.environ.get("VIQA_OLIST_DB", ROOT.parent / "data" / "olist.duckdb"))
needs_olist = pytest.mark.skipif(not OLIST_DB.is_file(), reason="chưa có data/olist.duckdb")
NO_PATH = "Bảng 'sellers' không có quan hệ tới bảng 'customers'. Hãy tạo quan hệ ở màn Mô hình."


def g(table, name, aggregate="none", time_unit="none"):
    return {"table": table, "name": name, "aggregate": aggregate, "time_unit": time_unit}


@pytest.fixture()
def olist_api(tmp_path):
    olist = Catalog(OLIST_DB, manifest=load_manifest(ROOT / "bench" / "retail" / "manifest.yaml"))
    workspaces = WorkspaceRegistry(tmp_path / "workspaces", olist, limits=ImportLimits())
    app = create_app(
        Settings(planner=False, row_limit=100, workspace_root=str(tmp_path / "workspaces")),
        catalog=olist, llm_factory=_factory, registry=model_registry(tmp_path), workspaces=workspaces,
    )
    with TestClient(app) as client:
        yield client, olist
    workspaces.close()
    olist.close()


# pure functions ----------------------------------------------------------------------------------
def rel(table, column, ref_table, ref_column, cardinality="many_to_one"):
    return {"table": table, "column": column, "ref_table": ref_table, "ref_column": ref_column,
            "origin": "auto", "cardinality": cardinality}


def test_join_prefers_many_to_one_steps_then_names():
    # a -> b is a foreign key; c holds the foreign key to a: both b and c reach d in two steps from a
    relations = [rel("a", "b_id", "b", "id"), rel("b", "d_id", "d", "id"),
                 rel("c", "a_id", "a", "id"), rel("c", "d_id", "d", "id")]
    steps = join_steps("a", ["d"], relations)
    assert [(s.parent, s.child) for s in steps] == [("a", "b"), ("b", "d")]
    # a <- b (reverse) -> d, and a <- c (reverse) <- d (reverse): the path through b has fewer reverse steps
    relations = [rel("b", "a_id", "a", "id"), rel("b", "d_id", "d", "id"),
                 rel("c", "a_id", "a", "id"), rel("d", "c_id", "c", "id")]
    assert [(s.parent, s.child) for s in join_steps("a", ["d"], relations)] == [("a", "b"), ("b", "d")]
    # equal in every respect: the earlier table name wins
    relations = [rel("a", "x", "c", "id"), rel("a", "y", "b", "id"), rel("c", "d_id", "d", "id"),
                 rel("b", "d_id", "d", "id")]
    assert [(s.parent, s.child) for s in join_steps("a", ["d"], relations)] == [("a", "b"), ("b", "d")]


def test_multi_column_and_self_relations_are_not_joined():
    multi = {**rel("a", "x", "b", "x"), "columns": ["x", "y"], "ref_columns": ["x", "y"]}
    with pytest.raises(ValueError, match="không có quan hệ"):
        join_steps("a", ["b"], [multi, rel("a", "p", "a", "q")])


@pytest.mark.parametrize(("cardinality", "forward_fanout", "reverse_fanout"), [
    ("many_to_one", False, True), ("one_to_many", True, False), ("one_to_one", False, False),
    ("many_to_many", True, True)])
def test_fanout_follows_the_direction_of_the_step(cardinality, forward_fanout, reverse_fanout):
    tables = {"a": ([("k", "INTEGER"), ("v", "DOUBLE")], 10), "b": ([("k", "INTEGER"), ("w", "VARCHAR")], 10)}
    relations = [rel("a", "k", "b", "k", cardinality)]
    forward = build_chart(None, [g("a", "v", "sum"), g("b", "w")], tables, lambda: relations)
    reverse = build_chart(None, [g("b", "w", "count"), g("a", "v")], tables, lambda: relations)
    assert forward.fanout is forward_fanout and reverse.fanout is reverse_fanout


def test_sql_shape_and_aliases_without_a_database():
    tables = {"a": ([("k", "INTEGER"), ("v", "DOUBLE"), ("ngay", "DATE")], 10), "b": ([("k", "INTEGER")], 10)}
    relations = [rel("a", "k", "b", "k")]
    query = build_chart(None, [g("b", "k"), g("a", "k"), g("a", "v", "sum"), g("a", "v", "sum")],
                        tables, lambda: relations)
    assert query.sql == (
        'SELECT t1."k", t0."k" AS "a_k", SUM(t0."v") AS "tong_v" FROM "a" AS t0 '
        'LEFT JOIN "b" AS t1 ON t0."k" = t1."k" GROUP BY t1."k", t0."k" ORDER BY t1."k", t0."k" LIMIT 5001')
    assert query.aliases == ["k", "a_k", "tong_v"] and query.tables == ["a", "b"]
    with pytest.raises(ValueError, match="chưa chỉ rõ bảng"):
        build_chart(None, [f("k"), g("a", "v")], tables, lambda: relations)
    with pytest.raises(ValueError, match="chưa chỉ rõ bảng|Hãy chọn bảng"):
        build_chart(None, [{"name": "*", "aggregate": "none"}], tables, lambda: relations)


# 1-3. real Olist ---------------------------------------------------------------------------------
@needs_olist
def test_dimension_from_another_table_matches_the_hand_written_join(olist_api):
    client, olist = olist_api
    body = {"fields": [g("customers", "customer_state"), g("order_items", "price", "sum")]}
    response = chart(client, body)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["fanout"] is False and data["sampled"] is False
    assert data["sql"] == (
        'SELECT t2."customer_state", SUM(t0."price") AS "tong_price" FROM "order_items" AS t0 '
        'LEFT JOIN "orders" AS t1 ON t0."order_id" = t1."order_id" '
        'LEFT JOIN "customers" AS t2 ON t1."customer_id" = t2."customer_id" '
        'GROUP BY t2."customer_state" ORDER BY t2."customer_state" LIMIT 5001')
    expected = olist.cursor().execute(
        "SELECT c.customer_state, SUM(oi.price) FROM order_items oi LEFT JOIN orders o ON oi.order_id = o.order_id "
        "LEFT JOIN customers c ON o.customer_id = c.customer_id GROUP BY 1 ORDER BY 1").fetchall()
    assert [row[0] for row in data["rows"]] == [row[0] for row in expected]
    assert [float(row[1]) for row in data["rows"]] == pytest.approx([float(row[1]) for row in expected])
    assert [c["name"] for c in data["columns"]] == ["customer_state", "tong_price"]
    assert data["fields"] == [
        {"table": "customers", "name": "customer_state", "aggregate": "none", "time_unit": "none",
         "alias": "customer_state"},
        {"table": "order_items", "name": "price", "aggregate": "sum", "time_unit": "none", "alias": "tong_price"}]
    # the request table is optional when every field names its own table, and a request table fills in the rest
    again = chart(client, {"table": "order_items",
                           "fields": [g("customers", "customer_state"), {"name": "price", "aggregate": "sum"}]})
    assert again.json()["rows"] == data["rows"]


@needs_olist
def test_one_to_many_step_sets_fanout_and_count_all_counts_the_root(olist_api):
    client, olist = olist_api
    body = {"table": "orders", "fields": [g("order_items", "product_id"), {"name": "*", "aggregate": "count"}]}
    data = chart(client, body).json()
    assert data["fanout"] is True
    assert data["sql"] == (
        'SELECT t1."product_id", COUNT(*) AS "so_dong" FROM "orders" AS t0 '
        'LEFT JOIN "order_items" AS t1 ON t0."order_id" = t1."order_id" '
        'GROUP BY t1."product_id" ORDER BY t1."product_id" LIMIT 5001')
    expected = olist.cursor().execute(
        "SELECT oi.product_id, COUNT(*) FROM orders o LEFT JOIN order_items oi ON o.order_id = oi.order_id "
        "GROUP BY 1 ORDER BY 1").fetchall()
    assert data["rows"] == [list(row) for row in expected[:5000]] and data["truncated"] is True
    assert data["fields"][1] == {"table": "orders", "name": "*", "aggregate": "count", "time_unit": "none",
                                 "alias": "so_dong"}


@needs_olist
def test_same_column_name_in_two_tables_and_field_order(olist_api):
    client, _ = olist_api
    body = {"fields": [g("orders", "order_id"), g("order_items", "order_id"), g("order_items", "price", "sum"),
                       g("order_items", "price", "max")]}
    data = chart(client, body).json()
    assert [c["name"] for c in data["columns"]] == ["order_id", "order_items_order_id", "tong_price", "lon_nhat_price"]
    assert [item["alias"] for item in data["fields"]] == [c["name"] for c in data["columns"]]
    assert [(item["table"], item["name"]) for item in data["fields"]] == [
        ("orders", "order_id"), ("order_items", "order_id"), ("order_items", "price"), ("order_items", "price")]
    same_aggregate = chart(client, {"fields": [g("order_items", "price", "sum"), g("orders", "order_id", "count"),
                                               g("order_items", "order_id", "count")]}).json()
    assert [c["name"] for c in same_aggregate["columns"]] == ["tong_price", "dem_order_id", "dem_order_id_"]


@needs_olist
def test_single_table_response_carries_fields_and_no_fanout(olist_api):
    client, _ = olist_api
    data = chart(client, {"table": "sellers", "fields": [f("seller_state"), f("seller_id", "count")]}).json()
    assert data["fanout"] is False and "JOIN" not in data["sql"] and "t0" not in data["sql"]
    assert [item["alias"] for item in data["fields"]] == ["seller_state", "dem_seller_id"]
    assert all(item["table"] == "sellers" for item in data["fields"])


# 4. errors ---------------------------------------------------------------------------------------
@needs_olist
def test_unrelated_and_too_many_tables_are_400(olist_api):
    client, _ = olist_api
    body = {"fields": [g("customers", "customer_state", "count"), g("sellers", "seller_state")]}
    assert chart(client, body).status_code == 200  # reachable through orders and order_items
    five = {"table": "customers", "fields": [
        f("customer_state"), g("orders", "order_status"), g("order_items", "product_id"),
        g("products", "product_category_name"), g("sellers", "seller_state")]}
    response = chart(client, five)
    assert response.status_code == 400 and "4" in response.json()["detail"]
    assert chart(client, {"fields": [g("khong_co", "x")]}).status_code == 404
    assert chart(client, {"table": "orders", "fields": [g("customers", "khong_co")]}).status_code == 400
    assert chart(client, {"fields": [f("customer_state")]}).status_code == 400  # no table anywhere
    assert chart(client, {"fields": [{"name": "*", "aggregate": "count"}]}).status_code == 400


def test_tables_without_a_relation_are_400(tmp_path, catalog):
    workspaces = WorkspaceRegistry(tmp_path / "workspaces", catalog, limits=ImportLimits())
    app = create_app(Settings(planner=False, workspace_root=str(tmp_path / "workspaces")), catalog=catalog,
                     llm_factory=_factory, registry=model_registry(tmp_path), workspaces=workspaces)
    with TestClient(app) as client:
        created = client.post("/api/workspaces", data={"name": "Rời"}, files=[
            ("files", csv_upload("khach.csv", "ma_khach,ten\n1,An\n2,Bình\n")),
            ("files", csv_upload("hang.csv", "ma_hang,gia\n9,5\n8,6\n"))])
        assert created.status_code == 201, created.text
        wid = created.json()["id"]
        assert client.get(f"/api/workspaces/{wid}/relations").json()["relations"] == []
        response = chart(client, {"fields": [g("khach", "ten"), g("hang", "gia", "sum")]}, wid)
        assert response.status_code == 400
        assert response.json()["detail"] == (
            "Bảng 'khach' không có quan hệ tới bảng 'hang'. Hãy tạo quan hệ ở màn Mô hình.")
        sid = session(client, wid)
        saved = client.post(f"/api/sessions/{sid}/manual-chart", json={
            "title": "x", "fields": [g("khach", "ten"), g("hang", "gia", "sum")]})
        assert saved.status_code == 400 and client.get(f"/api/sessions/{sid}/results").json() == []
        assert chart(client, {"table": "hang", "fields": [f("gia", "sum")]}, wid).json()["rows"] == [[11.0]]
    workspaces.close()


# 5. raw data -------------------------------------------------------------------------------------
@needs_olist
def test_raw_multi_table_chart_is_a_repeatable_sample(olist_api):
    client, _ = olist_api
    body = {"fields": [g("order_items", "product_id"), g("orders", "order_status"), g("order_items", "price")]}
    first = chart(client, body).json()
    assert first["sampled"] is True and first["row_count"] == 5000 and first["fanout"] is False
    assert first["sql"].count("USING SAMPLE reservoir(5000 ROWS) REPEATABLE (42)") == 1
    assert first["sql"].startswith('SELECT t0."product_id", t1."order_status", t0."price" FROM (SELECT * FROM '
                                   '"order_items" USING SAMPLE')
    assert chart(client, body).json()["rows"] == first["rows"]
    small = chart(client, {"fields": [g("sellers", "seller_state"), g("order_items", "price")]}).json()
    assert small["sampled"] is False  # the root is sellers (3095 rows): the sample only looks at the root
    assert "USING SAMPLE" not in small["sql"] and small["sql"].endswith("LIMIT 5000")
    smaller = chart(client, {"fields": [g("product_categories", "product_category_name_english"),
                                        g("products", "product_id")]}).json()
    assert smaller["sampled"] is False and smaller["sql"].endswith("LIMIT 5000")


# 6. manual-chart ---------------------------------------------------------------------------------
@needs_olist
def test_manual_chart_over_several_tables_is_stored_and_read_back(olist_api):
    client, _ = olist_api
    sid = session(client)
    encoding = {"mark": "bar", "x": "customer_state", "y": "tong_price"}
    body = {"title": "Doanh thu theo bang", "encoding": encoding,
            "fields": [g("customers", "customer_state"), g("order_items", "price", "sum")]}
    response = client.post(f"/api/sessions/{sid}/manual-chart", json=body)
    assert response.status_code == 200, response.text
    record = response.json()
    assert record["tables_used"] == ["order_items", "customers"]
    assert record["fanout"] is False and record["origin"] == "manual" and record["encoding"] == encoding
    assert [c["name"] for c in record["columns"]] == ["customer_state", "tong_price"]
    assert client.get(f"/api/sessions/{sid}/results/{record['id']}").json() == record
    fan = client.post(f"/api/sessions/{sid}/manual-chart", json={
        "title": "Đơn theo sản phẩm", "table": "orders",
        "fields": [g("order_items", "product_id"), {"name": "*", "aggregate": "count"}]}).json()
    assert fan["fanout"] is True and fan["tables_used"] == ["orders", "order_items"]
