"""T23b: exemplar bank (question → SQL → insight on Online Retail II) retrieved as few-shot examples."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_t26d import FakeEmbedder
from viqa.config import Settings
from viqa.contracts import InsightOutput, SQLCandidate
from viqa.knowledge import BUILTIN_DIR, KnowledgeStore
from viqa.knowledge.exemplars import ExemplarBank, insight_examples, sql_examples
from viqa.knowledge.model import KnowledgeError
from viqa.knowledge.vectors import VectorStore
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.safety import check_read_only

TABLES = {"invoices", "invoice_lines", "products"}
RANKING_SQL = ("SELECT p.product_name, COUNT(*) AS so_lan FROM order_products op "
               "JOIN products p ON p.product_id = op.product_id GROUP BY 1 ORDER BY 2 DESC")
SQL_MARK = "Ví dụ trên một bộ dữ liệu khác"
INSIGHT_MARK = "Nhận xét mẫu trên một bộ dữ liệu khác"


@pytest.fixture(scope="module")
def bank() -> ExemplarBank:
    return ExemplarBank()


def test_bank_has_45_unique_read_only_exemplars_on_the_three_tables(bank: ExemplarBank) -> None:
    assert len(bank.items) == 45
    assert len({ex.id for ex in bank.items}) == 45
    for ex in bank.items:
        assert ex.id.startswith("online_retail_ii/") and ex.question and ex.insight and ex.patterns
        assert check_read_only(ex.sql, TABLES).ok, ex.id


def test_bank_file_states_source_and_license(tmp_path: Path) -> None:
    for missing in ("license", "source"):
        text = "dataset: x\nschema: t(a)\nlicense: CC BY 4.0\nsource: https://example.org\nexemplars: []\n"
        lines = [line for line in text.splitlines() if not line.startswith(missing)]
        (tmp_path / "x.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
        with pytest.raises(KnowledgeError, match="license"):
            ExemplarBank(tmp_path)
    (tmp_path / "x.yaml").write_text("dataset: x\nschema: t(a)\nexemplars: []\n", encoding="utf-8")
    with pytest.raises(KnowledgeError, match="license"):
        ExemplarBank(tmp_path)
    (tmp_path / "x.yaml").write_text(
        "dataset: x\nschema: t(a)\nlicense: CC BY 4.0\nsource: https://example.org\n"
        "exemplars:\n- {id: a, question: q, sql: SELECT 1}\n", encoding="utf-8")
    with pytest.raises(KnowledgeError, match="insight"):
        ExemplarBank(tmp_path)


@pytest.mark.parametrize(("question", "expected"), [
    ("Tỷ lệ đơn bị hủy theo từng tỉnh", "online_retail_ii/e10"),
    ("Doanh thu quý 2 năm 2018", "online_retail_ii/e18"),
    ("Bao nhiêu phần trăm khách hàng mua từ hai lần trở lên?", "online_retail_ii/e19"),
])
def test_bm25_search_finds_the_matching_pattern(bank: ExemplarBank, question: str, expected: str) -> None:
    assert expected in [ex.id for ex in bank.search(question, k=3)]


def test_search_respects_k_and_ignores_empty_questions(bank: ExemplarBank) -> None:
    assert len(bank.search("doanh thu theo tháng", k=2)) == 2
    assert bank.search("doanh thu", k=0) == [] and bank.search("   ", k=3) == []
    assert bank.search("zzzz qqqq", k=3) == []


def test_vector_search_and_shared_store_keep_each_others_rows(tmp_path: Path) -> None:
    store = KnowledgeStore(BUILTIN_DIR, tmp_path / "custom")
    vectors = VectorStore(tmp_path / "v.duckdb", FakeEmbedder())
    store.attach_vectors(vectors, "hybrid", 0.0)
    assert store.exemplars.attach_vectors(vectors) == 45
    store.create("rieng", "gio_vang", {"title": "Giờ vàng", "tier": "domain", "tags": [], "body": "20h–22h."})
    tiers = dict(vectors._con.execute("SELECT tier, count(*) FROM vectors GROUP BY 1").fetchall())
    assert tiers["exemplar"] == 45 and tiers["domain"] == len(store.items(tier="domain"))
    assert store.exemplars.attach_vectors(vectors) == 0  # unchanged questions are not embedded again
    assert len(store.exemplars.search("Tỷ lệ đơn bị hủy theo quốc gia", k=3)) == 3


def test_prompt_blocks_are_empty_without_examples(bank: ExemplarBank) -> None:
    assert sql_examples([]) == "" and insight_examples([]) == ""
    block = sql_examples(bank.items[:3])
    assert block.count("Lược đồ của bộ dữ liệu ví dụ:") == 1 and block.count("SQL:") == 3
    assert "không dùng bảng, cột hay giá trị" in block
    notes = insight_examples(bank.items[:3])
    assert notes.count("Nhận xét:") == 2 and "không lấy con số" in notes


def _run(settings: Settings, catalog, store):  # type: ignore[no-untyped-def]
    insight = InsightOutput(insight="Banana dẫn đầu với 3 lần.", next_questions=[])
    llm = FakeLLM([SQLCandidate(sql=RANKING_SQL), insight])
    answer = Pipeline(catalog, llm, settings, store).run("Sản phẩm được đặt nhiều nhất")
    return answer, llm


def test_pipeline_sends_examples_only_when_switched_on(catalog, tmp_path: Path) -> None:
    store = KnowledgeStore(BUILTIN_DIR, tmp_path / "custom")
    on, llm = _run(Settings(planner=False, insight=True, exemplars=True), catalog, store)
    assert len(on.exemplar_ids) == 3
    assert SQL_MARK in llm.calls[0][0]["content"] and INSIGHT_MARK in llm.calls[-1][0]["content"]
    off, llm = _run(Settings(planner=False, insight=True, exemplars=False), catalog, store)
    assert off.exemplar_ids == []
    assert SQL_MARK not in llm.calls[0][0]["content"] and INSIGHT_MARK not in llm.calls[-1][0]["content"]
    no_knowledge, llm = _run(Settings(planner=False, insight=True, exemplars=True, knowledge=False), catalog, store)
    assert no_knowledge.exemplar_ids == [] and SQL_MARK not in llm.calls[0][0]["content"]


def test_sql_prompt_without_examples_is_unchanged() -> None:
    from viqa import prompts
    text = prompts.render("sql", schema="S", examples="")
    assert "Lược đồ dữ liệu:\nS\n\nQuy tắc:" in text


def test_settings_default_exemplars_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VIQA_EXEMPLARS", raising=False)
    assert Settings().exemplars is False and Settings().exemplars_k == 3
    monkeypatch.setenv("VIQA_EXEMPLARS", "1")
    monkeypatch.setenv("VIQA_EXEMPLARS_K", "2")
    assert Settings().exemplars is True and Settings().exemplars_k == 2
