"""Knowledge store for tiers A (domain packs) and C (analysis methods) — task T09, decision D12.

Built-in items ship with the code (`builtin/<pack>/<slug>.md`, read-only). Custom items live under
`custom_dir/<pack>/<slug>.md` and can be created, edited and deleted through the API. Tier B
(workspace knowledge) stays in each workspace's manifest (descriptions + `conventions_vi`).
"""
from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from viqa.knowledge.exemplars import ExemplarBank
from viqa.knowledge.model import SLUG, KnowledgeError, KnowledgeItem, parse_markdown
from viqa.knowledge.search import BM25Index, tokenize
from viqa.knowledge.styles import StyleBank

if TYPE_CHECKING:
    from viqa.knowledge.vectors import VectorStore

Mode = Literal["bm25", "vector", "hybrid", "all", "auto"]
MODES = ("bm25", "vector", "hybrid", "all", "auto")
RANKED = ("bm25", "vector", "hybrid")
BUDGET_CHARS = 12_000  # T26f: `auto` sends every item while a tier's prompt lines fit this many characters
RRF_K = 60  # reciprocal rank fusion constant (Cormack et al., 2009)
CANDIDATES = 20  # how many items each side contributes before fusion

BUILTIN_DIR = Path(__file__).parent / "builtin"
SCOPE = {"domain", "method"}  # vector-store tiers this store owns
TITLE_WEIGHT, TAG_WEIGHT = 3, 2


def _document(item: KnowledgeItem) -> list[str]:
    return (tokenize(item.title) * TITLE_WEIGHT) + (tokenize(" ".join(item.tags)) * TAG_WEIGHT) + tokenize(item.body)


class KnowledgeStore:
    def __init__(self, builtin_dir: Path = BUILTIN_DIR, custom_dir: Path | None = None):
        self.builtin_dir = Path(builtin_dir)
        self.custom_dir = Path(custom_dir) if custom_dir is not None else None
        self._lock = threading.Lock()
        self._items: dict[str, KnowledgeItem] = {}
        self._index: dict[str, tuple[list[KnowledgeItem], BM25Index]] = {}
        self._vectors: VectorStore | None = None
        self.mode: Mode = "bm25"
        self.min_sim = 0.0
        self.hybrid_bm25 = 1.0
        self.budget = BUDGET_CHARS
        self.exemplars = ExemplarBank()  # T23b: built-in, read-only
        self.styles = StyleBank()  # T53b: analyst style cards, built-in, read-only
        self._load()

    def attach_vectors(self, vectors: VectorStore, mode: Mode, min_sim: float, hybrid_bm25: float = 1.0) -> int:
        """Use embeddings for `search` (T26d). Syncs the vector store now; returns how many items were embedded."""
        if mode not in MODES:
            raise ValueError(f"Chế độ truy xuất không hợp lệ: {mode}")
        embedded = vectors.sync(self.items(), scope=SCOPE)
        self._vectors, self.mode, self.min_sim, self.hybrid_bm25 = vectors, mode, min_sim, hybrid_bm25
        return embedded

    def ranked_mode(self) -> Mode:
        """The ranking behind `all`/`auto`, for callers that need the best few items (method skills)."""
        return self.mode if self.mode in RANKED else "hybrid"

    def prompt_chars(self, tier: str = "domain") -> int:
        return sum(len(item.prompt_line()) for item in self.items(tier=tier))

    def _resync(self) -> None:
        if self._vectors is not None:
            self._vectors.sync(self.items(), scope=SCOPE)

    # ---- loading -------------------------------------------------------------------------
    def _read_dir(self, root: Path, source: str) -> dict[str, KnowledgeItem]:
        found: dict[str, KnowledgeItem] = {}
        if not root.is_dir():
            return found
        for pack_dir in sorted(p for p in root.iterdir() if p.is_dir() and SLUG.fullmatch(p.name)):
            for path in sorted(pack_dir.glob("*.md")):
                item = parse_markdown(path.read_text(encoding="utf-8"), pack=pack_dir.name, slug=path.stem,
                                      source=source)  # type: ignore[arg-type]
                found[item.id] = item
        return found

    def _load(self) -> None:
        builtin = self._read_dir(self.builtin_dir, "builtin")
        custom = self._read_dir(self.custom_dir, "custom") if self.custom_dir else {}
        clash = sorted(set(builtin) & set(custom))
        if clash:
            raise KnowledgeError(f"Mục tùy chỉnh trùng mục có sẵn: {', '.join(clash)}")
        self._items = {**builtin, **custom}
        self._index = {}

    # ---- reading -------------------------------------------------------------------------
    def items(self, tier: str | None = None, pack: str | None = None) -> list[KnowledgeItem]:
        with self._lock:
            values = list(self._items.values())
        return sorted(
            (i for i in values if (tier is None or i.tier == tier) and (pack is None or i.pack == pack)),
            key=lambda i: i.id,
        )

    def get(self, item_id: str) -> KnowledgeItem:
        with self._lock:
            return self._items[item_id]

    def version(self) -> str:
        """SHA-256 of every item (for benchmark meta: reproducible knowledge state)."""
        digest = hashlib.sha256()
        for item in self.items():
            digest.update(item.id.encode())
            digest.update(item.to_markdown().encode())
        return digest.hexdigest()

    def search(self, query: str, tier: str = "domain", k: int = 4, min_score: float = 1.0,
               include_always: bool = False, relative: float = 0.0, mode: Mode | None = None,
               ) -> list[tuple[KnowledgeItem, float]]:
        """Top-k items for `query`.

        - bm25: BM25 score; `min_score` and `relative` (share of the best score) cut weak matches.
        - vector: cosine similarity from the vector store; items below `min_sim` are dropped.
        - hybrid: reciprocal rank fusion of both rankings; an item is kept only when its cosine
          reaches `min_sim` or its BM25 score reaches `hybrid_bm25` (a stricter floor than
          `min_score`), so an unrelated question pulls in nothing.
        - all (T26e baseline): every item of the tier, ignoring `k` and every threshold.
        - auto (T26f): `all` while the tier's prompt lines fit `budget` characters, else hybrid.
        Without an attached vector store, vector and hybrid fall back to bm25.
        """
        mode = mode or self.mode
        if mode == "auto":
            mode = "all" if self.prompt_chars(tier) <= self.budget else "hybrid"
        if mode == "all":
            return [(item, 1.0) for item in self.items(tier=tier) if include_always or not item.always_apply]
        if k <= 0:
            return []
        if self._vectors is None or mode == "bm25":
            return self._bm25(query, tier, min_score, include_always, relative)[:k]
        dense = [(self.get(item_id), sim) for item_id, sim in self._vectors.search(query, tier, CANDIDATES)
                 if item_id in self._items and (include_always or not self._items[item_id].always_apply)]
        if mode == "vector":
            return [(item, sim) for item, sim in dense if sim >= self.min_sim][:k]
        lexical = self._bm25(query, tier, 0.0, include_always, 0.0)[:CANDIDATES]
        passed = {item.id for item, _ in self._bm25(query, tier, max(min_score, self.hybrid_bm25), include_always,
                                                    relative)}
        passed |= {item.id for item, sim in dense if sim >= self.min_sim}
        fused: dict[str, float] = {}
        for ranking in (lexical, dense):
            for rank, (item, _) in enumerate(ranking, start=1):
                fused[item.id] = fused.get(item.id, 0.0) + 1.0 / (RRF_K + rank)
        ranked = sorted(((self.get(item_id), score) for item_id, score in fused.items() if item_id in passed),
                        key=lambda pair: (-pair[1], pair[0].id))
        return ranked[:k]

    def _bm25(self, query: str, tier: str, min_score: float, include_always: bool,
              relative: float) -> list[tuple[KnowledgeItem, float]]:
        terms = tokenize(query)
        if not terms:
            return []
        with self._lock:
            if tier not in self._index:
                pool = sorted((i for i in self._items.values() if i.tier == tier), key=lambda i: i.id)
                self._index[tier] = (pool, BM25Index([_document(i) for i in pool]))
            pool, index = self._index[tier]
        ranked = sorted(
            ((item, score) for item, score in zip(pool, index.scores(terms), strict=True)
             if score > 0 and score >= min_score and (include_always or not item.always_apply)),
            key=lambda pair: (-pair[1], pair[0].id),
        )
        if ranked and relative > 0:
            floor = ranked[0][1] * relative
            ranked = [pair for pair in ranked if pair[1] >= floor]
        return ranked

    # ---- custom items --------------------------------------------------------------------
    def _path(self, pack: str, slug: str) -> Path:
        if self.custom_dir is None:
            raise PermissionError("Không có thư mục tri thức tùy chỉnh")
        if not SLUG.fullmatch(pack) or not SLUG.fullmatch(slug):
            raise KnowledgeError("pack và tên mục chỉ gồm [a-z0-9_]")
        return self.custom_dir / pack / f"{slug}.md"

    def _write(self, item: KnowledgeItem, slug: str) -> None:
        path = self._path(item.pack, slug)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".md.tmp")
        temporary.write_text(item.to_markdown(), encoding="utf-8")
        os.replace(temporary, path)

    def create(self, pack: str, slug: str, data: dict[str, Any]) -> KnowledgeItem:
        item_id = f"{pack}/{slug}"
        with self._lock:
            if item_id in self._items:
                raise FileExistsError(item_id)
            try:
                item = KnowledgeItem(id=item_id, pack=pack, source="custom", **data)
            except (TypeError, ValueError) as exc:
                raise KnowledgeError(f"Mục tri thức không hợp lệ: {exc}") from exc
            self._write(item, slug)
            self._items[item_id] = item
            self._index = {}
        self._resync()
        return item

    def update(self, item_id: str, data: dict[str, Any]) -> KnowledgeItem:
        with self._lock:
            current = self._items[item_id]
            if current.source != "custom":
                raise PermissionError("Mục tri thức có sẵn chỉ đọc")
            merged = {**current.model_dump(exclude={"id", "pack", "source"}), **data}
            try:
                item = KnowledgeItem(id=item_id, pack=current.pack, source="custom", **merged)
            except (TypeError, ValueError) as exc:
                raise KnowledgeError(f"Mục tri thức không hợp lệ: {exc}") from exc
            self._write(item, item_id.split("/", 1)[1])
            self._items[item_id] = item
            self._index = {}
        self._resync()
        return item

    def delete(self, item_id: str) -> None:
        with self._lock:
            current = self._items[item_id]
            if current.source != "custom":
                raise PermissionError("Mục tri thức có sẵn chỉ đọc")
            self._path(current.pack, item_id.split("/", 1)[1]).unlink(missing_ok=True)
            del self._items[item_id]
            self._index = {}
        self._resync()
