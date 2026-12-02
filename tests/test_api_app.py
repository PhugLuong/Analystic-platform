import json

import yaml
from fastapi.testclient import TestClient

from viqa.api.app import create_app
from viqa.api.models import ModelRegistry
from viqa.config import Settings
from viqa.contracts import ClarifyPlannerOutput, SQLCandidate
from viqa.llm import FakeLLM


def make_registry(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "models.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "default": "fake",
                "models": [
                    {
                        "id": "fake",
                        "label": "Fake model",
                        "model": "provider/fake",
                        "json_mode": "json_schema",
                        "requires_env": ["FAKE_KEY"],
                    },
                    {
                        "id": "unavailable",
                        "label": "Unavailable",
                        "model": "provider/missing",
                        "json_mode": "prompt",
                        "requires_env": ["MISSING_KEY"],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    return ModelRegistry.load(path)


def make_client(catalog, monkeypatch, tmp_path, factory=None, registry=None, settings=None, session_max_results=500):
    monkeypatch.setenv("FAKE_KEY", "sk-test-SECRET")
    monkeypatch.setenv("FAKE_BASE", "https://fake.invalid/v1")
    monkeypatch.delenv("MISSING_KEY", raising=False)
    catalog.manifest["dataset"] = {"name": "Tiny Retail"}
    catalog.manifest["conventions_vi"] = ["Mỗi dòng là một bản ghi thử nghiệm"]
    registry = registry or make_registry(tmp_path)
    if factory is None:
        def factory(_):
            return FakeLLM([SQLCandidate(sql="SELECT SUM(product_id) AS total FROM products")])
    app = create_app(settings or Settings(row_limit=100, max_repairs=1, planner=False, knowledge=False),
                     catalog=catalog, llm_factory=factory, registry=registry, sessions_db=":memory:",
                     session_max_results=session_max_results)
    return TestClient(app)


def events(response):
    parsed = []
    for block in response.text.strip().split("\n\n"):
        lines = block.splitlines()
        parsed.append((lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))))
    return parsed


def create_session(client):
    response = client.post("/api/sessions")
    assert response.status_code == 200
    return response.json()["session_id"]


def test_schema_preview_health_and_docs_contract(catalog, monkeypatch, tmp_path):
    with make_client(catalog, monkeypatch, tmp_path) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {
            "status": "ok", "dataset": "Tiny Retail", "tables": 5, "fake_llm": False, "workspaces": 1,
        }

        schema = client.get("/api/schema").json()
        assert schema["dataset"] == "Tiny Retail"
        assert schema["conventions_vi"] == ["Mỗi dòng là một bản ghi thử nghiệm"]
        products = next(table for table in schema["tables"] if table["name"] == "products")
        assert products["description_vi"] == "Sản phẩm"
        assert next(column for column in products["columns"] if column["name"] == "product_name") == {
            "name": "product_name",
            "duckdb_type": "VARCHAR",
            "kind": "str",
            "description_vi": "Tên sản phẩm",
        }
        assert schema["foreign_keys"]

        preview = client.get("/api/tables/products/preview?limit=2")
        assert preview.status_code == 200
        body = preview.json()
        assert body["name"] == "products" and body["row_count"] == 3
        assert isinstance(body["rows"][0][0], int)
        assert body["columns"][0]["kind"] == "num"
        assert client.get('/api/tables/orders%22%3B%20DROP/preview').status_code == 404
        assert client.get("/api/tables/missing/preview").status_code == 404
        assert client.get("/api/tables/products/preview?limit=0").status_code == 422
        assert client.get("/api/tables/products/preview?limit=201").status_code == 422

        paths = set(client.get("/openapi.json").json()["paths"])
        assert paths == {
            "/api/health",
            "/api/auth/login",
            "/api/auth/logout",
            "/api/auth/me",
            "/api/auth/register",
            "/api/auth/reset-request",
            "/api/users",
            "/api/users/{uid}",
            "/api/schema",
            "/api/tables/{name}/preview",
            "/api/models",
            "/api/sessions",
            "/api/sessions/{sid}",
            "/api/sessions/{sid}/results",
            "/api/sessions/{sid}/results/{rid}",
            "/api/sessions/{sid}/results/{rid}/encoding",
            "/api/sessions/{sid}/results/{rid}/chart-edit",
            "/api/sessions/{sid}/manual-chart",
            "/api/sessions/{sid}/results/{rid}/explain",
            "/api/sessions/{sid}/results/{rid}/report",
            "/api/sessions/{sid}/report",
            "/api/workspaces/{wid}/starters",
            "/api/sessions/{sid}/ask",
            "/api/workspaces",
            "/api/workspaces/{wid}",
            "/api/workspaces/{wid}/tables",
            "/api/workspaces/{wid}/tables/{table}",
            "/api/workspaces/{wid}/notes",
            "/api/workspaces/{wid}/infer",
            "/api/workspaces/{wid}/proposals",
            "/api/workspaces/{wid}/proposals/apply",
            "/api/workspaces/{wid}/schema",
            "/api/workspaces/{wid}/page",
            "/api/workspaces/{wid}/pages",
            "/api/workspaces/{wid}/pages/{pid}",
            "/api/workspaces/{wid}/pages/{pid}/duplicate",
            "/api/workspaces/{wid}/relations",
            "/api/workspaces/{wid}/relations/detect",
            "/api/workspaces/{wid}/model-layout",
            "/api/workspaces/{wid}/catalog",
            "/api/workspaces/{wid}/rules",
            "/api/workspaces/{wid}/catalog.csv",
            "/api/workspaces/{wid}/chart-data",
            "/api/workspaces/{wid}/tables/{name}/preview",
            "/api/knowledge",
            "/api/knowledge/search",
            "/api/knowledge/{pack}/{slug}",
        }


def test_models_response_does_not_expose_secrets_or_private_configuration(catalog, monkeypatch, tmp_path):
    with make_client(catalog, monkeypatch, tmp_path) as client:
        response = client.get("/api/models")
        assert response.status_code == 200
        raw = response.text
        assert "sk-test-SECRET" not in raw
        assert "https://fake.invalid/v1" not in raw
        assert '"model"' not in raw and "requires_env" not in raw and "api_key_env" not in raw
        assert response.json()[0]["available"] is True
        assert response.json()[1]["available"] is False


def test_preview_respects_requested_limit(catalog, monkeypatch, tmp_path):
    with make_client(catalog, monkeypatch, tmp_path) as client:
        response = client.get("/api/tables/order_products/preview?limit=3")

    assert response.status_code == 200
    assert len(response.json()["rows"]) == 3


def test_ask_internal_error_redacts_model_secrets(catalog, monkeypatch, tmp_path):
    monkeypatch.setenv("MISTRAL_API_KEY", "sk-test-SECRET")
    monkeypatch.setenv("VIQA_MISTRAL_API_BASE", "https://fake.invalid/v1")
    path = tmp_path / "models.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "default": "mistral",
                "models": [
                    {
                        "id": "mistral",
                        "label": "Mistral",
                        "model": "openai/fake",
                        "json_mode": "json_schema",
                        "api_base_env": "VIQA_MISTRAL_API_BASE",
                        "api_key_env": "MISTRAL_API_KEY",
                        "requires_env": ["VIQA_MISTRAL_API_BASE", "MISTRAL_API_KEY"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    def broken_factory(_):
        raise RuntimeError("boom sk-test-SECRET https://fake.invalid/v1")

    registry = ModelRegistry.load(path)
    with make_client(catalog, monkeypatch, tmp_path, broken_factory, registry) as client:
        sid = create_session(client)
        raw = client.post(f"/api/sessions/{sid}/ask", json={"question": "boom"}).text

    assert "sk-test-SECRET" not in raw
    assert "fake.invalid" not in raw


def test_ask_empty_query_result_has_empty_status(catalog, monkeypatch, tmp_path):
    def factory(_):
        return FakeLLM([SQLCandidate(sql="SELECT product_id FROM products WHERE FALSE")])

    with make_client(catalog, monkeypatch, tmp_path, factory) as client:
        sid = create_session(client)
        stream = events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Không có dòng"}))

    answer = stream[-2][1]
    assert answer["status"] == "empty"
    assert answer["row_count"] == 0


def test_ask_success_streams_ordered_events_and_stores_results(catalog, monkeypatch, tmp_path):
    def factory(_):
        return FakeLLM([SQLCandidate(sql="SELECT SUM(product_id) AS total FROM products")])

    with make_client(catalog, monkeypatch, tmp_path, factory) as client:
        sid = create_session(client)
        first = events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Tổng mã sản phẩm?"}))
        assert [name for name, _ in first] == ["schema", "sql", "result", "answer", "end"]
        answer = first[-2][1]
        assert answer["id"] == "kq_1" and answer["status"] == "ok"
        assert answer["tables_used"] == ["products"]
        assert answer["columns"] == [
            {"name": "total", "duckdb_type": "HUGEINT", "kind": "num", "computed": True, "label_vi": "", "unit": ""}
        ]
        assert isinstance(answer["rows"][0][0], int)

        second = events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Hỏi lại"}))
        assert second[-2][1]["id"] == "kq_2"
        summaries = client.get(f"/api/sessions/{sid}/results").json()
        assert len(summaries) == 2 and all("rows" not in item for item in summaries)
        assert "rows" in client.get(f"/api/sessions/{sid}/results/kq_1").json()


def test_session_management_lists_renames_validates_and_deletes(catalog, monkeypatch, tmp_path):
    with make_client(catalog, monkeypatch, tmp_path) as client:
        assert client.get("/api/sessions").status_code == 422
        created = client.post("/api/sessions", json={"workspace_id": "olist", "title": "Phân tích tuần"})
        assert created.status_code == 200
        body = created.json()
        assert body["title"] == "Phân tích tuần"
        sid = body["session_id"]

        listed = client.get("/api/sessions", params={"workspace_id": "olist"}).json()
        assert listed[0]["id"] == sid and listed[0]["result_count"] == 0
        renamed = client.patch(f"/api/sessions/{sid}", json={"title": "  Báo cáo tháng  "})
        assert renamed.status_code == 200 and renamed.json()["title"] == "Báo cáo tháng"
        assert client.patch(f"/api/sessions/{sid}", json={"title": " "}).status_code == 422
        assert client.patch(f"/api/sessions/{sid}", json={"title": "x" * 81}).status_code == 422

        client.post(f"/api/sessions/{sid}/ask", json={"question": "Đếm sản phẩm"})
        deleted = client.delete(f"/api/sessions/{sid}")
        assert deleted.status_code == 204
        assert client.get(f"/api/sessions/{sid}/results").status_code == 404
        assert client.delete(f"/api/sessions/{sid}").status_code == 404


def test_ask_follow_up_validates_parent_and_records_relationship(catalog, monkeypatch, tmp_path):
    def factory(_):
        def response(messages):
            content = messages[-1]["content"]
            if "Kết quả cha đang được dùng như bảng tạm `kq_1`" in content:
                return SQLCandidate(sql="SELECT * FROM kq_1 LIMIT 1")
            if "xóa dữ liệu" in content.casefold():
                return SQLCandidate(sql="DELETE FROM products")
            return SQLCandidate(sql="SELECT product_id, product_name FROM products ORDER BY product_id")

        return FakeLLM([response])

    with make_client(catalog, monkeypatch, tmp_path, factory) as client:
        sid = create_session(client)
        root = events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Liệt kê sản phẩm"}))[-2][1]
        assert root["id"] == "kq_1"
        follow = client.post(
            f"/api/sessions/{sid}/ask",
            json={"question": "Chỉ lấy một dòng", "parent_id": "kq_1"},
        )
        assert follow.status_code == 200
        child = events(follow)[-2][1]
        assert child["parent_id"] == "kq_1"
        assert child["sql"].startswith("WITH kq_1 AS (")

        other_sid = create_session(client)
        cross_session = client.post(
            f"/api/sessions/{other_sid}/ask",
            json={"question": "Chỉ lấy một dòng", "parent_id": "kq_1"},
        )
        assert cross_session.status_code == 400
        assert cross_session.json()["detail"] == "Chỉ hỏi tiếp được từ một kết quả thành công trong phiên này"

        failed = events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Xóa dữ liệu"}))[-2][1]
        invalid_parent = client.post(
            f"/api/sessions/{sid}/ask",
            json={"question": "Hỏi tiếp", "parent_id": failed["id"]},
        )
        assert invalid_parent.status_code == 400
        assert client.post(
            f"/api/sessions/{sid}/ask", json={"question": "Hỏi tiếp", "parent_id": "bad"}
        ).status_code == 422


def test_ask_returns_conflict_when_session_is_full(catalog, monkeypatch, tmp_path):
    with make_client(catalog, monkeypatch, tmp_path, session_max_results=1) as client:
        sid = create_session(client)
        assert client.post(f"/api/sessions/{sid}/ask", json={"question": "Lần một"}).status_code == 200
        full = client.post(f"/api/sessions/{sid}/ask", json={"question": "Lần hai"})

    assert full.status_code == 409
    assert full.json() == {"detail": "Phiên đã đủ 1 kết quả, hãy tạo phiên mới"}


def test_ask_out_of_scope_streams_plan_and_stores_reason(catalog, monkeypatch, tmp_path):
    def factory(_):
        return FakeLLM([ClarifyPlannerOutput(
            question_type="out_of_scope", scope_reason="Không có dữ liệu chính sách", intent="", tables=[],
            metrics=[], dimensions=[], filters=[], answer_shape="other", suggestions=["Số đơn theo trạng thái"],
        )])

    settings = Settings(row_limit=100, max_repairs=1, planner=True, knowledge=False)
    with make_client(catalog, monkeypatch, tmp_path, factory, settings=settings) as client:
        sid = create_session(client)
        stream = events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Chính sách đổi trả?"}))

    assert [name for name, _ in stream] == ["schema", "plan", "answer", "end"]
    plan = stream[1][1]
    assert set(plan) == {
        "in_scope", "question_type", "scope_reason", "intent", "answer_shape", "tables", "suggestions",
    }
    assert plan["scope_reason"] and plan["in_scope"] is False and plan["question_type"] == "out_of_scope"
    assert plan["suggestions"] == ["Số đơn theo trạng thái"]
    answer = stream[-2][1]
    assert answer["status"] == "out_of_scope"
    assert answer["plan"]["scope_reason"] == "Không có dữ liệu chính sách"
    assert answer["warnings"] == []


def test_ask_repair_block_internal_error_and_validation(catalog, monkeypatch, tmp_path):
    scripts = {
        "repair": [
            SQLCandidate(sql="SELECT nope FROM products"),
            SQLCandidate(sql="SELECT COUNT(*) AS n FROM products"),
        ],
        "blocked": [SQLCandidate(sql="DELETE FROM products")],
    }

    class Broken:
        def complete(self, messages, schema):
            raise KeyError("boom")

    for script in ("repair", "blocked"):
        def scripted(_, values=scripts[script]):
            return FakeLLM(values)

        client = make_client(catalog, monkeypatch, tmp_path / script, scripted)
        with client:
            sid = create_session(client)
            stream = events(client.post(f"/api/sessions/{sid}/ask", json={"question": script}))
            names = [name for name, _ in stream]
            if script == "repair":
                assert names == ["schema", "sql", "repair", "result", "answer", "end"]
                assert stream[2][1]["error"]
                assert len(stream[-2][1]["attempts"]) == 2
            else:
                assert names == ["schema", "sql", "error", "answer", "end"]
                assert stream[-3][1]["safety"] is True
                assert stream[-2][1]["status"] == "blocked" and stream[-2][1]["rows"] == []

    broken = make_client(catalog, monkeypatch, tmp_path / "broken", lambda _: Broken())
    with broken:
        sid = create_session(broken)
        stream = events(broken.post(f"/api/sessions/{sid}/ask", json={"question": "boom"}))
        assert [name for name, _ in stream] == ["schema", "error", "answer", "end"]
        assert stream[-3][1]["internal"] is True
        assert stream[-2][1]["status"] == "error"
        assert broken.get("/api/health").status_code == 200

        assert broken.post(f"/api/sessions/{sid}/ask", json={"question": " "}).status_code == 422
        assert broken.post(f"/api/sessions/{sid}/ask", json={"question": "x" * 1001}).status_code == 422
        assert broken.post(f"/api/sessions/{sid}/ask", json={"question": "q", "model_id": "missing"}).status_code == 400
        unavailable = broken.post(
            f"/api/sessions/{sid}/ask", json={"question": "q", "model_id": "unavailable"}
        )
        assert unavailable.status_code == 409
        assert broken.post("/api/sessions/missing/ask", json={"question": "q"}).status_code == 404
        assert broken.get("/api/sessions/missing/results").status_code == 404
        assert broken.get(f"/api/sessions/{sid}/results/missing").status_code == 404
