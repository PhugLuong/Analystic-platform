from __future__ import annotations

import json

import yaml
from fastapi.testclient import TestClient

from viqa.api.app import _is_ordered, create_app
from viqa.api.devfake import ScriptedLLM
from viqa.api.models import ModelRegistry
from viqa.config import Settings
from viqa.contracts import ColumnRef, FollowUp, PlannerOutput, SQLCandidate
from viqa.followup import prepend_follow_up
from viqa.llm import LLMError
from viqa.pipeline import Pipeline
from viqa.workspaces import ImportLimits, SourceFile, WorkspaceRegistry, import_workspace


def _registry(tmp_path) -> ModelRegistry:
    path = tmp_path / "models.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "default": "fake",
                "models": [
                    {
                        "id": "fake",
                        "label": "Fake",
                        "model": "provider/fake",
                        "json_mode": "json_schema",
                        "requires_env": ["NEVER_CONFIGURED"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return ModelRegistry.load(path)


def _events(response) -> list[tuple[str, dict[str, object]]]:
    parsed = []
    for block in response.text.strip().split("\n\n"):
        lines = block.splitlines()
        parsed.append((lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))))
    return parsed


def test_scripted_llm_normalizes_question_and_advances_script() -> None:
    broken = "SELECT order_state, COUNT(*) AS so_don FROM orders GROUP BY 1"
    fixed = "SELECT order_number, COUNT(*) AS so_don FROM orders GROUP BY 1 ORDER BY 2 DESC"
    llm = ScriptedLLM({"Số đơn theo trạng thái": [broken, fixed]})

    first, _ = llm.complete([{"role": "user", "content": "  SỐ ĐƠN THEO TRẠNG THÁI?  "}], SQLCandidate)
    second, _ = llm.complete(
        [{"role": "user", "content": "Câu hỏi: Số đơn theo trạng thái\nSQL lỗi: ..."}], SQLCandidate
    )

    assert first.sql == broken
    assert second.sql == fixed
    try:
        llm.complete([{"role": "user", "content": "Câu hỏi lạ"}], SQLCandidate)
    except LLMError as error:
        assert "chỉ trả lời các câu mẫu" in str(error)
    else:
        raise AssertionError("Câu hỏi ngoài kịch bản phải gây LLMError")


def test_scripted_llm_returns_plans_and_marks_policy_question_out_of_scope() -> None:
    llm = ScriptedLLM()
    inside, _ = llm.complete([{"role": "user", "content": "Số đơn theo trạng thái"}], PlannerOutput)
    outside, _ = llm.complete(
        [{"role": "user", "content": "Chính sách đổi trả của Olist thế nào"}], PlannerOutput
    )
    assert inside.question_type == "analyze" and inside.answer_shape == "other"
    assert outside.question_type == "out_of_scope" and outside.scope_reason and outside.suggestions


def test_scripted_llm_uses_current_follow_up_question_and_substitutes_parent() -> None:
    llm = ScriptedLLM()
    follow_up = FollowUp(
        result_id="kq_7",
        question="Tổng doanh thu theo cửa hàng",
        sql="SELECT ten_cua_hang, tong_doanh_thu FROM sales",
        columns=[
            ColumnRef(name="ten_cua_hang", dtype="VARCHAR"),
            ColumnRef(name="tong_doanh_thu", dtype="DOUBLE"),
        ],
    )
    user = prepend_follow_up("Chỉ lấy 3 dòng đầu", follow_up)

    plan, _ = llm.complete([{"role": "user", "content": user}], PlannerOutput)
    sql, _ = llm.complete([{"role": "user", "content": user}], SQLCandidate)

    assert plan.question_type == "analyze"
    assert sql.sql == "SELECT * FROM kq_7 LIMIT 3"


def test_fake_app_health_success_blocked_and_all_models_available(catalog, tmp_path) -> None:
    scripts = {
        "Đếm sản phẩm": ["SELECT COUNT(*) AS n FROM products ORDER BY 1"],
        "Xóa đơn": ["DELETE FROM orders"],
    }
    app = create_app(
        Settings(max_repairs=1),
        catalog=catalog,
        registry=_registry(tmp_path),
        fake_llm=True,
        fake_scripts=scripts,
    )

    with TestClient(app) as client:
        assert client.get("/api/health").json()["fake_llm"] is True
        assert client.get("/api/models").json()[0]["available"] is True
        sid = client.post("/api/sessions").json()["session_id"]
        ok = _events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Đếm sản phẩm"}))
        blocked = _events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Xóa đơn"}))

    assert ok[-2][1]["status"] == "ok"
    assert ok[-2][1]["ordered"] is True
    assert blocked[-2][1]["status"] == "blocked"


def test_fake_app_rejects_unknown_model_id(catalog, tmp_path) -> None:
    app = create_app(catalog=catalog, registry=_registry(tmp_path), fake_llm=True)

    with TestClient(app) as client:
        sid = client.post("/api/sessions").json()["session_id"]
        response = client.post(
            f"/api/sessions/{sid}/ask",
            json={"question": "Đếm sản phẩm", "model_id": "khong-co"},
        )

    assert response.status_code == 400
    assert response.json() == {"detail": "Mô hình không hợp lệ"}


def test_repair_event_includes_previous_error_and_pipeline_sequence_is_unchanged(catalog) -> None:
    scripts = {
        "Số đơn theo trạng thái": [
            "SELECT order_state, COUNT(*) AS so_don FROM orders GROUP BY 1",
            "SELECT order_number, COUNT(*) AS so_don FROM orders GROUP BY 1 ORDER BY 2 DESC",
        ]
    }
    events = list(
        Pipeline(catalog, ScriptedLLM(scripts), Settings(max_repairs=1)).stream("Số đơn theo trạng thái")
    )

    assert [event.type for event in events] == ["schema", "plan", "sql", "repair", "result", "done"]
    repair = events[3]
    assert repair.payload["error"]
    assert "order_state" in str(repair.payload["error"])


def test_ordered_only_uses_outer_select() -> None:
    assert _is_ordered("SELECT n FROM items ORDER BY n DESC") is True
    assert _is_ordered("SELECT n FROM items") is False
    assert _is_ordered("WITH ranked AS (SELECT n FROM items ORDER BY n) SELECT n FROM ranked") is False
    assert _is_ordered("SELECT n FROM items UNION ALL SELECT n FROM items ORDER BY 1") is True
    assert _is_ordered("broken sql ???") is False


def test_fake_app_answers_uploaded_store_revenue_question(catalog, tmp_path) -> None:
    stores = tmp_path / "cua_hang.csv"
    stores.write_text("cua_hang_id,ten_cua_hang,thanh_pho\n1,Quận 1,HCM\n2,Hoàn Kiếm,Hà Nội\n", encoding="utf-8")
    sales = tmp_path / "ban_hang.csv"
    sales.write_text(
        "ban_hang_id,cua_hang_id,ngay,doanh_thu\n"
        "1,1,2026-01-01,100\n2,1,2026-01-02,50\n3,2,2026-01-01,80\n",
        encoding="utf-8",
    )
    root = tmp_path / "workspaces"
    workspace = import_workspace([SourceFile(stores, stores.name), SourceFile(sales, sales.name)], root, "Cửa hàng")
    workspaces = WorkspaceRegistry(root, catalog, limits=ImportLimits())
    app = create_app(
        Settings(planner=False, workspace_root=str(root)), catalog=catalog, registry=_registry(tmp_path),
        workspaces=workspaces, fake_llm=True, sessions_db=tmp_path / "sessions.sqlite",
    )
    try:
        with TestClient(app) as client:
            sid = client.post("/api/sessions", json={"workspace_id": workspace["id"]}).json()["session_id"]
            root_events = _events(client.post(
                f"/api/sessions/{sid}/ask", json={"question": "Tổng doanh thu theo cửa hàng"}
            ))
            child_events = _events(client.post(
                f"/api/sessions/{sid}/ask",
                json={"question": "Chỉ lấy 3 dòng đầu", "parent_id": "kq_1"},
            ))
            grandchild_events = _events(client.post(
                f"/api/sessions/{sid}/ask",
                json={"question": "Sắp xếp tăng dần theo cột số", "parent_id": "kq_2"},
            ))
        assert root_events[-2][1]["status"] == "ok" and root_events[-2][1]["row_count"] == 2
        assert child_events[-2][1]["parent_id"] == "kq_1"
        assert grandchild_events[-2][1]["parent_id"] == "kq_2"
        assert [row[1] for row in grandchild_events[-2][1]["rows"]] == [80, 150]

        restarted = create_app(
            Settings(planner=False, workspace_root=str(root)), catalog=catalog, registry=_registry(tmp_path),
            workspaces=workspaces, fake_llm=True, sessions_db=tmp_path / "sessions.sqlite",
        )
        with TestClient(restarted) as client:
            summaries = client.get("/api/sessions", params={"workspace_id": workspace["id"]}).json()
            restored = client.get(f"/api/sessions/{sid}/results").json()
        assert summaries[0]["id"] == sid and summaries[0]["result_count"] == 3
        assert [record["parent_id"] for record in restored] == [None, "kq_1", "kq_2"]
    finally:
        workspaces.close()
