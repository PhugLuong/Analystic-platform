"""T22: tier B knowledge inferred for uploaded workspaces (proposals the user reviews, then applies)."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.test_api_workspaces import csv_upload, model_registry
from viqa.api.app import create_app
from viqa.config import Settings
from viqa.contracts import ColumnInfo, SchemaContext, TableInfo
from viqa.knowledge import BUILTIN_DIR, KnowledgeStore
from viqa.llm import FakeLLM, LLMError
from viqa.workspaces import ImportLimits, WorkspaceRegistry
from viqa.workspaces.infer import (
    ColumnNote,
    ConventionNote,
    InferOutput,
    InferredNotes,
    TableNote,
    apply_selection,
    build_messages,
    clean_notes,
    heuristic_notes,
    infer_notes,
    knowledge_query,
)


def schema() -> SchemaContext:
    return SchemaContext(tables=[
        TableInfo(name="ban_hang", row_count=3, columns=[
            ColumnInfo(name="ma_don", dtype="INTEGER", samples=["1", "2"]),
            ColumnInfo(name="doanh_thu", dtype="DOUBLE", samples=["10.5"]),
            ColumnInfo(name="trang_thai", dtype="VARCHAR", samples=["delivered", "cancelled"]),
        ]),
    ])


def full_notes() -> InferredNotes:
    return InferredNotes(
        tables=[TableNote(table="ban_hang", description_vi="Các giao dịch bán hàng"),
                TableNote(table="khong_co", description_vi="Bảng bịa")],
        columns=[
            ColumnNote(table="ban_hang", column="ma_don", description_vi="Mã đơn hàng"),
            ColumnNote(table="ban_hang", column="doanh_thu", description_vi="Số tiền bán   được",
                       concept="Doanh thu"),
            ColumnNote(table="ban_hang", column="doanh_thu", description_vi="Trùng, phải bỏ"),
            ColumnNote(table="ban_hang", column="cot_bia", description_vi="Cột bịa"),
            ColumnNote(table="ban_hang", column="trang_thai", description_vi=""),
        ],
        conventions=[ConventionNote(text=f"Quy tắc {i}", reason="vì dữ liệu") for i in range(7)]
        + [ConventionNote(text="Quy tắc 0")],
    )


def test_clean_notes_keeps_real_unedited_fields_dedupes_and_clips():
    cleaned = clean_notes(full_notes(), schema(), {"tables": [], "columns": ["ban_hang.ma_don"]})
    assert [t.table for t in cleaned.tables] == ["ban_hang"]
    assert [(c.column, c.description_vi) for c in cleaned.columns] == [("doanh_thu", "Số tiền bán được")]
    assert [c.text for c in cleaned.conventions] == [f"Quy tắc {i}" for i in range(5)]
    long = InferredNotes(columns=[ColumnNote(table="ban_hang", column="ma_don", description_vi="x" * 400)])
    assert len(clean_notes(long, schema()).columns[0].description_vi) == 200
    assert clean_notes(full_notes(), schema(), {"tables": ["ban_hang"], "columns": []}).tables == []


def test_messages_carry_samples_and_retrieved_domain_knowledge():
    assert "doanh thu" in knowledge_query(schema())
    plain = build_messages(schema(), [])
    assert "'cancelled'" in plain[1]["content"] and "Tri thức nghiệp vụ" not in plain[1]["content"]
    store = KnowledgeStore(BUILTIN_DIR, None)
    llm = FakeLLM([nest(full_notes())])
    notes, usage = infer_notes(llm, schema(), store)
    user = llm.calls[0][1]["content"]
    assert "Tri thức nghiệp vụ chung có thể liên quan" in user and "Doanh thu" in user
    assert "columns không được rỗng" in llm.calls[0][0]["content"]
    assert usage.calls == 1 and len(notes.columns) == 2


def test_heuristic_notes_and_apply_selection():
    heuristic = heuristic_notes(schema())
    assert {c.column: c.description_vi for c in heuristic.columns}["ma_don"] == "Mã don"
    cleaned = clean_notes(full_notes(), schema())
    payload = apply_selection(cleaned, {"tables": ["ban_hang"], "columns": ["ban_hang.doanh_thu"],
                                        "conventions": [1, 3]})
    assert payload["tables"]["ban_hang"]["description_vi"] == "Các giao dịch bán hàng"
    assert payload["tables"]["ban_hang"]["columns"] == {"doanh_thu": "Số tiền bán được (khái niệm: Doanh thu)"}
    assert payload["conventions_vi"] == ["Quy tắc 1", "Quy tắc 3"]
    assert "conventions_vi" not in apply_selection(cleaned, {"tables": ["ban_hang"]})


def nest(notes: InferredNotes) -> InferOutput:
    """The model answers nested (columns inside tables); tests write flat notes for brevity."""
    tables = {t.table: {"table": t.table, "description_vi": t.description_vi, "columns": []} for t in notes.tables}
    for c in notes.columns:
        tables.setdefault(c.table, {"table": c.table, "description_vi": "", "columns": []})["columns"].append(
            {"column": c.column, "description_vi": c.description_vi, "concept": c.concept})
    return InferOutput.model_validate({"tables": list(tables.values()),
                                       "conventions": [c.model_dump() for c in notes.conventions]})


def proposal_from(messages) -> InferOutput:
    assert "don_hang" in messages[1]["content"]
    return nest(InferredNotes(
        tables=[TableNote(table="don_hang", description_vi="Đơn hàng đã bán")],
        columns=[ColumnNote(table="don_hang", column="tien", description_vi="Giá trị đơn", concept="Doanh thu"),
                 ColumnNote(table="don_hang", column="trang_thai", description_vi="Trạng thái đơn")],
        conventions=[ConventionNote(text="Loại đơn trang_thai = 'huy' khi tính doanh thu", reason="có giá trị 'huy'"),
                     ConventionNote(text="Không có gì", reason="")],
    ))


@pytest.fixture()
def client_factory(tmp_path: Path, catalog):
    made: list[WorkspaceRegistry] = []

    def make(script=None, fake_llm=False):
        workspaces = WorkspaceRegistry(tmp_path / f"ws{len(made)}", catalog, limits=ImportLimits())
        made.append(workspaces)
        app = create_app(
            Settings(planner=False, workspace_root=str(tmp_path / f"ws{len(made)}")),
            catalog=catalog, registry=model_registry(tmp_path), workspaces=workspaces, fake_llm=fake_llm,
            llm_factory=None if fake_llm else (lambda _: FakeLLM(list(script or []))),
        )
        return TestClient(app)

    yield make
    for workspaces in made:
        workspaces.close()


def upload(client: TestClient) -> str:
    response = client.post("/api/workspaces", data={"name": "Cửa hàng"}, files=[
        ("files", csv_upload("don_hang.csv", "ma_don,tien,trang_thai\n1,10,xong\n2,5,huy\n")),
    ])
    assert response.status_code == 201
    return response.json()["id"]


def test_infer_review_apply_flow(client_factory):
    with client_factory([proposal_from, proposal_from]) as client:
        wid = upload(client)
        assert client.get(f"/api/workspaces/{wid}/proposals").status_code == 404
        client.put(f"/api/workspaces/{wid}/notes", json={
            "conventions_vi": ["Quy tắc của người dùng"],
            "tables": {"don_hang": {"columns": {"trang_thai": "Do tôi viết"}}},
        })
        proposed = client.post(f"/api/workspaces/{wid}/infer", json={}).json()
        assert [c["column"] for c in proposed["columns"]] == ["tien"]  # user-edited column never proposed
        assert proposed["model_id"] == "fake" and len(proposed["conventions"]) == 2
        assert client.get(f"/api/workspaces/{wid}/proposals").json()["columns"] == proposed["columns"]

        applied = client.post(f"/api/workspaces/{wid}/proposals/apply",
                              json={"tables": ["don_hang"], "columns": ["don_hang.tien"], "conventions": [0]})
        assert applied.status_code == 200
        body = client.get(f"/api/workspaces/{wid}/schema").json()
        table = next(t for t in body["tables"] if t["name"] == "don_hang")
        columns = {c["name"]: c["description_vi"] for c in table["columns"]}
        assert table["description_vi"] == "Đơn hàng đã bán"
        assert columns["tien"] == "Giá trị đơn (khái niệm: Doanh thu)"
        assert columns["trang_thai"] == "Do tôi viết"
        assert body["conventions_vi"] == ["Quy tắc của người dùng", "Loại đơn trang_thai = 'huy' khi tính doanh thu"]
        assert client.get(f"/api/workspaces/{wid}/proposals").status_code == 404

        again = client.post(f"/api/workspaces/{wid}/infer").json()
        assert again["columns"] == [] and again["tables"] == []  # accepted fields count as reviewed
        assert client.delete(f"/api/workspaces/{wid}/proposals").status_code == 204
        assert client.delete(f"/api/workspaces/{wid}/proposals").status_code == 404
        assert client.post(f"/api/workspaces/{wid}/proposals/apply", json={}).status_code == 404


def test_infer_rejects_samples_and_reports_model_errors(client_factory, monkeypatch):
    def broken(_messages):
        raise LLMError("hỏng với khóa bi-mat-123")

    monkeypatch.setenv("VIQA_API_BASE", "bi-mat-123")
    with client_factory([broken]) as client:
        assert client.post("/api/workspaces/olist/infer").status_code == 403
        assert client.post("/api/workspaces/khong_co/infer").status_code == 404
        wid = upload(client)
        assert client.post(f"/api/workspaces/{wid}/infer", json={"model_id": "khong_co"}).status_code == 400
        failed = client.post(f"/api/workspaces/{wid}/infer")
        assert failed.status_code == 502 and "bi-mat-123" not in failed.json()["detail"]
        assert client.get(f"/api/workspaces/{wid}/proposals").status_code == 404


def test_fake_mode_uses_deterministic_heuristic(client_factory):
    with client_factory(fake_llm=True) as client:
        wid = upload(client)
        proposed = client.post(f"/api/workspaces/{wid}/infer").json()
        assert proposed["model_id"] == "fake"
        assert {c["column"]: c["description_vi"] for c in proposed["columns"]}["ma_don"] == "Mã don"


def test_wide_schemas_are_inferred_in_table_groups():
    """T22c: groups of whole tables, at most 40 columns per call; results and usage are merged."""
    from viqa.workspaces.infer import chunk_tables
    wide = SchemaContext(tables=[
        TableInfo(name=f"t{i}", row_count=1, columns=[ColumnInfo(name=f"c{j}", dtype="INTEGER") for j in range(15)])
        for i in range(4)
    ])
    assert [[t.name for t in part.tables] for part in chunk_tables(wide)] == [["t0", "t1"], ["t2", "t3"]]
    llm = FakeLLM([
        nest(InferredNotes(columns=[ColumnNote(table="t0", column="c0", description_vi="Một")],
                           conventions=[ConventionNote(text="Quy tắc A")])),
        nest(InferredNotes(columns=[ColumnNote(table="t3", column="c1", description_vi="Hai")],
                           conventions=[ConventionNote(text="Quy tắc A")])),
    ])
    notes, usage = infer_notes(llm, wide)
    assert usage.calls == 2 and len(llm.calls) == 2
    assert "Bảng t2" not in llm.calls[0][1]["content"] and "Bảng t2" in llm.calls[1][1]["content"]
    assert [(c.table, c.column) for c in notes.columns] == [("t0", "c0"), ("t3", "c1")]
    assert [c.text for c in notes.conventions] == ["Quy tắc A"]
