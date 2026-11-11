"""T26a: workspace knowledge (catalog + rules uploaded by the user) over the general field dictionary (D17)."""
from __future__ import annotations

import io

from openpyxl import Workbook

from tests.test_t22 import client_factory, proposal_from, upload  # noqa: F401  (fixture re-export)
from viqa.contracts import ColumnInfo, SchemaContext, TableInfo
from viqa.knowledge.fields import FieldDictionary, FieldEntry, fill_general, load_fields
from viqa.workspaces.catalog_file import CatalogFileError, catalog_csv, read_rows, rules_from_file


def dictionary() -> FieldDictionary:
    return FieldDictionary([
        FieldEntry(names=["order_id", "ma_don"], description_vi="Mã đơn hàng", concept="Đơn hàng"),
        FieldEntry(names=["tien", "amount"], description_vi="Số tiền", concept="Doanh thu"),
    ])


def test_dictionary_matches_whole_folded_names_only():
    fields = dictionary()
    assert fields.match("Mã_Đơn").description_vi == "Mã đơn hàng"
    assert fields.match("ORDER_ID").concept == "Đơn hàng"
    assert fields.match("order_id_cu") is None and fields.match("ma") is None


def test_fill_general_only_touches_columns_without_description():
    schema = SchemaContext(tables=[TableInfo(name="don", columns=[
        ColumnInfo(name="ma_don", dtype="INTEGER"),
        ColumnInfo(name="tien", dtype="DOUBLE", description_vi="Tiền khách trả"),
        ColumnInfo(name="ghi_chu", dtype="VARCHAR"),
    ])])
    filled, general = fill_general(schema, dictionary())
    columns = {c.name: c.description_vi for c in filled.tables[0].columns}
    assert columns == {"ma_don": "Mã đơn hàng (tri thức chung)", "tien": "Tiền khách trả", "ghi_chu": ""}
    assert general == {"don.ma_don": "Mã đơn hàng"}
    assert schema.tables[0].columns[0].description_vi == ""  # input untouched
    placeholder = schema.model_copy(update={"tables": [TableInfo(name="don", columns=[
        ColumnInfo(name="Ma_Don", dtype="INTEGER", description_vi='Cột "MaDon"')])]})
    assert fill_general(placeholder, dictionary())[0].tables[0].columns[0].description_vi.startswith("Mã đơn hàng")


def test_builtin_field_dictionary_loads_and_has_no_duplicate_names():
    entries = load_fields()
    names = [name for entry in entries for name in FieldDictionary([entry]).names()]
    assert entries and len(names) == len(set(names))


def test_read_rows_accepts_csv_variants_and_xlsx():
    text = "Bảng;Trường;Ý nghĩa;Khái niệm\ndon;tien;Tiền khách trả;Doanh thu\n"
    assert read_rows("catalog.csv", text.encode("utf-8-sig")) == [
        {"table": "don", "column": "tien", "description": "Tiền khách trả", "concept": "Doanh thu", "row": "2"}]
    book = Workbook()
    sheet = book.active
    sheet.append(["table", "column", "description"])
    sheet.append(["don", "", "Các đơn hàng"])
    buffer = io.BytesIO()
    book.save(buffer)
    assert read_rows("c.xlsx", buffer.getvalue())[0] == {
        "table": "don", "column": "", "description": "Các đơn hàng", "concept": "", "row": "2"}
    for bad in [("c.csv", b"a,b\n1,2\n"), ("c.pdf", b"x"), ("c.csv", b"")]:
        try:
            read_rows(*bad)
        except CatalogFileError:
            continue
        raise AssertionError(bad)


def test_rules_from_text_markdown_and_csv():
    assert rules_from_file("r.md", "# Quy tắc\n- Bỏ đơn hủy\n2. Doanh thu không gồm phí ship\n\n".encode()) == [
        "Bỏ đơn hủy", "Doanh thu không gồm phí ship"]
    assert rules_from_file("r.csv", "quy_tac,ly_do\nBỏ đơn hủy,vì\n".encode()) == ["Bỏ đơn hủy"]


def test_upload_catalog_and_rules_then_sources_in_schema(client_factory):  # noqa: F811
    with client_factory([proposal_from]) as client:
        wid = upload(client)  # table don_hang: ma_don, tien, trang_thai
        before = client.get(f"/api/workspaces/{wid}/schema").json()
        sources = {c["name"]: c["source"] for c in before["tables"][0]["columns"]}
        assert sources == {"ma_don": "general", "tien": "general", "trang_thai": "general"}

        csv_text = ("bang,truong,y_nghia,khai_niem\n"
                    "don_hang,,Đơn bán lẻ,\n"
                    "don_hang,tien,Tiền khách trả,Doanh thu\n"
                    "don_hang,khong_co,Gì đó,\n"
                    "bang_la,tien,X,\n"
                    "don_hang,trang_thai,,\n")
        result = client.post(f"/api/workspaces/{wid}/catalog",
                              files={"file": ("catalog.csv", csv_text.encode("utf-8"), "text/csv")})
        assert result.status_code == 200
        body = result.json()
        assert body["applied_tables"] == 1 and body["applied_columns"] == 1
        assert [item["row"] for item in body["skipped"]] == [4, 5, 6]

        client.post(f"/api/workspaces/{wid}/infer")
        client.post(f"/api/workspaces/{wid}/proposals/apply", json={"columns": ["don_hang.trang_thai"]})
        schema = client.get(f"/api/workspaces/{wid}/schema").json()
        table = schema["tables"][0]
        columns = {c["name"]: c for c in table["columns"]}
        assert table["description_vi"] == "Đơn bán lẻ" and table["source"] == "workspace"
        assert columns["tien"]["description_vi"] == "Tiền khách trả (khái niệm: Doanh thu)"
        assert columns["tien"]["source"] == "workspace" and columns["trang_thai"]["source"] == "ai"
        assert columns["ma_don"]["source"] == "general" and columns["ma_don"]["description_vi"] == 'Cột "ma_don"'
        assert columns["ma_don"]["general_vi"]

        rules = client.post(f"/api/workspaces/{wid}/rules",
                            files={"file": ("rules.txt", "Bỏ đơn huy\n\nBỏ đơn huy\n".encode(), "text/plain")})
        assert rules.status_code == 200 and rules.json()["added"] == 1
        assert client.get(f"/api/workspaces/{wid}/schema").json()["conventions_vi"] == ["Bỏ đơn huy"]

        template = client.get(f"/api/workspaces/{wid}/catalog.csv")
        assert template.status_code == 200 and template.headers["content-type"].startswith("text/csv")
        assert template.content.startswith(b"\xef\xbb\xbf")  # BOM so Excel opens Vietnamese correctly
        lines = template.content.decode("utf-8-sig").splitlines()
        assert lines[0] == "bang,truong,kieu,y_nghia,khai_niem"
        assert "don_hang,tien,DOUBLE,Tiền khách trả,Doanh thu" in lines or any(
            line.startswith("don_hang,tien,") and line.endswith(",Tiền khách trả,Doanh thu") for line in lines)


def test_upload_errors(client_factory):  # noqa: F811
    with client_factory() as client:
        assert client.post("/api/workspaces/olist/catalog",
                           files={"file": ("c.csv", b"bang,truong,y_nghia\n", "text/csv")}).status_code == 403
        wid = upload(client)
        bad = client.post(f"/api/workspaces/{wid}/catalog", files={"file": ("c.csv", b"x,y\n1,2\n", "text/csv")})
        assert bad.status_code == 400 and "bang" in bad.json()["detail"]
        too_many = "\n".join(f"Quy tắc {i}" for i in range(31)).encode()
        assert client.post(f"/api/workspaces/{wid}/rules",
                           files={"file": ("r.txt", too_many, "text/plain")}).status_code == 400


def test_catalog_csv_splits_concept():
    schema = SchemaContext(tables=[TableInfo(name="t", description_vi="Bảng", columns=[
        ColumnInfo(name="a", dtype="INTEGER", description_vi="Số tiền (khái niệm: Doanh thu)")])])
    lines = catalog_csv(schema).decode("utf-8-sig").splitlines()
    assert lines == ["bang,truong,kieu,y_nghia,khai_niem", "t,,,Bảng,", "t,a,INTEGER,Số tiền,Doanh thu"]


def test_prompt_marks_general_knowledge_as_reference_without_extra_filters():
    text = SchemaContext(tables=[], knowledge=["Doanh thu: tổng tiền"]).to_prompt()
    assert "không tự thêm điều kiện lọc" in text


def test_answer_records_knowledge_ids_for_chips(catalog, monkeypatch, tmp_path):
    from tests.test_api_app import create_session, events, make_client
    from viqa.config import Settings

    settings = Settings(row_limit=100, max_repairs=1, planner=False, knowledge=True)
    with make_client(catalog, monkeypatch, tmp_path, settings=settings) as client:
        sid = create_session(client)
        question = {"question": "Doanh thu theo trạng thái đơn"}
        answer = events(client.post(f"/api/sessions/{sid}/ask", json=question))[-2][1]
        refs = answer["knowledge_refs"]
        assert refs and [ref["title"] for ref in refs] == answer["knowledge_used"]
        assert all("/" in ref["id"] for ref in refs)
        pack, slug = refs[0]["id"].split("/")
        assert client.get(f"/api/knowledge/{pack}/{slug}").status_code == 200
