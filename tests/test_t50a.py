"""T50a: hand-built chart data (deterministic SQL, no LLM) and saving it as a session result."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.test_api_workspaces import csv_upload, model_registry
from tests.test_t14a import apps  # noqa: F401 - fixture: three logged-in clients
from viqa.api.app import create_app
from viqa.config import Settings
from viqa.llm import LLMError
from viqa.manual_chart import CHART_SAMPLE_ROWS, build_chart_sql
from viqa.workspaces import ImportLimits, WorkspaceRegistry

QUOTED = 'co"nháy'
COLUMNS = [("gia", "DOUBLE"), ("nhom", "VARCHAR"), ("ngay", "DATE"), (QUOTED, "INTEGER")]


def f(name, aggregate="none"):
    return {"name": name, "aggregate": aggregate}


# 1. build_chart_sql ------------------------------------------------------------------------------
def test_sum_by_dimension_sql_and_alias():
    sql, sampled, aliases = build_chart_sql("hang", COLUMNS, [f("nhom"), f("gia", "sum")], 5000, 10)
    assert sql == 'SELECT "nhom", SUM("gia") AS "tong_gia" FROM "hang" GROUP BY "nhom" ORDER BY "nhom" LIMIT 5001'
    assert sampled is False and aliases == ["nhom", "tong_gia"]


def test_aliases_for_every_aggregate():
    fields = [f("nhom"), f("gia", "mean"), f("gia", "count"), f("gia", "min")]
    sql, _, aliases = build_chart_sql("hang", COLUMNS, fields, 5000, 10)
    assert aliases == ["nhom", "tb_gia", "dem_gia", "nho_nhat_gia"]
    assert 'AVG("gia") AS "tb_gia"' in sql and 'COUNT("gia") AS "dem_gia"' in sql and 'MIN("gia")' in sql
    assert build_chart_sql("hang", COLUMNS, [f("gia", "max")])[2] == ["lon_nhat_gia"]


def test_aggregate_without_dimension_is_one_row():
    sql, sampled, aliases = build_chart_sql("hang", COLUMNS, [f("gia", "sum")], 5000, 10)
    assert sql == 'SELECT SUM("gia") AS "tong_gia" FROM "hang"'
    assert "GROUP BY" not in sql and "ORDER BY" not in sql and not sampled and aliases == ["tong_gia"]


def test_raw_is_sampled_only_when_the_table_is_bigger():
    sql, sampled, _ = build_chart_sql("hang", COLUMNS, [f("gia"), f("nhom")], 5000, 5001)
    assert sql == 'SELECT "gia", "nhom" FROM "hang" USING SAMPLE reservoir(5000 ROWS) REPEATABLE (42)'
    assert sampled is True
    sql, sampled, _ = build_chart_sql("hang", COLUMNS, [f("gia")], 5000, 5000)
    assert sql == 'SELECT "gia" FROM "hang" LIMIT 5000' and sampled is False


def test_duplicate_fields_are_dropped():
    assert build_chart_sql("hang", COLUMNS, [f("gia"), f("gia"), f("nhom")], 5000, 1)[2] == ["gia", "nhom"]


@pytest.mark.parametrize("fields", [
    [f("la")], [f("nhom", "sum")], [f("nhom", "mean")], [],
    [f("gia"), f("nhom"), f("ngay"), f(QUOTED), f("gia", "sum")],
    [f("gia", "median")],
])
def test_invalid_fields_raise_vietnamese_value_error(fields):
    with pytest.raises(ValueError, match="[a-zA-Zà-ỹ]"):
        build_chart_sql("hang", COLUMNS, fields, 5000, 1)


def test_quoted_identifiers():
    sql, _, aliases = build_chart_sql('b"ang', COLUMNS, [f(QUOTED), f("gia", "count")], 5000, 1)
    assert '"co""nháy"' in sql and 'FROM "b""ang"' in sql and aliases == [QUOTED, "dem_gia"]
    assert build_chart_sql("hang", COLUMNS, [f(QUOTED, "sum")])[2] == ["tong_" + QUOTED]


# API fixtures ------------------------------------------------------------------------------------
def _factory(_):
    raise LLMError("no LLM allowed in T50a")  # any LLM call fails the request


@pytest.fixture()
def api(tmp_path, catalog):
    workspaces = WorkspaceRegistry(tmp_path / "workspaces", catalog, limits=ImportLimits())
    app = create_app(
        Settings(planner=False, row_limit=100, workspace_root=str(tmp_path / "workspaces")),
        catalog=catalog, llm_factory=_factory, registry=model_registry(tmp_path), workspaces=workspaces,
    )
    with TestClient(app) as client:
        yield client
    workspaces.close()


def chart(client, body, wid="olist"):
    return client.post(f"/api/workspaces/{wid}/chart-data", json=body)


# 2. chart-data -----------------------------------------------------------------------------------
def test_sum_matches_hand_written_query(api, catalog):
    body = {"table": "order_products", "fields": [f("order_id"), f("add_to_cart_order", "sum")]}
    response = chart(api, body)
    assert response.status_code == 200, response.text
    data = response.json()
    expected = catalog.cursor().execute(
        "SELECT order_id, SUM(add_to_cart_order) FROM order_products GROUP BY order_id ORDER BY order_id").fetchall()
    assert data["rows"] == [list(row) for row in expected]
    assert [c["name"] for c in data["columns"]] == ["order_id", "tong_add_to_cart_order"]
    assert [c["kind"] for c in data["columns"]] == ["num", "num"]
    assert data["sampled"] is False and data["truncated"] is False and data["row_count"] == len(expected)
    assert data["sql"].startswith("SELECT")


def test_count_matches_hand_written_query(api, catalog):
    data = chart(api, {"table": "products", "fields": [f("department_id"), f("product_id", "count")]}).json()
    expected = catalog.cursor().execute(
        "SELECT department_id, COUNT(product_id) FROM products GROUP BY department_id ORDER BY department_id"
    ).fetchall()
    assert data["rows"] == [list(row) for row in expected]
    assert chart(api, {"table": "products", "fields": [f("product_id", "count")]}).json()["rows"] == [[3]]


def test_chart_data_errors(api):
    unknown = chart(api, {"table": "products", "fields": [f("khong_co")]})
    assert unknown.status_code == 400 and "khong_co" in unknown.json()["detail"]
    assert chart(api, {"table": "products", "fields": [f("product_name", "sum")]}).status_code == 400
    assert chart(api, {"table": "khong_co", "fields": [f("a")]}).status_code == 404
    five = [f("product_id"), f("product_name"), f("aisle_id"), f("department_id"), f("product_id", "count")]
    assert chart(api, {"table": "products", "fields": five}).status_code == 400
    assert chart(api, {"table": "products", "fields": [f("product_id")], "extra": 1}).status_code == 422
    assert chart(api, {"table": "products", "fields": [f("product_id")]}, wid="khong_co").status_code == 404


def test_raw_chart_of_a_big_table_is_a_stable_sample(api):
    rows = "\n".join(f"{n},{n % 7}" for n in range(6000))
    created = api.post("/api/workspaces", data={"name": "Big"},
                       files=[("files", csv_upload("big.csv", "id,v\n" + rows))])
    assert created.status_code == 201, created.text
    wid = created.json()["id"]
    body = {"table": "big", "fields": [f("id"), f("v")]}
    first = chart(api, body, wid).json()
    assert first["sampled"] is True and first["row_count"] == CHART_SAMPLE_ROWS == len(first["rows"])
    assert "REPEATABLE (42)" in first["sql"]
    assert chart(api, body, wid).json()["rows"] == first["rows"]
    grouped = chart(api, {"table": "big", "fields": [f("id"), f("v", "sum")]}, wid).json()
    assert grouped["sampled"] is False and grouped["truncated"] is True and grouped["row_count"] == 5000
    assert chart(api, {"table": "big", "fields": [f("v", "count")]}, wid).json()["rows"] == [[6000]]


# 4. manual-chart ---------------------------------------------------------------------------------
def session(client, wid="olist"):
    return client.post("/api/sessions", json={"workspace_id": wid}).json()["session_id"]


def save(client, sid, **extra):
    body = {"table": "order_products", "fields": [f("order_id"), f("add_to_cart_order", "sum")],
            "title": "Tổng thứ tự theo đơn", **extra}
    return client.post(f"/api/sessions/{sid}/manual-chart", json=body)


def test_manual_chart_is_stored_as_a_result(api):
    sid = session(api)
    encoding = {"mark": "bar", "x": "order_id", "y": "tong_add_to_cart_order"}
    response = save(api, sid, encoding=encoding)
    assert response.status_code == 200, response.text
    record = response.json()
    assert record["id"] == "kq_1" and record["origin"] == "manual" and record["status"] == "ok"
    assert record["question"] == "Tổng thứ tự theo đơn" and record["tables_used"] == ["order_products"]
    assert record["workspace_id"] == "olist" and record["sampled"] is False and record["encoding"] == encoding
    assert record["plan"] is None and record["insight"] == "" and record["facts"] == []
    assert record["row_count"] == len(record["rows"]) == 3 and record["truncated"] is False
    assert [c["name"] for c in record["columns"]] == ["order_id", "tong_add_to_cart_order"]
    assert api.get(f"/api/sessions/{sid}/results/kq_1").json() == record
    assert [item["id"] for item in api.get(f"/api/sessions/{sid}/results").json()] == ["kq_1"]
    assert save(api, sid).json()["id"] == "kq_2"
    assert api.get(f"/api/sessions/{sid}/results/kq_2").json()["encoding"] is None


def test_manual_chart_goes_onto_the_page(api):
    sid = session(api)
    save(api, sid)
    card = {"id": "c1", "kind": "chart", "width": 3, "session_id": sid, "result_id": "kq_1"}
    assert api.put("/api/workspaces/olist/page", json={"title": "Trang", "items": [card]}).status_code == 200
    items = api.get("/api/workspaces/olist/page").json()["items"]
    assert items[0]["result"]["origin"] == "manual"


def test_manual_chart_rejects_bad_input(api):
    sid = session(api)
    body = {"table": "products", "fields": [f("product_id")], "title": "x"}
    assert api.post("/api/sessions/nope/manual-chart", json=body).status_code == 404
    assert save(api, sid, table="khong_co").status_code == 404
    assert save(api, sid, fields=[f("khong_co")]).status_code == 400
    assert save(api, sid, title="").status_code == 422
    assert save(api, sid, title="x" * 201).status_code == 422
    assert save(api, sid, encoding={"k": "x" * 5000}).status_code == 422
    assert api.get(f"/api/sessions/{sid}/results").json() == []


def test_manual_chart_table_must_belong_to_the_session_workspace(api):
    created = api.post("/api/workspaces", data={"name": "Shop"}, files=[("files", csv_upload("t.csv", "a,b\n1,2\n"))])
    sid = session(api, created.json()["id"])
    assert save(api, sid).status_code == 404  # order_products lives in olist only
    assert save(api, sid, table="t", fields=[f("a")]).status_code == 200


def test_manual_chart_in_a_full_session(tmp_path, catalog):
    workspaces = WorkspaceRegistry(tmp_path / "workspaces", catalog, limits=ImportLimits())
    app = create_app(Settings(planner=False, workspace_root=str(tmp_path / "workspaces")), catalog=catalog,
                     llm_factory=_factory, registry=model_registry(tmp_path), workspaces=workspaces,
                     session_max_results=1)
    with TestClient(app) as client:
        sid = session(client)
        assert save(client, sid).status_code == 200
        full = save(client, sid)
        assert full.status_code == 409 and full.json()["detail"] == "Phiên đã đủ 1 kết quả, hãy tạo phiên mới"
    workspaces.close()


def test_manual_chart_refuses_another_users_session(apps):  # noqa: F811
    clients, _ = apps
    an, binh = clients["an"], clients["binh"]
    sid = session(an)
    assert save(binh, sid).status_code == 404
    assert an.get(f"/api/sessions/{sid}/results").json() == []
    assert save(an, sid).status_code == 200
    assert chart(binh, {"table": "products", "fields": [f("product_id")]}).status_code == 200  # shared sample


def test_chart_data_of_another_users_workspace_is_refused(apps):  # noqa: F811
    clients, _ = apps
    an, binh = clients["an"], clients["binh"]
    wid = an.post("/api/workspaces", data={"name": "Shop"}, files=[("files", csv_upload("t.csv", "a,b\n1,2\n"))]
                  ).json()["id"]
    body = {"table": "t", "fields": [f("a")]}
    assert chart(an, body, wid).status_code == 200 and chart(binh, body, wid).status_code == 404
