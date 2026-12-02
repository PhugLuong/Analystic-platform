"""T70: a catalog description used as a display name is cut to its short name; numbers in names pass the check."""
from __future__ import annotations

from pathlib import Path

import pytest

from viqa.contracts import AnalysisPlan, ColumnInfo, ExecutionResult, InsightOutputV2, SchemaContext, TableInfo
from viqa.insight import (
    Facts,
    column_meanings,
    compute_facts,
    numbers_supported,
    resolve_names,
    with_name_numbers,
    write_insight_v2,
)
from viqa.insight_fallback import metric_words
from viqa.insight_v3 import write_insight_v3
from viqa.llm import FakeLLM
from viqa.manifest import load_manifest
from viqa.metricname import alias_words, display_name

MANIFEST = Path(__file__).parents[1] / "bench" / "retail" / "manifest.yaml"
STATE = "Mã bang Brazil gồm 2 chữ cái, ví dụ SP = São Paulo, RJ = Rio de Janeiro, MG = Minas Gerais."


@pytest.mark.parametrize("description, expected", [
    ("Mã bang Brazil gồm 2 chữ cái, ví dụ SP = São Paulo", "Mã bang Brazil"),
    ("Điểm đánh giá từ 1 đến 5", "Điểm đánh giá"),
    ("Giá một đơn vị sản phẩm, đơn vị real Brazil (BRL)", "Giá một đơn vị sản phẩm"),
    ("Ngày đặt hàng", "Ngày đặt hàng"),
    ("Tên thành phố của khách hàng.", "Tên thành phố của khách hàng"),
    ("Số ca nhiễm (tri thức chung)", "Số ca nhiễm"),
    ("Điểm theo thang 10", "Điểm theo thang"),
    ("Doanh thu - tính theo ngày", "Doanh thu"),
    ("Tỷ lệ 1,5 % khách", "Tỷ lệ"),
    ("", ""),
    ("   ", ""),
    ("12345", ""),
    ("5 sao", ""),
    ("Số lượng khoảng 3 đến 5", "Số lượng"),
])
def test_display_name_examples(description: str, expected: str) -> None:
    assert display_name(description) == expected


def test_a_long_name_is_cut_at_a_word_without_dots() -> None:
    name = display_name("Tên rất dài của một cột trong danh mục sản phẩm của cửa hàng bán lẻ trực tuyến")
    assert len(name) <= 50 and "…" not in name
    assert "Tên rất dài của một cột trong danh mục sản phẩm của cửa hàng bán lẻ trực tuyến".startswith(name)
    assert not name.endswith(" ")


def test_a_cut_description_from_the_catalog_loses_its_ellipsis() -> None:
    assert display_name("Mã bang Brazil gồm 2 chữ cái, ví dụ SP = São Paul…") == "Mã bang Brazil"


def test_alias_words_uses_the_short_name() -> None:
    meanings = {"customer_state": "Mã bang Brazil gồm 2 chữ cái, ví dụ SP = São Paul…", "price": "Giá, đơn vị BRL"}
    assert alias_words("SELECT customer_state FROM c", "customer_state", meanings) == "Mã bang Brazil"
    assert alias_words("SELECT SUM(price) AS doanh_thu FROM c", "doanh_thu", meanings) == "tổng giá"


def _olist_schema() -> SchemaContext:
    manifest = load_manifest(MANIFEST)
    tables = [TableInfo(name=name, description_vi=table.get("description_vi", ""),
                        columns=[ColumnInfo(name=column, dtype="VARCHAR", description_vi=text)
                                 for column, text in (table.get("columns") or {}).items()])
              for name, table in manifest["tables"].items()]
    return SchemaContext(tables=tables)


SQL = ("SELECT t1.customer_state, SUM(t2.price) AS doanh_thu FROM customers t1 JOIN orders t3 "
       "ON t1.customer_id = t3.customer_id JOIN order_items t2 ON t3.order_id = t2.order_id "
       "GROUP BY 1 ORDER BY 2 DESC LIMIT 5")
ROWS = [["SP", 2919328.17], ["RJ", 1000000.5], ["MG", 900000.25], ["RS", 400000.0], ["PR", 300000.0]]


def _olist_facts(schema: SchemaContext) -> Facts:
    data = ExecutionResult(columns=["customer_state", "doanh_thu"], column_types=["VARCHAR", "DOUBLE"],
                           rows=ROWS, row_count=5)
    plan = AnalysisPlan(answer_shape="ranking", metrics=["doanh_thu"])
    return compute_facts(data, plan, "5 bang có doanh thu cao nhất năm 2018?", SQL, column_meanings(schema))


def _reply(conclusion: str) -> InsightOutputV2:
    return InsightOutputV2(ket_luan=conclusion, phat_hien=[], luu_y="", gia_thuyet="", next_questions=["A", "B", "C"])


def test_the_olist_state_name_is_the_short_one() -> None:
    schema = _olist_schema()
    assert column_meanings(schema)["customer_state"].startswith("Mã bang Brazil gồm 2")  # context keeps the full text
    assert display_name(column_meanings(schema)["customer_state"]) == "Mã bang Brazil"
    facts = _olist_facts(schema)
    assert facts.metric == "doanh_thu"
    assert alias_words(SQL, "customer_state", column_meanings(schema)) == "Mã bang Brazil"


@pytest.mark.parametrize("version", ["v2", "v3"])
def test_the_olist_conclusion_with_the_state_name_stays_an_llm_insight(version: str) -> None:
    schema = _olist_schema()
    facts = _olist_facts(schema)
    reply = _reply("Mã bang Brazil SP dẫn đầu với 2.919.328,17.")
    write = write_insight_v2 if version == "v2" else write_insight_v3
    llm = FakeLLM([reply])
    insight = write(llm, "5 bang có doanh thu cao nhất năm 2018?", facts, schema, "customer_state, doanh_thu")
    prompt = llm.calls[0][0]["content"]
    if version == "v3":  # v3 turns an identifier into the words of its source column
        assert "metric_vi = Mã bang Brazil, " in prompt and "metric_vi = Mã bang Brazil gồm" not in prompt
    assert "gồm 2 chữ cái" in prompt  # the table block keeps the full description
    assert insight.source == "llm", insight.parts


def test_the_fallback_name_of_a_metric_is_short() -> None:
    schema = _olist_schema()
    facts = _olist_facts(schema)
    assert metric_words(Facts([], metric="customer_state"), column_meanings(schema)) == "Mã bang Brazil"
    assert metric_words(facts, column_meanings(schema)) != ""


def test_resolve_names_takes_the_short_meaning_of_the_metric() -> None:
    schema = SchemaContext(tables=[TableInfo(name="t", columns=[
        ColumnInfo(name="rating", dtype="DOUBLE", description_vi="Điểm đánh giá từ 1 đến 5")])])
    facts = Facts([], metric="rating")
    assert resolve_names(facts, schema, "") == "Điểm đánh giá"


def test_numbers_inside_display_names_pass_but_others_do_not() -> None:
    facts = Facts(["Danh mục A: 10."])
    assert not numbers_supported("Top 5 danh mục có 10.", facts, "q")
    allowed = with_name_numbers(facts, "Top 5 danh mục")
    assert numbers_supported("Top 5 danh mục có 10.", allowed, "q")
    assert not numbers_supported("Top 5 danh mục có 7.", allowed, "q")
    assert with_name_numbers(facts, "Doanh thu") is facts


def test_a_number_in_a_display_name_is_kept_by_the_writer() -> None:
    schema = _olist_schema()
    facts = _olist_facts(schema)
    reply = _reply("Top 5 danh mục: SP dẫn đầu với 2.919.328,17.")
    insight = write_insight_v2(FakeLLM([reply]), "q", facts, schema, "Top 5 danh mục")
    assert insight.source == "llm", insight.parts
    stray = _reply("Top 5 danh mục: SP dẫn đầu với 777.")
    insight = write_insight_v2(FakeLLM([stray, stray]), "q", facts, schema, "Top 5 danh mục")
    assert insight.source == "facts"
