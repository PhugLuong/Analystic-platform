"""Measure general-knowledge retrieval on bench/retrieval/questions.yaml (T26d). No LLM calls.

    python -m viqa.knowledge.eval_retrieval --model e5-small --mode hybrid --split dev
    python -m viqa.knowledge.eval_retrieval --model e5-small --mode vector --split dev --sweep

Metrics, with the same cut-offs the SQL prompt uses (top 4, BM25 relative cut-off):
- recall@4: share of the labelled items found in the top 4, averaged over questions that have labels;
- mrr: 1 / rank of the first labelled item (0 when none is found);
- empty_ok: share of the unrelated questions (no labels) that retrieve nothing;
- embed_ms_p50: median time to embed one question.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

from viqa.knowledge import BUILTIN_DIR, RELATIVE_CUTOFF, KnowledgeStore
from viqa.knowledge.embed import MODELS, Embedder, OnnxEmbedder
from viqa.knowledge.vectors import VectorStore

QUESTIONS = Path("bench/retrieval/questions.yaml")
TOP_K = 4


class TimedEmbedder:
    """Wraps an embedder and records how long each single-question call takes."""

    def __init__(self, inner: Embedder):
        self.inner, self.name, self.dim = inner, inner.name, inner.dim
        self.query_ms: list[float] = []

    def embed(self, texts: list[str], role):  # type: ignore[no-untyped-def]
        start = time.perf_counter()
        vectors = self.inner.embed(texts, role)
        if role == "query" and len(texts) == 1:
            self.query_ms.append((time.perf_counter() - start) * 1000)
        return vectors


def load_questions(path: Path, split: str) -> list[dict]:
    rows = yaml.safe_load(path.read_text(encoding="utf-8"))["questions"]
    return [row for row in rows if split == "all" or row["split"] == split]


def evaluate(store: KnowledgeStore, questions: list[dict], mode: str) -> dict[str, object]:
    recalls, ranks, empties, precisions, details = [], [], [], [], []
    always = {item.id for item in store.items(tier="domain") if item.always_apply}
    for row in questions:
        found = [item.id for item, _ in store.search(row["q"], tier="domain", k=TOP_K, min_score=1.0,
                                                     relative=RELATIVE_CUTOFF, mode=mode)]  # type: ignore[arg-type]
        # Always-apply items reach every prompt without retrieval (T26f), so they are not scored.
        wanted = set(row["relevant"]) - always
        if wanted:
            recalls.append(len(wanted & set(found)) / len(wanted))
            first = next((index for index, item_id in enumerate(found, start=1) if item_id in wanted), 0)
            ranks.append(1 / first if first else 0.0)
            precisions.append(len(wanted & set(found)) / len(found) if found else 0.0)
        else:
            empties.append(1.0 if not found else 0.0)
        details.append({"id": row["id"], "style": row["style"], "found": found, "relevant": row["relevant"]})
    by_style: dict[str, list[float]] = {}
    for row, detail in zip(questions, details, strict=True):
        if row["relevant"]:
            wanted = set(row["relevant"]) - always
            by_style.setdefault(row["style"], []).append(len(wanted & set(detail["found"])) / len(wanted))
    return {
        "recall@4": round(statistics.fmean(recalls), 4) if recalls else None,
        "mrr": round(statistics.fmean(ranks), 4) if ranks else None,
        "empty_ok": round(statistics.fmean(empties), 4) if empties else None,
        "precision": round(statistics.fmean(precisions), 4) if precisions else None,
        "recall_by_style": {style: round(statistics.fmean(values), 4) for style, values in sorted(by_style.items())},
        "details": details,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m viqa.knowledge.eval_retrieval")
    parser.add_argument("--model", choices=sorted(MODELS), default="e5-small")
    parser.add_argument("--mode", choices=["bm25", "vector", "hybrid"], default="hybrid")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    parser.add_argument("--min-sim", type=float, default=None)
    parser.add_argument("--hybrid-bm25", type=float, default=None)
    parser.add_argument("--sim-start", type=float, default=0.60, help="first min_sim of the sweep (31 steps of 0.01)")
    parser.add_argument("--sweep", action="store_true", help="grid of min_sim x hybrid BM25 floor (dev only)")
    parser.add_argument("--models-dir", default="models")
    parser.add_argument("--questions", default=str(QUESTIONS))
    parser.add_argument("--out", default="bench/runs/retrieval")
    args = parser.parse_args(argv)

    questions = load_questions(Path(args.questions), args.split)
    store = KnowledgeStore(BUILTIN_DIR, None)
    embed_ms: list[float] = []
    if args.mode != "bm25":
        embedder = TimedEmbedder(OnnxEmbedder(args.model, args.models_dir))
        spec = MODELS[args.model]
        store.attach_vectors(VectorStore(":memory:", embedder), args.mode,  # type: ignore[arg-type]
                             spec.min_sim if args.min_sim is None else args.min_sim,
                             spec.hybrid_bm25 if args.hybrid_bm25 is None else args.hybrid_bm25)
        embed_ms = embedder.query_ms
    if args.sweep:
        floors = [1.0, 5.0, 8.0, 10.0, 12.0, 15.0] if args.mode == "hybrid" else [store.hybrid_bm25]
        for floor in floors:
            for step in range(0, 31):
                store.min_sim, store.hybrid_bm25 = round(args.sim_start + step * 0.01, 2), floor
                result = evaluate(store, questions, args.mode)
                print(f"bm25>={floor:<4} min_sim={store.min_sim:.2f} recall@4={result['recall@4']} "
                      f"mrr={result['mrr']} precision={result['precision']} empty_ok={result['empty_ok']}")
        return 0
    result = evaluate(store, questions, args.mode)
    result = {"model": args.model if args.mode != "bm25" else None, "mode": args.mode, "split": args.split,
              "min_sim": store.min_sim if args.mode != "bm25" else None,
              "hybrid_bm25": store.hybrid_bm25 if args.mode == "hybrid" else None,
              "embed_ms_p50": round(statistics.median(embed_ms), 1) if embed_ms else None,
              "knowledge_version": store.version()[:12], **result}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out / f"{stamp}_{args.mode}_{result['model'] or 'bm25'}_{args.split}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {key: value for key, value in result.items() if key != "details"}
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
