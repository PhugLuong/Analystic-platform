"""T50d: time units, row count ("*") and session titles for hand-built charts."""

from __future__ import annotations

import pytest

from tests.test_api_workspaces import csv_upload
from tests.test_t50a import COLUMNS, QUOTED, _factory, api, chart, f, save, session  # noqa: F401 - api: fixture
from viqa.api.store import SessionStore
from viqa.manual_chart import build_chart_sql

TIMED = COLUMNS + [("luc", "TIMESTAMP")]


def t(name, unit):
    return {"name": name, "aggregate": "none", "time_unit": unit}


# build_chart_sql ---------------------------------------------------------------------------------
def test_time_unit_uses_date_trunc_in_select_group_and_order():
    sql, _, aliases = build_chart_sql("hang", TIMED, [t("luc", "month"), f("gia", "sum")], 5000, 10)
    expression = "CAST(date_trunc('month', \"luc\") AS DATE)"
    assert sql == (f'SELECT {expression} AS "luc", SUM("gia") AS "tong_gia" FROM "hang" '
                   f'GROUP BY {expression} ORDER BY {expression} LIMIT 5001')
    assert aliases == ["luc", "tong_gia"]


@pytest.mark.parametrize("unit", ["day", "month", "quarter", "year"])
def test_each_time_unit(unit):
    sql, _, _ = build_chart_sql("hang", TIMED, [t("ngay", unit), f("gia", "sum")], 5000, 10)
    assert f"date_trunc('{unit}', \"ngay\")" in sql


def test_time_unit_none_and_on_aggregated_fields_is_ignored():
    sql, _, _ = build_chart_sql("hang", TIMED, [t("luc", "none"), f("gia", "sum")], 5000, 10)
    assert "date_trunc" not in sql
    field = {"name": "gia", "aggregate": "sum", "time_unit": "month"}
    assert build_chart_sql("hang", TIMED, [f("nhom"), field], 5000, 10)[0] == build_chart_sql(
        "hang", TIMED, [f("nhom"), f("gia", "sum")], 5000, 10)[0]


def test_time_unit_needs_a_time_column():
    with pytest.raises(ValueError, match="thời gian"):
        build_chart_sql("hang", TIMED, [t("nhom", "month"), f("gia", "sum")], 5000, 10)
    with pytest.raises(ValueError, match="không hợp lệ"):
        build_chart_sql("hang", TIMED, [t("luc", "week")], 5000, 10)


def test_fields_differing_only_by_time_unit_are_distinct():
    fields = [t("luc", "month"), t("luc", "year"), f("gia", "sum")]
    sql, _, _ = build_chart_sql("hang", TIMED, fields, 5000, 10)
    assert "'month'" in sql and "'year'" in sql


def test_count_all_rows():
    sql, _, aliases = build_chart_sql("hang", COLUMNS, [f("nhom"), f("*", "count")], 5000, 10)
    assert sql == 'SELECT "nhom", COUNT(*) AS "so_dong" FROM "hang" GROUP BY "nhom" ORDER BY "nhom" LIMIT 5001'
    assert aliases == ["nhom", "so_dong"]
    assert build_chart_sql("hang", COLUMNS, [f("*", "count")])[0] == 'SELECT COUNT(*) AS "so_dong" FROM "hang"'


@pytest.mark.parametrize("aggregate", ["sum", "mean", "min", "max", "none"])
def test_count_all_only_with_count(aggregate):
    with pytest.raises(ValueError, match="đếm"):
        build_chart_sql("hang", COLUMNS, [f("*", aggregate)], 5000, 10)


# API ---------------------------------------------------------------------------------------------
DATES = ["2024-01-05", "2024-01-20", "2024-02-11", "2024-04-02", "2024-04-30", "2025-01-01"]
STATUS = ["a", "b", "a", "a", "b", "c"]


@pytest.fixture()
def timed(api):  # noqa: F811
    rows = "\n".join(f"{day},{state},{n}" for n, (day, state) in enumerate(zip(DATES, STATUS, strict=True)))
    created = api.post("/api/workspaces", data={"name": "Timed"},
                       files=[("files", csv_upload("don.csv", "ngay,trang_thai,gia\n" + rows + "\n"))])
    assert created.status_code == 201, created.text
    return created.json()["id"]


def test_month_groups_match_the_hand_written_query(api, timed):  # noqa: F811
    schema = api.get(f"/api/workspaces/{timed}/schema").json()
    assert {c["name"]: c["kind"] for c in schema["tables"][0]["columns"]}["ngay"] == "time"
    response = chart(api, {"table": "don", "fields": [t("ngay", "month"), f("*", "count")]}, timed)
    assert response.status_code == 200, response.text
    data = response.json()
    assert [c["name"] for c in data["columns"]] == ["ngay", "so_dong"]
    assert data["row_count"] == len({day[:7] for day in DATES}) == 4
    assert [row[1] for row in data["rows"]] == [2, 1, 2, 1]
    assert [row[0][:10] for row in data["rows"]] == ["2024-01-01", "2024-02-01", "2024-04-01", "2025-01-01"]
    year = chart(api, {"table": "don", "fields": [t("ngay", "year"), f("*", "count")]}, timed).json()
    assert [row[1] for row in year["rows"]] == [5, 1]


def test_time_unit_on_a_text_column_is_400(api, timed):  # noqa: F811
    response = chart(api, {"table": "don", "fields": [t("trang_thai", "month"), f("*", "count")]}, timed)
    assert response.status_code == 400 and "thời gian" in response.json()["detail"]


def test_count_all_matches_count_star_by_group(api, catalog):  # noqa: F811
    data = chart(api, {"table": "products", "fields": [f("department_id"), f("*", "count")]}).json()
    expected = catalog.cursor().execute(
        "SELECT department_id, COUNT(*) FROM products GROUP BY department_id ORDER BY department_id").fetchall()
    assert [c["name"] for c in data["columns"]] == ["department_id", "so_dong"]
    assert data["rows"] == [list(row) for row in expected]


def test_count_all_with_sum_is_400(api):  # noqa: F811
    assert chart(api, {"table": "products", "fields": [f("*", "sum")]}).status_code == 400


# session titles ----------------------------------------------------------------------------------
def title(api, sid):  # noqa: F811
    return next(item["title"] for item in api.get("/api/sessions", params={"workspace_id": "olist"}).json()
                if item["id"] == sid)


def test_manual_result_does_not_name_the_session(api):  # noqa: F811
    sid = session(api)
    assert save(api, sid).status_code == 200
    assert title(api, sid) == "Phiên mới"


def test_a_later_question_still_names_the_session():
    store = SessionStore(":memory:")
    sid = store.create_session("olist")
    store.add(sid, {"question": "Cột đứng: tong_gia theo nhom", "origin": "manual", "status": "ok"})
    assert store.get_session(sid)["title"] == "Phiên mới"
    store.add(sid, {"question": "Doanh thu theo tháng là bao nhiêu?", "status": "ok"})
    assert store.get_session(sid)["title"] == "Doanh thu theo tháng là bao nhiêu?"
    store.add(sid, {"question": "Câu khác", "status": "ok"})
    assert store.get_session(sid)["title"] == "Doanh thu theo tháng là bao nhiêu?"
    store.close()
