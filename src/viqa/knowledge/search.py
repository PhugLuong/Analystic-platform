"""BM25 over Vietnamese text: lowercase, drop diacritics (đ → d), syllables + adjacent bigrams.

Vietnamese words are often two syllables ("doanh thu", "khách hàng"), so bigrams carry most of the
meaning while single syllables keep recall. Keyword search (like Data Formulator's knowledge store)
needs no embedding quota, is deterministic and easy to explain in the report.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

STOPWORDS = frozenset(
    "la cua va cac nhung cho theo trong co bao nhieu the nao gi duoc mot nay do voi tu den ve hay hoac "
    "khong thi ma o tai nhu ra vao bi se da dang can hoi xem cho_biet bao_nhieu the_nao".split()
)
_TOKEN = re.compile(r"[a-z0-9]+")


def fold(text: str) -> str:
    """Lowercase and strip Vietnamese diacritics."""
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def tokenize(text: str) -> list[str]:
    syllables = _TOKEN.findall(fold(text))
    bigrams = [f"{a}_{b}" for a, b in zip(syllables, syllables[1:], strict=False)]
    return [t for t in syllables + bigrams if t not in STOPWORDS]


class BM25Index:
    def __init__(self, documents: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.freqs = [Counter(doc) for doc in documents]
        self.lengths = [len(doc) for doc in documents]
        self.avg_length = (sum(self.lengths) / len(documents)) if documents else 0.0
        df: Counter[str] = Counter()
        for freq in self.freqs:
            df.update(freq.keys())
        n = len(documents)
        self.idf = {term: math.log(1 + (n - count + 0.5) / (count + 0.5)) for term, count in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        terms = set(query)
        result = []
        for freq, length in zip(self.freqs, self.lengths, strict=True):
            score = 0.0
            norm = self.k1 * (1 - self.b + self.b * length / self.avg_length) if self.avg_length else self.k1
            for term in terms:
                tf = freq.get(term, 0)
                if tf:
                    score += self.idf[term] * tf * (self.k1 + 1) / (tf + norm)
            result.append(score)
        return result
