"""Exemplar bank (T23b, D18 item 4): expert "question → SQL → insight" examples written on a public retail dataset
that no benchmark uses (UCI Online Retail II, CC BY 4.0).

The examples closest to a question go into the SQL prompt, and their insights into the insight prompt as writing
models: few-shot examples chosen by similarity, in the spirit of DAIL-SQL (Gao et al., 2023). They come from the
shared vector store (tier "exemplar") when it is attached, else from BM25 over the questions.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from viqa.knowledge.model import KnowledgeError
from viqa.knowledge.search import BM25Index, tokenize

if TYPE_CHECKING:
    from viqa.knowledge.vectors import VectorStore

EXEMPLAR_DIR = Path(__file__).parent
TIER = "exemplar"
REQUIRED = ("id", "question", "sql", "insight")


@dataclass(frozen=True)
class Exemplar:
    id: str  # "<dataset>/<id>"
    question: str
    sql: str
    insight: str
    patterns: tuple[str, ...]
    chart: str
    dataset: str
    schema: str
    tier: str = TIER


def exemplar_text(exemplar: Exemplar) -> str:
    """What gets embedded: the question only, since a new question is matched against questions."""
    return exemplar.question


def _load(path: Path) -> list[Exemplar]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    dataset, schema = data.get("dataset"), data.get("schema")
    if not dataset or not schema or not data.get("license") or not data.get("source"):
        raise KnowledgeError(f"{path.name}: thiếu dataset, schema, license hoặc source")
    exemplars = []
    for row in data.get("exemplars") or []:
        missing = [key for key in REQUIRED if not row.get(key)]
        if missing:
            raise KnowledgeError(f"{path.name}: ví dụ {row.get('id')} thiếu {', '.join(missing)}")
        exemplars.append(Exemplar(
            id=f"{dataset}/{row['id']}", question=row["question"].strip(), sql=row["sql"].strip(),
            insight=row["insight"].strip(), patterns=tuple(row.get("patterns") or ()), chart=row.get("chart", ""),
            dataset=dataset, schema=schema.strip()))
    return exemplars


class ExemplarBank:
    def __init__(self, root: Path = EXEMPLAR_DIR):
        self.items: list[Exemplar] = [ex for path in sorted(Path(root).glob("*.yaml")) for ex in _load(path)]
        ids = [ex.id for ex in self.items]
        if len(ids) != len(set(ids)):
            raise KnowledgeError("Mã ví dụ bị trùng")
        self._by_id = {ex.id: ex for ex in self.items}
        self._index = BM25Index([tokenize(ex.question) for ex in self.items])
        self._vectors: VectorStore | None = None

    def get(self, exemplar_id: str) -> Exemplar | None:
        return self._by_id.get(exemplar_id)

    def version(self) -> str:
        digest = hashlib.sha256()
        for ex in self.items:
            digest.update(f"{ex.id}\n{ex.question}\n{ex.sql}\n{ex.insight}\n".encode())
        return digest.hexdigest()[:12]

    def attach_vectors(self, vectors: VectorStore) -> int:
        """Search with embeddings from now on; embeds new or changed questions. Returns how many were embedded."""
        embedded = vectors.sync(self.items, scope={TIER}, text=exemplar_text)
        self._vectors = vectors
        return embedded

    def search(self, question: str, k: int = 3) -> list[Exemplar]:
        """The `k` examples whose questions are closest to `question`, best first."""
        if k <= 0 or not self.items or not question.strip():
            return []
        if self._vectors is not None:
            found = self._vectors.search(question, TIER, k)
            return [self._by_id[item_id] for item_id, _ in found if item_id in self._by_id]
        scores = self._index.scores(tokenize(question))
        ranked = sorted(range(len(self.items)), key=lambda index: (-scores[index], self.items[index].id))
        return [self.items[index] for index in ranked[:k] if scores[index] > 0]


def sql_examples(examples: list[Exemplar]) -> str:
    """Block for the SQL prompt; empty when there is no example, so the prompt stays as before."""
    if not examples:
        return ""
    lines = ["", "Ví dụ trên một bộ dữ liệu khác (chỉ để học cách viết SQL; không dùng bảng, cột hay giá trị "
                 "của các ví dụ này):"]
    for schema in dict.fromkeys(ex.schema for ex in examples):
        lines += ["Lược đồ của bộ dữ liệu ví dụ:", schema]
    for number, ex in enumerate(examples, start=1):
        lines += [f"Ví dụ {number}. Câu hỏi: {ex.question}", "SQL:", ex.sql]
    return "\n".join(lines) + "\n"


def insight_examples(examples: list[Exemplar], k: int = 2) -> str:
    """Block for the insight prompt (writing models only); empty when there is no example."""
    if not examples or k <= 0:
        return ""
    lines = ["", "Nhận xét mẫu trên một bộ dữ liệu khác (chỉ để học cách viết: trả lời thẳng, so sánh, nêu điều cần "
                 "kiểm tra; không lấy con số, tên hay kết luận từ đây):"]
    lines += [f"- Câu hỏi: {ex.question}\n  Nhận xét: {ex.insight}" for ex in examples[:k]]
    return "\n".join(lines) + "\n"


__all__ = ["EXEMPLAR_DIR", "TIER", "Exemplar", "ExemplarBank", "exemplar_text", "insight_examples", "sql_examples"]
