"""Vector store for knowledge items (T26d, D18): one DuckDB file, separate from any user data.

Rows are keyed by (item, model); `text_sha` lets `sync` re-embed only items whose text changed.
The store is small (hundreds of items), so search is an exact cosine scan without an ANN index.
"""
from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb

from viqa.knowledge.embed import MODELS, Embedder, EmbedError, OnnxEmbedder
from viqa.knowledge.model import KnowledgeItem

if TYPE_CHECKING:
    from viqa.config import Settings
    from viqa.knowledge.store import KnowledgeStore

log = logging.getLogger(__name__)


def item_text(item: KnowledgeItem) -> str:
    """What gets embedded: the title, the tags and the body."""
    tags = ", ".join(item.tags)
    return f"{item.title}\n{tags}\n{item.body}" if tags else f"{item.title}\n{item.body}"


def text_sha(item: Any, text: Callable[[Any], str] = item_text) -> str:
    return hashlib.sha256(text(item).encode("utf-8")).hexdigest()


class VectorStore:
    def __init__(self, path: str | Path, embedder: Embedder):
        self.embedder = embedder
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._con = duckdb.connect(str(path))
        self._con.execute(
            "CREATE TABLE IF NOT EXISTS vectors (item_id VARCHAR, tier VARCHAR, model VARCHAR, text_sha VARCHAR, "
            "embedding FLOAT[], PRIMARY KEY (item_id, model))"
        )

    def close(self) -> None:
        with self._lock:
            self._con.close()

    def sync(self, items: Iterable[Any], scope: set[str] | None = None,
             text: Callable[[Any], str] = item_text) -> int:
        """Embed new or changed items for this model, drop rows of removed items. Returns how many were embedded.

        Items need `id` and `tier`. `scope` limits which tiers this call owns (T23b): knowledge items and
        exemplars share the file, and syncing one must not drop the other's rows. None means every tier.
        """
        model = self.embedder.name
        wanted = {item.id: item for item in items}
        with self._lock:
            rows = self._con.execute(
                "SELECT item_id, tier, text_sha FROM vectors WHERE model = ?", [model]).fetchall()
            stored = {item_id: sha for item_id, tier, sha in rows if scope is None or tier in scope}
            stale = [item_id for item_id in stored if item_id not in wanted]
            changed = [item for item_id, item in sorted(wanted.items())
                       if stored.get(item_id) != text_sha(item, text)]
            for item_id in stale:
                self._con.execute("DELETE FROM vectors WHERE item_id = ? AND model = ?", [item_id, model])
        if not changed:
            return 0
        vectors = self.embedder.embed([text(item) for item in changed], "passage")
        with self._lock:
            for item, vector in zip(changed, vectors, strict=True):
                self._con.execute("DELETE FROM vectors WHERE item_id = ? AND model = ?", [item.id, model])
                self._con.execute("INSERT INTO vectors VALUES (?, ?, ?, ?, ?)",
                                  [item.id, item.tier, model, text_sha(item, text), vector])
        return len(changed)

    def search(self, query: str, tier: str, k: int) -> list[tuple[str, float]]:
        """(item id, cosine similarity), best first, for items of `tier` embedded with this model."""
        if k <= 0 or not query.strip():
            return []
        vector = self.embedder.embed([query], "query")[0]
        dim = len(vector)
        with self._lock:
            rows = self._con.execute(
                f"SELECT item_id, array_cosine_similarity(embedding::FLOAT[{dim}], ?::FLOAT[{dim}]) AS sim "
                "FROM vectors WHERE model = ? AND tier = ? ORDER BY sim DESC, item_id LIMIT ?",
                [vector, self.embedder.name, tier, k],
            ).fetchall()
        return [(item_id, float(sim)) for item_id, sim in rows]


def connect_vectors(store: KnowledgeStore, settings: Settings) -> str:
    """Attach the configured embedding retrieval to `store`; returns the mode actually in use.

    Any problem (unknown model, files not pulled, onnxruntime missing) falls back to bm25 with a
    warning, so the app keeps answering questions.
    """
    store.budget = settings.knowledge_budget
    if settings.retrieval in {"bm25", "all"}:
        store.mode = settings.retrieval  # type: ignore[assignment]
        return settings.retrieval
    try:
        embedder = OnnxEmbedder(settings.embed_model, settings.embed_dir)
        spec = MODELS[settings.embed_model]
        min_sim = float(settings.embed_min_sim) if settings.embed_min_sim else spec.min_sim
        vectors = VectorStore(settings.vectors_path, embedder)
        store.attach_vectors(vectors, settings.retrieval, min_sim, spec.hybrid_bm25)  # type: ignore[arg-type]
        store.exemplars.attach_vectors(vectors)  # T23b: exemplars share the file under their own tier
        store.styles.attach_vectors(vectors)  # T53b: so do the style cards
    except (EmbedError, duckdb.Error, OSError, ValueError) as exc:
        log.warning("Truy xuất tri thức dùng BM25 vì không nạp được embedding: %s", exc)
        if settings.retrieval == "auto":  # small stores still get every item; large ones rank with BM25
            store.mode = "auto"
            return "auto"
        return "bm25"
    return settings.retrieval
