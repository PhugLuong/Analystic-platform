"""T17d: chart edit by instruction, SQL explanation, starter questions."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from viqa.api.store import SessionStore
from viqa.chart import CHART_RULES, validate_encoding
from viqa.chartedit import ChartEditError, edit_chart
from viqa.contracts import ChartChannelOut, ChartEditOutput, ExplainOutput, SQLCandidate, StartersOutput
from viqa.explain import explain_sql
from viqa.llm import FakeLLM, LLMError
from viqa.starters import schema_sha, suggest_starters

WEB_TYPES = Path(__file__).resolve().parents[1] / "web" / "src" / "chart" / "chartTypes.ts"
COLUMNS = {"vung": "str", "kenh": "str", "doanh_thu": "num", "ngay": "time"}


def edit_output(kind: str, *channels: tuple[str, str, str], explanation: str = "Đã đổi") -> ChartEditOutput:
    return ChartEditOutput(chart_kind=kind, explanation=explanation,  # type: ignore[arg-type]
                           channels=[ChartChannelOut(channel=c, field=f, aggregate=a)  # type: ignore[arg-type]
                                     for c, f, a in channels])


def test_server_chart_rules_match_the_web_chart_types():
    text = WEB_TYPES.read_text(encoding="utf-8")
    parsed = {}
    for kind, required, optional in re.findall(r"^\s+(\w+): \{ label: .*?types\((\{.*?\})(?:, (\{.*?\}))?\)", text,
                                               flags=re.MULTILINE):
        def load(literal: str) -> dict[str, set[str]]:
            data = json.loads(re.sub(r"(\w+):", r'"\1":', literal)) if literal else {}
            return {channel: set(kinds) for channel, kinds in data.items()}
        parsed[kind] = (load(required), load(optional))
    assert parsed == CHART_RULES


@pytest.mark.parametrize(("kind", "channels", "reason"), [
    ("barV", {"x": {"field": "vung", "aggregate": "none"}, "y": {"field": "doanh_thu", "aggregate": "sum"}}, None),
    ("table", {}, None),
    ("donut", {}, "Loại biểu đồ không hợp lệ"),
    ("barV", {"x": {"field": "vung"}, "y": {"field": "doanh_thu"}, "size": {"field": "doanh_thu"}},
     "không có kênh size"),
    ("barV", {"x": {"field": "tinh"}, "y": {"field": "doanh_thu"}}, "Không có cột tinh"),
    ("barV", {"x": {"field": "doanh_thu"}, "y": {"field": "vung"}}, "không nhận cột doanh_thu"),
    ("barV", {"x": {"field": "vung"}, "y": {"field": "doanh_thu", "aggregate": "median"}}, "Phép gộp không hợp lệ"),
    ("stackedBar", {"x": {"field": "vung"}, "y": {"field": "doanh_thu"}}, "cần kênh color"),
    ("line", {"x": {"field": "ngay"}, "y": {"field": "doanh_thu"}, "color": {"field": "ngay"}}, "không nhận cột ngay"),
    ("scatter", {"x": {"field": "doanh_thu"}, "y": {"field": "doanh_thu"}}, "Mỗi cột chỉ dùng cho một kênh"),
])
def test_validate_encoding_explains_what_cannot_be_drawn(kind, channels, reason):
    message = validate_encoding(kind, channels, COLUMNS)
    if reason is None:
        assert message is None
    else:
        assert message is not None and reason in message


def test_edit_chart_returns_a_valid_encoding_in_one_call():
    llm = FakeLLM([edit_output("barH", ("x", "doanh_thu", "none"), ("y", "vung", "none"), explanation=" Cột ngang ")])
    current = {"chartKind": "barV", "channels": {"x": {"field": "vung", "aggregate": "none"}}, "ordered": True}
    encoding, explanation, usage = edit_chart(llm, "đổi sang cột ngang", COLUMNS, current, ordered=True)
    assert encoding == {"chartKind": "barH", "ordered": True, "channels": {
        "x": {"field": "doanh_thu", "aggregate": "none"}, "y": {"field": "vung", "aggregate": "none"}}}
    assert explanation == "Cột ngang" and usage.calls == 1
    system = llm.calls[0][0]["content"]
    assert "barH (cột ngang): bắt buộc x (num), y (bool/str)" in system and '"chartKind": "barV"' in system
    assert "- doanh_thu (num)" in system and llm.calls[0][1]["content"] == "đổi sang cột ngang"


def test_edit_chart_retries_once_with_the_reason_then_gives_up():
    wrong = edit_output("stackedBar", ("x", "vung", "none"), ("y", "doanh_thu", "sum"))
    right = edit_output("stackedBar", ("x", "vung", "none"), ("y", "doanh_thu", "sum"), ("color", "kenh", "none"))
    llm = FakeLLM([wrong, right])
    encoding, _, usage = edit_chart(llm, "cột chồng", COLUMNS, None, ordered=False)
    assert encoding["channels"]["color"] == {"field": "kenh", "aggregate": "none"} and usage.calls == 2
    assert "cần kênh color" in llm.calls[1][-1]["content"] and "chưa có" in llm.calls[0][0]["content"]
    with pytest.raises(ChartEditError, match="cần kênh color"):
        edit_chart(FakeLLM([wrong, wrong]), "cột chồng", COLUMNS, None, ordered=False)


def test_explain_uses_only_the_tables_the_query_reads(catalog):
    steps = [" 1. Lấy bảng products ", "", "Bước 2: Đếm"] + ["Bước"] * 8
    llm = FakeLLM([ExplainOutput(summary=" Đếm sản phẩm ", steps=steps)])
    output, _ = explain_sql(llm, "Có bao nhiêu sản phẩm?", "SELECT COUNT(*) FROM products", catalog.schema_context(),
                            ["products"])
    assert output.summary == "Đếm sản phẩm" and output.steps[:2] == ["Lấy bảng products", "Đếm"]
    assert len(output.steps) == 6 and output.steps[2] == "Bước"
    system = llm.calls[0][0]["content"]
    assert "Bảng products" in system and "Bảng orders" not in system and "aisle_id -> aisles" not in system
    assert "SELECT COUNT(*) FROM products" in llm.calls[0][1]["content"]


def test_starters_are_trimmed_unique_and_capped(catalog):
    llm = FakeLLM([StartersOutput(questions=[" A ", "a", "", "B", "C", "D", "E", "F", "G"])])
    questions, _ = suggest_starters(llm, catalog.schema_context())
    assert questions == ["A", "B", "C", "D", "E", "F"]
    schema = catalog.schema_context()
    changed = schema.model_copy(update={"conventions": [*schema.conventions, "Quy ước mới"]})
    assert schema_sha(schema) != schema_sha(changed)


def test_store_keeps_starters_per_schema_and_drops_them_with_the_workspace():
    store = SessionStore(":memory:")
    store.save_starters("ws", "sha-a", "fake", ["Q1"])
    assert store.get_starters("ws", "sha-a") == ["Q1"]
    assert store.get_starters("ws", "sha-b") is None  # schema changed: regenerate
    store.drop_workspace("ws")
    assert store.get_starters("ws", "sha-a") is None


def scripted(by_schema: dict[type, list[object]], calls: list[str]):
    """A factory whose clients answer from shared per-schema queues and log each schema asked for."""
    def factory(_):
        class Client:
            def complete(self, messages, schema):
                calls.append(schema.__name__)
                queue = by_schema.get(schema, [])
                if not queue:
                    raise LLMError("hết kịch bản")
                return queue.pop(0), __import__("viqa.contracts", fromlist=["Usage"]).Usage(calls=1)
        return Client()
    return factory


def ask_one(client, sid: str) -> dict:
    from tests.test_api_app import events

    stream = events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Có bao nhiêu sản phẩm?"}))
    return stream[-2][1]


def test_chart_edit_endpoint_saves_the_encoding_and_reports_rule_errors(catalog, monkeypatch, tmp_path):
    from tests.test_api_app import create_session, make_client

    calls: list[str] = []
    sql = "SELECT product_name, product_id FROM products ORDER BY 2"
    scripts = {SQLCandidate: [SQLCandidate(sql=sql)],
               ChartEditOutput: [edit_output("barH", ("x", "product_id", "none"), ("y", "product_name", "none")),
                                 edit_output("pie"), edit_output("pie")]}
    with make_client(catalog, monkeypatch, tmp_path, scripted(scripts, calls)) as client:
        sid = create_session(client)
        rid = ask_one(client, sid)["id"]
        edited = client.post(f"/api/sessions/{sid}/results/{rid}/chart-edit", json={"instruction": "cột ngang"})
        assert edited.status_code == 200
        body = edited.json()
        assert body["encoding"]["chartKind"] == "barH" and body["encoding"]["ordered"] is True and body["explanation"]
        assert client.get(f"/api/sessions/{sid}/results/{rid}").json()["encoding"] == body["encoding"]
        failed = client.post(f"/api/sessions/{sid}/results/{rid}/chart-edit", json={"instruction": "biểu đồ tròn"})
        assert failed.status_code == 422 and "cần kênh" in failed.json()["detail"]
        assert client.post(f"/api/sessions/{sid}/results/kq_9/chart-edit", json={"instruction": "x"}).status_code == 404
        assert client.post(f"/api/sessions/{sid}/results/{rid}/chart-edit", json={"instruction": ""}).status_code == 422
    assert calls.count("ChartEditOutput") == 3


def test_chart_edit_refuses_a_result_without_rows(catalog, monkeypatch, tmp_path):
    from tests.test_api_app import create_session, make_client

    calls: list[str] = []
    scripts = {SQLCandidate: [SQLCandidate(sql="DELETE FROM products")]}
    with make_client(catalog, monkeypatch, tmp_path, scripted(scripts, calls)) as client:
        sid = create_session(client)
        record = ask_one(client, sid)
        assert record["status"] == "blocked"
        response = client.post(f"/api/sessions/{sid}/results/{record['id']}/chart-edit", json={"instruction": "x"})
        assert response.status_code == 400
    assert "ChartEditOutput" not in calls


def test_explain_endpoint_calls_the_model_once_then_serves_the_saved_text(catalog, monkeypatch, tmp_path):
    from tests.test_api_app import create_session, make_client

    calls: list[str] = []
    scripts = {SQLCandidate: [SQLCandidate(sql="SELECT COUNT(*) AS n FROM products")],
               ExplainOutput: [ExplainOutput(summary="Đếm số sản phẩm", steps=["Đọc bảng products", "Đếm dòng"])]}
    with make_client(catalog, monkeypatch, tmp_path, scripted(scripts, calls)) as client:
        sid = create_session(client)
        rid = ask_one(client, sid)["id"]
        first = client.post(f"/api/sessions/{sid}/results/{rid}/explain")
        second = client.post(f"/api/sessions/{sid}/results/{rid}/explain", json={})
        assert first.status_code == second.status_code == 200
        assert first.json() == {"id": rid, "cached": False,
                                "explanation": {"summary": "Đếm số sản phẩm",
                                                "steps": ["Đọc bảng products", "Đếm dòng"]}}
        assert second.json()["cached"] is True and second.json()["explanation"] == first.json()["explanation"]
        assert client.post(f"/api/sessions/{sid}/results/kq_9/explain").status_code == 404
    assert calls.count("ExplainOutput") == 1


def test_explain_failure_is_a_bad_gateway_without_secrets(catalog, monkeypatch, tmp_path):
    from tests.test_api_app import create_session, make_client

    def factory(_):
        class Client:
            def complete(self, messages, schema):
                if schema is SQLCandidate:
                    from viqa.contracts import Usage
                    return SQLCandidate(sql="SELECT 1 AS n"), Usage(calls=1)
                raise LLMError("lỗi với khóa sk-test-SECRET")
        return Client()

    with make_client(catalog, monkeypatch, tmp_path, factory) as client:
        sid = create_session(client)
        rid = ask_one(client, sid)["id"]
        response = client.post(f"/api/sessions/{sid}/results/{rid}/explain")
        assert response.status_code == 502 and "sk-test-SECRET" not in response.json()["detail"]


def test_starters_endpoint_caches_until_the_schema_changes(catalog, monkeypatch, tmp_path):
    from tests.test_api_app import make_client

    calls: list[str] = []
    scripts = {StartersOutput: [StartersOutput(questions=["Có bao nhiêu sản phẩm?", "Top 3 sản phẩm"])]}
    with make_client(catalog, monkeypatch, tmp_path, scripted(scripts, calls)) as client:
        first = client.get("/api/workspaces/olist/starters")
        second = client.get("/api/workspaces/olist/starters")
        assert first.json() == {"questions": ["Có bao nhiêu sản phẩm?", "Top 3 sản phẩm"], "cached": False}
        assert second.json() == {"questions": first.json()["questions"], "cached": True}
        assert client.get("/api/workspaces/ws_missing/starters").status_code == 404
        assert client.get("/api/workspaces/olist/starters?model_id=nope").status_code == 200  # cache is per schema
    assert calls == ["StartersOutput"]


def test_dev_fake_mode_supports_the_three_calls():
    from viqa.api.devfake import ScriptedLLM

    llm = ScriptedLLM()
    table, _ = llm.complete([{"role": "user", "content": "chuyển thành bảng"}], ChartEditOutput)
    assert table.chart_kind == "table" and validate_encoding("table", {}, {}) is None
    other, _ = llm.complete([{"role": "user", "content": "cột ngang"}], ChartEditOutput)
    assert validate_encoding(other.chart_kind, {}, COLUMNS) is not None
    assert llm.complete([], ExplainOutput)[0].steps
    assert len(llm.complete([], StartersOutput)[0].questions) == 4


def test_validate_encoding_accepts_the_t50b_kinds():
    columns = {"a": "num", "b": "num", "g": "str"}
    ok = {"x": {"field": "a"}, "y": {"field": "b"}, "color": {"field": "g"}}
    assert validate_encoding("regression", ok, columns) is None
    assert validate_encoding("density", {"x": {"field": "a"}}, columns) is None
    assert validate_encoding("lollipop", {"x": {"field": "g"}, "y": {"field": "a"}}, columns) is None
    assert validate_encoding("strip", {"y": {"field": "a"}}, columns) is None


def test_validate_encoding_rejects_a_bad_regression():
    columns = {"a": "num", "g": "str"}
    assert "cần kênh y" in validate_encoding("regression", {"x": {"field": "a"}}, columns)
    assert "không nhận cột g" in validate_encoding("regression", {"x": {"field": "g"}, "y": {"field": "a"}}, columns)
