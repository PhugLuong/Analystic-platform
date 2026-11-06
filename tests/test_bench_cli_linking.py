from viqa.bench.__main__ import main
from viqa.bench.linking import extract_schema_refs, schema_link_error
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
