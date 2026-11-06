import argparse
import json

from viqa.bench.__main__ import _build_meta, main
from viqa.bench.linking import extract_schema_refs, schema_link_error
from viqa.config import Settings
from viqa.contracts import Usage
from viqa.llm import LLMError
from viqa.pipeline import Pipeline


def test_cli_blocks_test_split_without_allow_test(capsys):
    assert main(["run", "--split", "test"]) == 1
    assert "Tập test chỉ dùng khi báo cáo" in capsys.readouterr().err


def test_pipeline_accumulates_usage_from_llm_error(catalog):
    class Broken:
        def complete(self, messages, schema):
            raise LLMError("bad", usage=Usage(calls=1, input_tokens=10))

    answer = Pipeline(catalog, Broken()).run("q")
    assert answer.usage.calls == 1 and answer.usage.input_tokens == 10


def test_extract_schema_refs_handles_cte_alias_output_alias_star_and_parse_error():
    sql = "WITH recent AS (SELECT oi.price FROM order_items oi) SELECT price AS total FROM recent ORDER BY total"
    assert extract_schema_refs(sql) == ({"order_items"}, {"price"})
    assert extract_schema_refs("SELECT COUNT(*) FROM orders") == ({"orders"}, set())
    assert extract_schema_refs("SELECT FROM") is None


def test_schema_link_error_contract():
    gold = "SELECT p.product_id FROM products p JOIN aisles a ON TRUE"
    assert schema_link_error(gold, "SELECT p.product_id, p.product_name FROM products p JOIN aisles a ON TRUE") is False
    assert schema_link_error(gold, "SELECT product_id FROM products") is True
    assert (
        schema_link_error("SELECT product_id FROM products", "SELECT product_id FROM products JOIN aisles ON TRUE")
        is True
    )
    assert schema_link_error("SELECT product_id, product_name FROM products", "SELECT product_id FROM products") is True
    assert schema_link_error(gold, None) is True
    assert schema_link_error(None, None) is None


def test_schema_link_error_includes_all_using_columns():
    gold = "SELECT COUNT(*) FROM left_table l JOIN right_table r ON l.a = r.a AND l.b = r.b"
    pred = "SELECT COUNT(*) FROM left_table JOIN right_table USING (a, b)"
    assert extract_schema_refs(pred) == ({"left_table", "right_table"}, {"a", "b"})
    assert schema_link_error(gold, pred) is False


def test_extract_schema_refs_normalizes_uppercase_using_column():
    refs = extract_schema_refs("SELECT COUNT(*) FROM orders JOIN order_items USING (Order_ID)")
    assert refs is not None
    assert "order_id" in refs[1]


def test_diff_missing_run_directory_returns_exit_two(capsys, tmp_path):
    missing = tmp_path / "missing"
    existing = tmp_path / "existing"
    existing.mkdir()
    (existing / "cases.jsonl").write_text("", encoding="utf-8")

    assert main(["diff", str(missing), str(existing)]) == 2
    assert f"Lỗi: không tìm thấy {missing}" in capsys.readouterr().err

    missing_cases = tmp_path / "missing_cases"
    missing_cases.mkdir()
    assert main(["diff", str(existing), str(missing_cases)]) == 2
    assert f"Lỗi: không tìm thấy {missing_cases / 'cases.jsonl'}" in capsys.readouterr().err


def test_build_meta_sanitizes_api_base_and_never_contains_key(monkeypatch, tmp_path):
    cases = tmp_path / "cases.yaml"
    database = tmp_path / "db.bin"
    manifest = tmp_path / "manifest.yaml"
    for path in (cases, database, manifest):
        path.write_text("x", encoding="utf-8")
    args = argparse.Namespace(
        llm="oracle", cases=str(cases), db=str(database), manifest=str(manifest), split="dev", retry_wait=20.0
    )
    settings = Settings(
        api_base="https://u:p@host:8000/v1?x=1",
        api_key_env="MISTRAL_API_KEY",
        json_mode="prompt",
    )
    monkeypatch.setenv("MISTRAL_API_KEY", "sk-test-SECRET")
    meta = _build_meta(args, settings, [], "test")
    serialized = json.dumps(meta)
    assert meta["api_base"] == "https://host:8000"
    assert meta["json_mode"] == "prompt"
    assert meta["prompt_conventions"] is True
    assert meta["llm_min_interval_s"] == 0.0
    assert meta["retry_wait_s"] == 20.0
    assert meta["settings"]["api_base"] == "https://host:8000"
    assert "u:p" not in serialized and "/v1" not in serialized
    assert "sk-test-SECRET" not in serialized
