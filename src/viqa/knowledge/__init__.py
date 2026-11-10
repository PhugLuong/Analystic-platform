"""Three-tier knowledge (decision D12): A domain packs, C analysis methods (this package); B lives in workspaces."""
from __future__ import annotations

from viqa.knowledge.model import KnowledgeError, KnowledgeItem
from viqa.knowledge.store import BUILTIN_DIR, KnowledgeStore

RELATIVE_CUTOFF = 0.35


def domain_context(store: KnowledgeStore, question: str, k: int = 4, min_score: float = 1.0) -> list[KnowledgeItem]:
    """Tier A for one question: every always-apply item, then the top-k retrieved items.

    Items scoring below RELATIVE_CUTOFF of the best match are dropped: the best match is
    usually right, weak tail matches mostly add noise to the prompt.
    """
    always = [item for item in store.items(tier="domain") if item.always_apply]
    retrieved = [item for item, _ in store.search(question, tier="domain", k=k, min_score=min_score,
                                                  relative=RELATIVE_CUTOFF)]
    return always + retrieved


def method_context(store: KnowledgeStore, kind: str) -> list[KnowledgeItem]:
    """Tier C skills for a question kind ("describe", "analyze", "report"), in stable order."""
    return [item for item in store.items(tier="method") if kind in item.kinds]


__all__ = ["BUILTIN_DIR", "KnowledgeError", "KnowledgeItem", "KnowledgeStore", "domain_context", "method_context"]
