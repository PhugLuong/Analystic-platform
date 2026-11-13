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


def method_context(store: KnowledgeStore, kind: str, question: str | None = None, k: int = 2) -> list[KnowledgeItem]:
    """Tier C skills for a question kind ("describe", "analyze", "report").

    Without a question: every skill of that kind, in stable order. With a question (T26c): the
    always-apply skills of that kind, then up to `k` more retrieved for the question, so a prompt
    gets the core writing rules plus the one or two frameworks that fit (period comparison, Pareto...).
    """
    pool = [item for item in store.items(tier="method") if kind in item.kinds]
    if question is None:
        return pool
    always = [item for item in pool if item.always_apply]
    wanted = {item.id for item in pool if not item.always_apply}
    found = [item for item, _ in store.search(question, tier="method", k=len(wanted), min_score=1.0,
                                               relative=RELATIVE_CUTOFF, mode=store.ranked_mode())
             if item.id in wanted]
    return always + found[:k]


__all__ = ["BUILTIN_DIR", "KnowledgeError", "KnowledgeItem", "KnowledgeStore", "domain_context", "method_context"]
