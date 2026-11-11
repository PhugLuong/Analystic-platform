from __future__ import annotations

import argparse
import importlib
import json

import yaml

from viqa.bench.__main__ import _build_meta
from viqa.bench.cases import BenchCase
from viqa.bench.metrics import summarize
from viqa.bench.runner import OracleLLM
from viqa.config import Settings
from viqa.contracts import ColumnInfo, PlannerOutput, SchemaContext, SQLCandidate, TableInfo
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline


def planner_output(**updates):
    values = {
        "question_type": "analyze",
        "scope_reason": "",
        "intent": "Đếm bản ghi",
        "tables": ["products"],
        "metrics": ["số sản phẩm"],
        "dimensions": [],
        "filters": [],
        "answer_shape": "single_value",
        "suggestions": [],
    }
    values.update(updates)
    return PlannerOutput(**values)


def test_planner_output_schema_requires_all_nine_fields():
    schema = planner_output().model_json_schema()
    assert set(schema["required"]) == {
        "question_type", "scope_reason", "intent", "tables", "metrics", "dimensions", "filters", "answer_shape",
        "suggestions",
    }


def test_plan_question_uses_schema_conventions_and_drops_unknown_tables():
    planner = importlib.import_module("viqa.planner")
    schemas = [
        SchemaContext(
            tables=[TableInfo(name="products", columns=[ColumnInfo(name="created_at", dtype="DATE")])],
            conventions=["Quy ước thử nghiệm"],
        ),
        SchemaContext(
            tables=[TableInfo(name="Sản Phẩm", columns=[ColumnInfo(name="Năm bán", dtype="VARCHAR")])],
        ),
    ]
    for schema in schemas:
        table = schema.tables[0].name
        llm = FakeLLM([planner_output(tables=[table, "khong_ton_tai"])])
        plan, usage = planner.plan_question(llm, "Có bao nhiêu sản phẩm?", schema)
        system = llm.calls[0][0]["content"]
        assert plan.tables == [table] and usage.calls == 1
        assert f"Bảng {table}" in system
        assert ("Quy ước thử nghiệm" in system) is bool(schema.conventions)
        assert llm.calls[0][1] == {"role": "user", "content": "Có bao nhiêu sản phẩm?"}


def test_settings_parse_planner_and_shape_check_as_binary_switches(monkeypatch):
    monkeypatch.setenv("VIQA_PLANNER", "0")
    monkeypatch.setenv("VIQA_SHAPE_CHECK", "1")
    assert Settings().planner is False and Settings().shape_check is True
    monkeypatch.setenv("VIQA_SHAPE_CHECK", "yes")
    try:
        Settings()
    except ValueError as error:
        assert "VIQA_SHAPE_CHECK" in str(error)
    else:
        raise AssertionError("Công tắc khác 0/1 phải bị từ chối")


def test_pipeline_out_of_scope_only_calls_planner(catalog):
    llm = FakeLLM([planner_output(
        question_type="out_of_scope", scope_reason="Không có chính sách", intent="", tables=[], metrics=[],
        answer_shape="other",
    )])
    events = list(Pipeline(catalog, llm, Settings(planner=True)).stream("Chính sách đổi trả?"))
    answer = events[-1].payload["answer"]

    assert [event.type for event in events] == ["schema", "plan", "done"]
    assert len(llm.calls) == 1
    assert answer["result"] is None and answer["error"] is None


def test_pipeline_in_scope_sends_plan_to_sql_generator(catalog):
    plan = planner_output(answer_shape="other")
    llm = FakeLLM([plan, SQLCandidate(sql="SELECT COUNT(*) AS n FROM products")])
    events = list(Pipeline(catalog, llm, Settings(planner=True)).stream("Có bao nhiêu sản phẩm?"))

    assert [event.type for event in events] == ["schema", "plan", "sql", "result", "done"]
    sql_message = llm.calls[1][1]["content"]
    assert '"intent": "Đếm bản ghi"' in sql_message
    assert '"answer_shape": "other"' in sql_message


def test_planner_off_preserves_pre_t05b_messages_calls_and_events(catalog):
    llm = FakeLLM([SQLCandidate(sql="SELECT COUNT(*) AS n FROM products")])
    events = list(Pipeline(catalog, llm, Settings(planner=False, shape_check=False)).stream("Có bao nhiêu sản phẩm?"))

    assert [event.type for event in events] == ["schema", "sql", "result", "done"]
    assert len(llm.calls) == 1
    assert llm.calls[0][1] == {"role": "user", "content": "Có bao nhiêu sản phẩm?"}


def test_single_value_shape_rejection_repairs_and_uses_shared_budget(catalog):
    llm = FakeLLM([
        planner_output(),
        SQLCandidate(sql="SELECT product_id FROM products ORDER BY product_id"),
        SQLCandidate(sql="SELECT COUNT(*) AS n FROM products"),
    ])
    events = list(Pipeline(catalog, llm, Settings(planner=True, shape_check=True, max_repairs=1)).stream("Đếm"))
    answer = events[-1].payload["answer"]

    assert [event.type for event in events] == ["schema", "plan", "sql", "repair", "result", "done"]
    assert answer["attempts"][0]["shape_rejected"] is True
    assert "đúng một dòng" in events[3].payload["error"]
    assert answer["result"]["row_count"] == 1 and len(llm.calls) == 3


def test_single_value_empty_result_is_rejected_and_repaired(catalog):
    llm = FakeLLM([
        planner_output(),
        SQLCandidate(sql="SELECT product_id FROM products WHERE FALSE"),
        SQLCandidate(sql="SELECT COUNT(*) AS n FROM products"),
    ])
    events = list(Pipeline(catalog, llm, Settings(planner=True, shape_check=True, max_repairs=1)).stream("Đếm"))
    answer = events[-1].payload["answer"]

    assert [event.type for event in events] == ["schema", "plan", "sql", "repair", "result", "done"]
    assert answer["attempts"][0]["shape_rejected"] is True
    assert answer["result"]["row_count"] == 1


def test_shape_rejection_exhaustion_keeps_result_as_warning(catalog):
    multi = SQLCandidate(sql="SELECT product_id FROM products ORDER BY product_id")
    llm = FakeLLM([planner_output(), multi, multi])
    answer = Pipeline(catalog, llm, Settings(planner=True, shape_check=True, max_repairs=1)).run("Đếm")

    assert answer.result is not None and answer.result.row_count == 3
    assert answer.error is None and answer.warnings
    assert len(answer.attempts) == 2 and all(attempt.shape_rejected for attempt in answer.attempts)


def test_shape_repair_consumes_the_same_max_repairs_budget(catalog):
    llm = FakeLLM([
        planner_output(),
        SQLCandidate(sql="SELECT product_id FROM products ORDER BY product_id"),
        SQLCandidate(sql="SELECT missing_column FROM products"),
    ])
    answer = Pipeline(catalog, llm, Settings(planner=True, shape_check=True, max_repairs=1)).run("Đếm")
    assert answer.result is None and answer.error
    assert len(answer.attempts) == 2 and len(llm.calls) == 3


def test_shape_check_off_and_non_single_shapes_do_not_repair(catalog):
    multi = SQLCandidate(sql="SELECT product_id FROM products ORDER BY product_id")
    for plan, settings in [
        (planner_output(), Settings(planner=True, shape_check=False)),
        (planner_output(answer_shape="ranking"), Settings(planner=True, shape_check=True)),
    ]:
        llm = FakeLLM([plan, multi])
        answer = Pipeline(catalog, llm, settings).run("Liệt kê")
        assert answer.result is not None and answer.result.row_count == 3
        assert not answer.attempts[0].shape_rejected and len(llm.calls) == 2


def test_metrics_report_oos_false_oos_and_shape_rejections(tmp_path):
    path = tmp_path / "cases.jsonl"
    records = [
        {"id": "o1", "gold_sql": None, "in_scope_pred": False, "executed": False, "correct": True},
        {"id": "o2", "gold_sql": None, "in_scope_pred": True, "executed": True, "correct": False},
        {"id": "o3", "gold_sql": None, "in_scope_pred": False, "executed": True, "correct": False},
        {"id": "i1", "gold_sql": "SELECT 1", "in_scope_pred": False, "executed": False, "correct": False},
        {"id": "i2", "gold_sql": "SELECT 1", "in_scope_pred": True, "executed": True, "correct": True,
         "attempts": [{"shape_rejected": True}]},
    ]
    path.write_text("\n".join(json.dumps(record) for record in records), encoding="utf-8")

    overall = summarize(path)["overall"]
    assert overall["oos_recall"] == 1 / 3
    assert overall["false_oos_rate"] == 0.5
    assert overall["n_false_out_of_scope"] == 1
    assert overall["n_shape_rejected"] == 1


def test_oracle_supports_planner_and_uses_gold_scope():
    inside = OracleLLM(BenchCase(id="i", question="q", group="single_table", split="dev", gold_sql="SELECT 1"))
    outside = OracleLLM(BenchCase(id="o", question="q", group="out_of_scope", split="dev"))
    assert inside.complete([], type(planner_output()))[0].question_type == "analyze"
    assert outside.complete([], type(planner_output()))[0].question_type == "out_of_scope"


def test_meta_contains_planner_shape_and_schema_prompt_hash(catalog, tmp_path):
    cases = tmp_path / "cases.yaml"
    cases.write_text("cases", encoding="utf-8")
    database = tmp_path / "db.bin"
    database.write_bytes(b"db")
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text("manifest", encoding="utf-8")
    args = argparse.Namespace(
        llm="oracle", cases=str(cases), db=str(database), manifest=str(manifest), split="dev", retry_wait=0.0,
    )
    with_conventions = catalog.schema_context().model_copy(update={"conventions": ["Quy ước thử nghiệm"]})
    enabled = _build_meta(args, Settings(planner=True, shape_check=True), [], "a", with_conventions)
    no_conventions = catalog.schema_context().model_copy(update={"conventions": []})
    disabled = _build_meta(args, Settings(prompt_conventions=False), [], "b", no_conventions)
    assert enabled["planner"] is True and enabled["shape_check"] is True
    assert enabled["manifest_sha256"]
    assert enabled["schema_prompt_sha256"] != disabled["schema_prompt_sha256"]


def test_manifest_v2_keeps_sixteen_conventions():
    data = yaml.safe_load(open("bench/retail/manifest.yaml", encoding="utf-8"))
    conventions = data["conventions_vi"]
    assert len(conventions) == 16
    assert "giá bán trung bình mỗi món" in conventions[1]
    assert "chi tiêu của khách" in conventions[7]
