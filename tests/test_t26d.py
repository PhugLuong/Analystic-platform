"""T26d: vector store + embedding retrieval for general knowledge (D18). No real model is loaded."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

import pytest

from viqa.config import Settings
from viqa.knowledge import BUILTIN_DIR, KnowledgeStore, domain_context
from viqa.knowledge.embed import EmbedError, OnnxEmbedder
from viqa.knowledge.eval_retrieval import evaluate
from viqa.knowledge.search import tokenize
from viqa.knowledge.vectors import VectorStore, connect_vectors, item_text

DIM = 64


class FakeEmbedder:
    """Deterministic hashed bag of folded syllables; counts how many texts it embedded."""

    def __init__(self, name: str = "fake"):
        self.name, self.dim, self.embedded = name, DIM, 0

    def embed(self, texts: list[str], role: str) -> list[list[float]]:
        self.embedded += len(texts)
        vectors = []
        for text in texts:
            vector = [0.0] * DIM
            for token in tokenize(text):
                vector[int(hashlib.md5(token.encode()).hexdigest(), 16) % DIM] += 1.0
            norm = math.sqrt(sum(value * value for value in vector)) or 1.0
            vectors.append([value / norm for value in vector])
        return vectors


class StubVectors:
    """Vector side with fixed similarities, to test fusion and thresholds exactly."""

    def __init__(self, sims: dict[str, float]):
        self.sims = sims

    def sync(self, items, scope=None, text=None) -> int:  # type: ignore[no-untyped-def]
        return 0

    def search(self, query: str, tier: str, k: int) -> list[tuple[str, float]]:
        return sorted(self.sims.items(), key=lambda pair: -pair[1])[:k]


def _item(pack: str, slug: str, title: str, body: str) -> dict[str, object]:
    return {"title": title, "tier": "domain", "tags": [], "body": body}


@pytest.fixture
def store(tmp_path: Path) -> KnowledgeStore:
    return KnowledgeStore(BUILTIN_DIR, tmp_path / "custom")


def test_sync_embeds_only_new_or_changed_items(store: KnowledgeStore) -> None:
    embedder = FakeEmbedder()
    vectors = VectorStore(":memory:", embedder)
    first = vectors.sync(store.items())
    assert first == len(store.items()) == embedder.embedded
    assert vectors.sync(store.items()) == 0  # nothing changed
    store.attach_vectors(vectors, "vector", 0.0)
    store.create("rieng", "gio_vang", _item("rieng", "gio_vang", "Giờ vàng", "Khung giờ khuyến mãi 20h–22h."))
    assert embedder.embedded == first + 1  # only the new item
    store.update("rieng/gio_vang", {"body": "Khung giờ khuyến mãi 19h–21h."})
    assert embedder.embedded == first + 2


def test_deleting_an_item_removes_its_vector(store: KnowledgeStore) -> None:
    vectors = VectorStore(":memory:", FakeEmbedder())
    store.attach_vectors(vectors, "vector", 0.0)
    store.create("rieng", "gio_vang", _item("rieng", "gio_vang", "Giờ vàng", "Khung giờ khuyến mãi."))
    assert "rieng/gio_vang" in [item_id for item_id, _ in vectors.search("giờ vàng khuyến mãi", "domain", 50)]
    store.delete("rieng/gio_vang")
    assert "rieng/gio_vang" not in [item_id for item_id, _ in vectors.search("giờ vàng khuyến mãi", "domain", 50)]


def test_vectors_are_kept_per_model_and_search_reads_only_its_model(tmp_path: Path, store: KnowledgeStore) -> None:
    path = tmp_path / "vectors.duckdb"
    small = VectorStore(path, FakeEmbedder("small"))
    small.sync(store.items())
    small.close()
    other = FakeEmbedder("other")
    large = VectorStore(path, other)
    assert large.sync(store.items()) == len(store.items())  # a new model embeds everything again
    rows = large._con.execute("SELECT model, count(*) FROM vectors GROUP BY model ORDER BY model").fetchall()
    assert rows == [("other", len(store.items())), ("small", len(store.items()))]
    hits = large.search("doanh thu", "domain", 100)
    assert len(hits) == len(store.items(tier="domain"))  # not doubled by the other model's rows


def test_search_returns_cosine_similarity_best_first(store: KnowledgeStore) -> None:
    vectors = VectorStore(":memory:", FakeEmbedder())
    vectors.sync(store.items())
    target = store.get("ban_le/ton_kho")
    hits = vectors.search(item_text(target), "domain", 3)
    assert hits[0][0] == "ban_le/ton_kho" and hits[0][1] == pytest.approx(1.0, abs=1e-5)
    assert hits[0][1] >= hits[1][1] >= hits[2][1]


def test_hybrid_fuses_both_rankings_with_rrf(store: KnowledgeStore) -> None:
    question = "tồn kho cuối kỳ"
    lexical = [item.id for item, _ in store.search(question, k=20, min_score=0.0, mode="bm25")]
    assert lexical[0] == "ban_le/ton_kho"
    # The vector side ranks the BM25 runner-up first: RRF must put the two items close, both kept.
    runner_up = lexical[1]
    store.attach_vectors(StubVectors({runner_up: 0.95, "ban_le/ton_kho": 0.90}), "hybrid", 0.8, 1.0)  # type: ignore[arg-type]
    found = store.search(question, k=4, min_score=1.0)
    scores = dict((item.id, score) for item, score in found)
    assert scores["ban_le/ton_kho"] == pytest.approx(1 / 61 + 1 / 62)
    assert scores[runner_up] == pytest.approx(1 / 62 + 1 / 61)
    assert [item.id for item, _ in found][:2] == sorted([runner_up, "ban_le/ton_kho"])  # tie broken by id


def test_hybrid_drops_items_failing_both_thresholds(store: KnowledgeStore) -> None:
    # Weak vector match and a BM25 score under the hybrid floor: an unrelated question gets nothing.
    store.attach_vectors(StubVectors({"ban_le/ton_kho": 0.5}), "hybrid", 0.8, 1000.0)  # type: ignore[arg-type]
    assert store.search("công thức nấu phở bò", k=4, min_score=1.0) == []
    # A strong vector match passes on its own, even when BM25 would not keep anything.
    store.attach_vectors(StubVectors({"ban_le/giao_hang": 0.85}), "hybrid", 0.8, 1000.0)  # type: ignore[arg-type]
    assert [item.id for item, _ in store.search("tồn kho cuối kỳ", k=4, min_score=1.0)] == ["ban_le/giao_hang"]


def test_vector_mode_applies_min_sim_and_skips_always_apply(store: KnowledgeStore) -> None:
    store.attach_vectors(StubVectors({"ban_le/dong_nghia": 0.99, "ban_le/ton_kho": 0.9, "ban_le/giao_hang": 0.7}),
                         "vector", 0.8)  # type: ignore[arg-type]
    assert [item.id for item, _ in store.search("bất kỳ", k=4)] == ["ban_le/ton_kho"]


def test_domain_context_still_puts_always_apply_items_first(store: KnowledgeStore) -> None:
    store.attach_vectors(StubVectors({"ban_le/ton_kho": 0.9}), "vector", 0.8)  # type: ignore[arg-type]
    items = domain_context(store, "hàng tồn")
    always = [item.id for item in store.items(tier="domain") if item.always_apply]
    assert [item.id for item in items] == always + ["ban_le/ton_kho"]


def test_missing_model_falls_back_to_bm25(tmp_path: Path, store: KnowledgeStore) -> None:
    settings = Settings(retrieval="hybrid", embed_model="e5-small", embed_dir=str(tmp_path / "none"),
                        vectors_path=str(tmp_path / "v.duckdb"))
    assert connect_vectors(store, settings) == "bm25"
    assert store.mode == "bm25"
    assert [item.id for item, _ in store.search("tồn kho", k=1)] == ["ban_le/ton_kho"]
    assert connect_vectors(store, Settings(retrieval="bm25")) == "bm25"


def test_connect_vectors_uses_the_configured_model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                                   store: KnowledgeStore) -> None:
    monkeypatch.setattr("viqa.knowledge.vectors.OnnxEmbedder", lambda code, root: FakeEmbedder(code))
    settings = Settings(retrieval="hybrid", embed_model="e5-base", embed_min_sim="0.5",
                        vectors_path=str(tmp_path / "v.duckdb"))
    assert connect_vectors(store, settings) == "hybrid"
    assert store.mode == "hybrid" and store.min_sim == 0.5


def test_onnx_embedder_reports_missing_files(tmp_path: Path) -> None:
    with pytest.raises(EmbedError, match="pull e5-small"):
        OnnxEmbedder("e5-small", tmp_path)
    with pytest.raises(EmbedError, match="Không có mô hình"):
        OnnxEmbedder("khong-co", tmp_path)


def test_settings_reject_unknown_retrieval_and_place_vectors_under_knowledge_root() -> None:
    with pytest.raises(ValueError, match="VIQA_RETRIEVAL"):
        Settings(retrieval="llm")
    assert Path(Settings(knowledge_root="kb", vectors_path="").vectors_path) == Path("kb") / "vectors.duckdb"


def test_evaluate_reports_recall_mrr_precision_and_empty_rate(store: KnowledgeStore) -> None:
    questions = [
        {"id": "a", "style": "name", "q": "Vòng quay hàng tồn kho", "relevant": ["ban_le/ton_kho"]},
        {"id": "b", "style": "none", "q": "zzzz qqqq", "relevant": []},
    ]
    result = evaluate(store, questions, "bm25")
    assert result["recall@4"] == 1.0 and result["mrr"] == 1.0
    assert result["empty_ok"] == 1.0
    assert 0 < result["precision"] <= 1.0  # type: ignore[operator]
    assert result["recall_by_style"] == {"name": 1.0}


def test_all_mode_returns_every_domain_item_once(store: KnowledgeStore) -> None:
    assert connect_vectors(store, Settings(retrieval="all")) == "all"
    items = domain_context(store, "câu hỏi bất kỳ", k=4)
    domain = store.items(tier="domain")
    assert sorted(item.id for item in items) == sorted(item.id for item in domain)
    assert len(items) == len(domain)  # always-apply items are not repeated
