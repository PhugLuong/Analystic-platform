"""T26f: `auto` retrieval (every item while the store fits a character budget, else ranked) and the
cross-cutting SQL rules applied to every question. No real embedding model is loaded."""
from __future__ import annotations

from pathlib import Path

import pytest

from viqa.config import Settings
from viqa.knowledge import BUILTIN_DIR, KnowledgeStore, domain_context, method_context
from viqa.knowledge.eval_retrieval import evaluate
from viqa.knowledge.vectors import connect_vectors

RULES = ["kinh_doanh_chung/khoang_thoi_gian", "kinh_doanh_chung/dem_khong_trung"]


@pytest.fixture
def store(tmp_path: Path) -> KnowledgeStore:
    return KnowledgeStore(BUILTIN_DIR, tmp_path / "custom")


def _ids(items) -> list[str]:  # type: ignore[no-untyped-def]
    return [item.id for item in items]


def test_auto_sends_every_domain_item_while_the_store_fits_the_budget(store: KnowledgeStore) -> None:
    store.mode = "auto"
    assert store.prompt_chars() <= store.budget  # the built-in store fits the default budget
    items = domain_context(store, "Doanh thu theo tháng", k=4)
    assert sorted(_ids(items)) == sorted(_ids(store.items(tier="domain")))


def test_auto_ranks_once_the_store_outgrows_the_budget(store: KnowledgeStore) -> None:
    store.mode = "auto"
    store.budget = store.prompt_chars()
    assert len(domain_context(store, "tồn kho")) == len(store.items(tier="domain"))
    body = "Khung giờ khuyến mãi 20h–22h mỗi tối thứ sáu, áp dụng cho mọi ngành hàng."
    store.create("rieng", "gio_vang", {"title": "Giờ vàng", "tier": "domain", "tags": [], "body": body})
    ranked = [item.id for item, _ in store.search("tồn kho", k=4)]
    bm25 = [item.id for item, _ in store.search("tồn kho", k=4, mode="bm25")]
    assert ranked == bm25  # no vector store: hybrid falls back to bm25
    assert 0 < len(ranked) <= 4


def test_method_skills_are_ranked_even_when_domain_items_are_all_sent(store: KnowledgeStore) -> None:
    # T26c chose the first two method skills alphabetically under `all`; they must fit the question.
    for mode in ("all", "auto"):
        store.mode = mode  # type: ignore[assignment]
        share = _ids(method_context(store, "analyze", "Tỷ trọng doanh thu của từng danh mục"))
        assert share[0] == "phuong_phap/viet_nhan_xet" and "phuong_phap/pareto" in share
        assert len(share) <= 3


def test_ranked_mode_keeps_explicit_rankings_and_maps_all_and_auto_to_hybrid(store: KnowledgeStore) -> None:
    for mode, expected in [("bm25", "bm25"), ("vector", "vector"), ("hybrid", "hybrid"), ("all", "hybrid"),
                           ("auto", "hybrid")]:
        store.mode = mode  # type: ignore[assignment]
        assert store.ranked_mode() == expected


def test_sql_rules_reach_every_question_even_when_ranking(store: KnowledgeStore) -> None:
    store.mode = "bm25"
    for question in ["Ngày Black Friday 24/11/2017 có bao nhiêu đơn được đặt?", "5 người bán có nhiều đơn nhất"]:
        found = _ids(domain_context(store, question))
        assert all(rule in found for rule in RULES)
        assert len(found) == len(set(found))


def test_settings_default_to_auto_with_a_character_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VIQA_RETRIEVAL", raising=False)
    monkeypatch.setenv("VIQA_KNOWLEDGE_BUDGET", "5000")
    settings = Settings()
    assert settings.retrieval == "auto" and settings.knowledge_budget == 5000


def test_auto_without_an_embedding_model_still_sends_everything(tmp_path: Path, store: KnowledgeStore) -> None:
    settings = Settings(retrieval="auto", embed_model="e5-small", embed_dir=str(tmp_path / "none"),
                        vectors_path=str(tmp_path / "v.duckdb"), knowledge_budget=9_999_999)
    assert connect_vectors(store, settings) == "auto"
    assert store.mode == "auto" and store.budget == 9_999_999
    assert len(domain_context(store, "bất kỳ")) == len(store.items(tier="domain"))


def test_bm25_and_all_modes_also_take_the_budget(store: KnowledgeStore) -> None:
    assert connect_vectors(store, Settings(retrieval="bm25", knowledge_budget=123)) == "bm25"
    assert store.budget == 123


def test_evaluate_does_not_score_always_apply_items(store: KnowledgeStore) -> None:
    questions = [{"id": "a", "style": "name", "q": "doanh thu tu ngay 1 den ngay 15 thang 6",
                  "relevant": ["kinh_doanh_chung/khoang_thoi_gian", "ban_le/doanh_thu"]}]
    result = evaluate(store, questions, "bm25")
    assert result["recall@4"] == 1.0 and result["recall_by_style"] == {"name": 1.0}
