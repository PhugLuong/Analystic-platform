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
from typing import Any

from viqa.knowledge.model import SLUG, KnowledgeError, KnowledgeItem, parse_markdown
from viqa.knowledge.search import BM25Index, tokenize

BUILTIN_DIR = Path(__file__).parent / "builtin"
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
        self._load()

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
               include_always: bool = False, relative: float = 0.0) -> list[tuple[KnowledgeItem, float]]:
        """Top-k items by BM25. `relative` drops items scoring below that share of the best score."""
        terms = tokenize(query)
        if not terms or k <= 0:
            return []
        with self._lock:
            if tier not in self._index:
                pool = sorted((i for i in self._items.values() if i.tier == tier), key=lambda i: i.id)
                self._index[tier] = (pool, BM25Index([_document(i) for i in pool]))
            pool, index = self._index[tier]
        ranked = sorted(
            ((item, score) for item, score in zip(pool, index.scores(terms), strict=True)
             if score >= min_score and (include_always or not item.always_apply)),
            key=lambda pair: (-pair[1], pair[0].id),
        )
        if ranked and relative > 0:
            floor = ranked[0][1] * relative
            ranked = [pair for pair in ranked if pair[1] >= floor]
        return ranked[:k]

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
            return item

    def delete(self, item_id: str) -> None:
        with self._lock:
            current = self._items[item_id]
            if current.source != "custom":
                raise PermissionError("Mục tri thức có sẵn chỉ đọc")
            self._path(current.pack, item_id.split("/", 1)[1]).unlink(missing_ok=True)
            del self._items[item_id]
            self._index = {}
