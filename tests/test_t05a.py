from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_olist_build import build_tiny_database

from viqa.bench.__main__ import main as bench_main
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import ColumnInfo, ForeignKey, SchemaContext, SQLCandidate, TableInfo
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")


def test_schema_prompt_appends_ordered_conventions_and_preserves_empty_snapshot():
    baseline = SchemaContext(
        tables=[
            TableInfo(
                name="sales",
                row_count=2,
                primary_key=["id"],
                description_vi="Giao dịch",
                columns=[
                    ColumnInfo(name="id", dtype="INTEGER", description_vi="Mã"),
                    ColumnInfo(name="amount", dtype="DOUBLE", samples=[10.5]),
                ],
            )
        ],
        foreign_keys=[ForeignKey(table="sales", column="id", ref_table="dimension", ref_column="id")],
    )
    expected_baseline = (
        "Bảng sales (2 dòng), khóa chính: id — Giao dịch\n"
        "  - id INTEGER: Mã\n"
        "  - amount DOUBLE | ví dụ: 10.5\n"
        "Khóa ngoại:\n"
        "  - sales.id -> dimension.id"
    )
    assert baseline.to_prompt() == expected_baseline

    with_conventions = baseline.model_copy(update={"conventions": ["Dùng giá chưa thuế.", "Loại giao dịch nháp."]})
    assert with_conventions.to_prompt() == (
        expected_baseline
        + "\nQuy ước nghiệp vụ (bắt buộc, trừ khi câu hỏi nói rõ khác):\n"
        "  1. Dùng giá chưa thuế.\n"
        "  2. Loại giao dịch nháp."
    )


def test_catalog_copies_conventions_in_order_and_defaults_to_empty(retail_db):
    configured = Catalog(retail_db, manifest={"conventions_vi": ["Quy ước A", "Quy ước B"]})
    without_key = Catalog(retail_db, manifest={})
    try:
        assert configured.schema_context().conventions == ["Quy ước A", "Quy ước B"]
        assert without_key.schema_context().conventions == []
    finally:
        configured.close()
        without_key.close()


@pytest.mark.parametrize("enabled", [True, False])
def test_pipeline_applies_convention_switch_to_generation_and_repair(retail_db, enabled):
    convention = "Chỉ tính các bản ghi đã hoàn tất."
    catalog = Catalog(retail_db, manifest={"conventions_vi": [convention]})
    settings = Settings(max_repairs=1, row_limit=100, query_timeout_s=5, planner=False)
    if not enabled:
        settings = Settings(max_repairs=1, row_limit=100, query_timeout_s=5, prompt_conventions=False, planner=False)
    llm = FakeLLM(
        [
            SQLCandidate(sql="SELECT missing FROM products"),
            SQLCandidate(sql="SELECT COUNT(*) AS n FROM products"),
        ]
    )
    try:
        answer = Pipeline(catalog, llm, settings).run("Có bao nhiêu sản phẩm?")
    finally:
        catalog.close()

    assert answer.error is None
    assert len(llm.calls) == 2
    generation_prompt = llm.calls[0][0]["content"]
    repair_prompt = llm.calls[1][0]["content"]
    assert (convention in generation_prompt) is enabled
    assert (convention in repair_prompt) is enabled


def test_settings_parse_prompt_conventions_and_reject_other_values(monkeypatch):
    monkeypatch.setenv("VIQA_PROMPT_CONVENTIONS", "0")
    assert Settings().prompt_conventions is False
    monkeypatch.setenv("VIQA_PROMPT_CONVENTIONS", "1")
    assert Settings().prompt_conventions is True
    monkeypatch.setenv("VIQA_PROMPT_CONVENTIONS", "abc")
    with pytest.raises(ValueError, match="VIQA_PROMPT_CONVENTIONS"):
        Settings()


def test_litellm_rate_limit_uses_fake_clock_and_is_shared_between_clients(monkeypatch):
    import viqa.llm as llm_module

    monkeypatch.setattr(llm_module, "_last_call_started", None)
    clock = [0.0]
    sleeps: list[float] = []

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock[0] += seconds

    def response(**_kwargs):
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"sql":"SELECT 1"}'))],
            usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
        )

    monkeypatch.setattr(llm_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(llm_module.time, "sleep", fake_sleep)
    monkeypatch.setattr("litellm.completion", response)

    first = llm_module.LiteLLMClient(Settings(llm_min_interval_s=4), max_attempts=1)
    second = llm_module.LiteLLMClient(Settings(llm_min_interval_s=4), max_attempts=1)
    first.complete([], SQLCandidate)
    second.complete([], SQLCandidate)
    second.complete([], SQLCandidate)
    assert sleeps == [4.0, 4.0]

    sleeps.clear()
    llm_module.LiteLLMClient(Settings(llm_min_interval_s=0), max_attempts=1).complete([], SQLCandidate)
    assert sleeps == []


def test_cli_ablation_and_rate_options_are_written_to_meta(tmp_path):
    root = Path(__file__).parents[1]
    database = build_tiny_database(tmp_path)
    cases = tmp_path / "cases.yaml"
    cases.write_text(
        """version: 1
cases:
  - id: cli01
    question: Có bao nhiêu đơn hàng?
    group: single_table
    split: dev
    gold_sql: SELECT COUNT(*) AS n FROM orders
""",
        encoding="utf-8",
    )
    out_root = tmp_path / "runs"
    result = bench_main(
        [
            "run",
            "--llm",
            "oracle",
            "--prompt-conventions",
            "off",
            "--min-interval",
            "4",
            "--retry-wait",
            "7",
            "--db",
            str(database),
            "--manifest",
            str(root / "bench" / "retail" / "manifest.yaml"),
            "--cases",
            str(cases),
            "--out-root",
            str(out_root),
            "--run-id",
            "t05a-cli",
        ]
    )

    assert result == 0
    meta = json.loads((out_root / "t05a-cli" / "meta.json").read_text(encoding="utf-8"))
    assert meta["prompt_conventions"] is False
    assert meta["llm_min_interval_s"] == 4.0
    assert meta["retry_wait_s"] == 7.0
