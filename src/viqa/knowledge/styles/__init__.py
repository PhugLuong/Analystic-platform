"""Style cards (T53b): short, number-free model answers of a data analyst, retrieved by answer shape and question.

A card teaches the structure and tone of an analyst's note (conclusion, findings, caveat, hypothesis); every figure in
it is a blank `{key}` that the model fills from the keyed facts of the current question (T53a), never a real number.
Cards come from `*.yaml` files next to this module; each file lists its `sources` (with licence), the `placeholders`
note and the `cards`. They are chosen like the exemplars (T23b): same answer shape first, then by closeness to the
question, with embeddings (tier "style") when attached and BM25 otherwise.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_args

import yaml

from viqa.contracts import AnswerShape
from viqa.knowledge.model import KnowledgeError
from viqa.knowledge.search import BM25Index, tokenize

if TYPE_CHECKING:
    from viqa.knowledge.vectors import VectorStore

STYLE_DIR = Path(__file__).parent
TIER = "style"
CHART_FILE = "bieu_do.yaml"
SHAPES = frozenset(get_args(AnswerShape))
# The keys of the T53a fact pack (see insight.py) plus the few text keys a card may need.
FACT_KEYS = frozenset("""
so_muc tong muc_1 gia_tri_1 muc_2 gia_tri_2 muc_4 muc_5 muc_cuoi gia_tri_cuoi ty_trong_1 ty_trong_2 ty_trong_top3
ty_trong_con_lai so_muc_con_lai lan_1_2 lan_1_tb lan_1_cuoi chenh_1_2 chenh_lech tb_muc trung_vi so_muc_80
so_muc_duoi_1 ty_trong_duoi_1 ty_le_chenh ky_dau gia_tri_dau ky_cuoi gia_tri_cuoi ty_le_thay_doi ky_dinh gia_tri_dinh
ky_day gia_tri_day tb_ky so_ky_tang so_ky_giam ky_truoc ty_le_ky_truoc tang_giam_ky_truoc ky_tang_manh muc_tang_manh
ky_giam_manh muc_giam_manh ty_le_cung_ky tang_giam_cung_ky ty_le_ky_cuoi_trung_vi ky_cuoi_bat_thuong tang_giam
ty_le_hai_cot
chieu don_vi hon_1_2_pt lan_lon_nho hon_lon_nho_pt muc_lon muc_nho chenh_diem_pt chenh_diem_pt_ky_truoc
chenh_diem_pt_cung_ky ky_thieu so_ky_thieu muc_do_tap_trung khoang_cach_1_2 xu_huong
nhanh_cham bien_1 bien_2 so_dong ty_le_nam_truoc tong_nhom tb_nhom chenh_lech_cuoi ty_trong_nhom ty_trong_5
binh_quan_thang gia_tri_tb ty_le_huy so_don_huy tong_don so_khach tong_doanh_thu
""".split())
# Fixed thresholds that a card may spell out: they define the fact ("80% tổng"), they are not data.
_FIXED_NUMBERS = re.compile(r"80%|dưới 1%|2 lần|12 tháng|3 (?:sản phẩm|mục|danh mục) đầu")
_BLANK = re.compile(r"\{([^{}]*)\}")
_DIGITS = re.compile(r"\d+")


@dataclass(frozen=True)
class StyleCard:
    id: str  # "<file>/<id>", unique in the shared vector file
    shape: str
    patterns: tuple[str, ...]
    source: str
    question: str
    ket_luan: str
    phat_hien: tuple[str, ...]
    luu_y: str
    gia_thuyet: str
    cau_hoi_tiep: tuple[str, ...]
    tier: str = TIER


@dataclass(frozen=True)
class ChartCard:
    """T56b: a chart-anchored card (bieu_do.yaml): the analyst's words written beside one kind of chart."""
    id: str
    chart: str
    shape: str
    source: str
    question: str
    tieu_de: str  # the figure title: the main message
    phan_tich: tuple[str, ...]  # sentences that point at what can be seen on the figure
    y_nghia: str  # the "so what" line
    cum_tu_hinh: tuple[str, ...]
    tier: str = TIER

    @property
    def gia_thuyet(self) -> str:  # the "so what" plays the hypothesis part (the copy check reads this name)
        return self.y_nghia

    def texts(self) -> tuple[str, ...]:
        return (self.tieu_de, *self.phan_tich, self.y_nghia)


@dataclass
class ChartFile:
    sources: dict[str, Any] = field(default_factory=dict)
    vocabulary: dict[str, dict[str, tuple[str, ...]]] = field(default_factory=dict)
    cards: list[ChartCard] = field(default_factory=list)


@dataclass
class StyleFile:
    sources: dict[str, Any] = field(default_factory=dict)
    placeholders: str = ""
    cards: list[StyleCard] = field(default_factory=list)


def style_text(card: StyleCard) -> str:
    """What gets embedded: the sample question, since a new question is matched against questions."""
    return card.question


def _text(row: dict[str, Any], key: str, where: str) -> str:
    value = row.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise KnowledgeError(f"{where}: {key} phải là chuỗi")
    return value.strip()


def _texts(row: dict[str, Any], key: str, where: str) -> tuple[str, ...]:
    value = row.get(key) or []
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise KnowledgeError(f"{where}: {key} phải là danh sách chuỗi")
    return tuple(item.strip() for item in value)


def _check_text(text: str, question: str, where: str) -> None:
    unknown = sorted({key for key in _BLANK.findall(text) if key not in FACT_KEYS})
    if unknown:
        raise KnowledgeError(f"{where}: khóa chỗ trống lạ {', '.join('{' + key + '}' for key in unknown)}")
    bare = _FIXED_NUMBERS.sub("", _BLANK.sub("", text))
    allowed = set(_DIGITS.findall(question))
    stray = [token for token in _DIGITS.findall(bare) if token not in allowed]
    if stray:
        raise KnowledgeError(f"{where}: có số ngoài chỗ trống ({', '.join(stray)}): {text}")


def load_file(path: Path) -> StyleFile:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    sources, rows = data.get("sources"), data.get("cards")
    if not isinstance(sources, dict) or not sources or not isinstance(rows, list):
        raise KnowledgeError(f"{path.name}: thiếu sources hoặc cards")
    for name, source in sources.items():
        if not isinstance(source, dict) or not source.get("license") or not source.get("url"):
            raise KnowledgeError(f"{path.name}: nguồn {name} thiếu license hoặc url")
    loaded = StyleFile(sources, str(data.get("placeholders") or "").strip())
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            raise KnowledgeError(f"{path.name}: thẻ thiếu id")
        where = f"{path.name}: thẻ {row['id']}"
        if row["id"] in seen:
            raise KnowledgeError(f"{where}: id bị trùng")
        seen.add(row["id"])
        if row.get("shape") not in SHAPES:
            raise KnowledgeError(f"{where}: shape không hợp lệ ({row.get('shape')})")
        if row.get("source") not in sources:
            raise KnowledgeError(f"{where}: source không có trong sources ({row.get('source')})")
        question = _text(row, "question", where)
        if not question:
            raise KnowledgeError(f"{where}: thiếu question")
        card = StyleCard(
            id=f"{path.stem}/{row['id']}", shape=row["shape"], patterns=tuple(row.get("patterns") or ()),
            source=row["source"], question=question, ket_luan=_text(row, "ket_luan", where),
            phat_hien=_texts(row, "phat_hien", where), luu_y=_text(row, "luu_y", where),
            gia_thuyet=_text(row, "gia_thuyet", where), cau_hoi_tiep=_texts(row, "cau_hoi_tiep", where))
        if not card.ket_luan:
            raise KnowledgeError(f"{where}: thiếu ket_luan")
        for text in (card.ket_luan, *card.phat_hien, card.luu_y, card.gia_thuyet):
            _check_text(text, question, where)
        for text in card.cau_hoi_tiep:  # numbers are free here, blanks are not allowed
            if _BLANK.search(text):
                raise KnowledgeError(f"{where}: cau_hoi_tiep không được có chỗ trống")
        loaded.cards.append(card)
    return loaded


def load_chart_file(path: Path) -> ChartFile:
    """T56b: the chart cards and the `vocabulary` block of bieu_do.yaml. Blanks are free names (not T53a keys)."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    sources, rows, vocab = data.get("sources"), data.get("cards"), data.get("vocabulary") or {}
    if not isinstance(sources, dict) or not sources or not isinstance(rows, list) or not isinstance(vocab, dict):
        raise KnowledgeError(f"{path.name}: thiếu sources, cards hoặc vocabulary")
    loaded = ChartFile(sources, {
        str(kind): {"yeu_to": tuple(str(x) for x in (words or {}).get("yeu_to", [])),
                    "cum_chung": tuple(str(x) for x in (words or {}).get("cum_chung", []))}
        for kind, words in vocab.items()})
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            raise KnowledgeError(f"{path.name}: thẻ thiếu id")
        where = f"{path.name}: thẻ {row['id']}"
        if row["id"] in seen:
            raise KnowledgeError(f"{where}: id bị trùng")
        seen.add(row["id"])
        if row.get("shape") not in SHAPES or not row.get("chart"):
            raise KnowledgeError(f"{where}: thiếu chart hoặc shape không hợp lệ")
        if row.get("source") not in sources:
            raise KnowledgeError(f"{where}: source không có trong sources ({row.get('source')})")
        card = ChartCard(
            id=f"{path.stem}/{row['id']}", chart=str(row["chart"]), shape=row["shape"], source=row["source"],
            question=_text(row, "question", where), tieu_de=_text(row, "tieu_de", where),
            phan_tich=_texts(row, "phan_tich", where), y_nghia=_text(row, "y_nghia", where),
            cum_tu_hinh=_texts(row, "cum_tu_hinh", where))
        if not card.question or not card.tieu_de or not card.phan_tich:
            raise KnowledgeError(f"{where}: thiếu question, tieu_de hoặc phan_tich")
        loaded.cards.append(card)
    return loaded


class StyleBank:
    def __init__(self, root: Path = STYLE_DIR):
        files = [load_file(path) for path in sorted(Path(root).glob("*.yaml"))
                 if path.name != CHART_FILE]  # the chart cards have another format (T56a) and their own loader
        chart_path = Path(root) / CHART_FILE
        chart = load_chart_file(chart_path) if chart_path.exists() else ChartFile()
        self.chart_cards: list[ChartCard] = chart.cards
        self.chart_vocabulary: dict[str, dict[str, tuple[str, ...]]] = chart.vocabulary
        self.chart_sources: dict[str, Any] = chart.sources
        self._chart_index = BM25Index([tokenize(card.question) for card in self.chart_cards])
        self.sources: dict[str, Any] = {name: value for file in files for name, value in file.sources.items()}
        self.placeholders = " ".join(file.placeholders for file in files if file.placeholders)
        self.items: list[StyleCard] = [card for file in files for card in file.cards]
        ids = [card.id for card in self.items]
        if len(ids) != len(set(ids)):
            raise KnowledgeError("Mã thẻ mẫu bị trùng")
        self._by_id = {card.id: card for card in self.items}
        self._index = BM25Index([tokenize(card.question) for card in self.items])
        self._vectors: VectorStore | None = None

    def get(self, card_id: str) -> StyleCard | None:
        return self._by_id.get(card_id)

    def version(self) -> str:
        digest = hashlib.sha256()
        for card in self.items:
            digest.update(f"{card.id}\n{card.shape}\n{card.question}\n{card.ket_luan}\n".encode())
        return digest.hexdigest()[:12]

    def attach_vectors(self, vectors: VectorStore) -> int:
        """Rank with embeddings from now on; embeds new or changed questions. Returns how many were embedded."""
        embedded = vectors.sync(self.items, scope={TIER}, text=style_text)
        self._vectors = vectors
        return embedded

    def _ranked(self, question: str) -> list[StyleCard]:
        """Every card, closest question first; ties by id."""
        if self._vectors is not None and question.strip():
            found = [self._by_id[item_id] for item_id, _ in self._vectors.search(question, TIER, len(self.items))
                     if item_id in self._by_id]
            rest = sorted((card for card in self.items if card not in found), key=lambda card: card.id)
            return found + rest
        scores = self._index.scores(tokenize(question)) if question.strip() else [0.0] * len(self.items)
        order = sorted(range(len(self.items)), key=lambda index: (-scores[index], self.items[index].id))
        return [self.items[index] for index in order]

    def search(self, question: str, shape: str, k: int = 2) -> list[StyleCard]:
        """`k` cards of the same answer shape, closest question first; short of `k`, cards of shape "other"."""
        if k <= 0 or not self.items:
            return []
        ranked = self._ranked(question)
        chosen = [card for card in ranked if card.shape == shape]
        if len(chosen) < k and shape != "other":
            chosen += [card for card in ranked if card.shape == "other"]
        return chosen[:k]


    def search_chart(self, question: str, chart: str, shape: str, k: int = 2) -> list[ChartCard]:
        """T56b: `k` chart cards, the same kind of chart first, then the same answer shape, then the closest question
        (BM25); ties by id."""
        if k <= 0 or not self.chart_cards:
            return []
        scores = self._chart_index.scores(tokenize(question)) if question.strip() else [0.0] * len(self.chart_cards)
        order = sorted(range(len(self.chart_cards)), key=lambda index: (
            self.chart_cards[index].chart != chart, self.chart_cards[index].shape != shape, -scores[index],
            self.chart_cards[index].id))
        return [self.chart_cards[index] for index in order[:k]]


@lru_cache(maxsize=1)
def default_bank() -> StyleBank:
    """The built-in cards, for a pipeline that has no knowledge store."""
    return StyleBank()


def style_cards_block(cards: list[StyleCard]) -> str:
    """Block for the insight prompt: each card as a sample question and its parts, blanks left as `{key}`."""
    if not cards:
        return ""
    lines = ["Thẻ mẫu của nhà phân tích (chỉ để học cấu trúc và văn phong; mỗi thẻ viết cho một cửa hàng khác):"]
    for number, card in enumerate(cards, start=1):
        lines += [f"Thẻ {number}. Câu hỏi mẫu: {card.question}", f"ket_luan: {card.ket_luan}", "phat_hien:"]
        lines += [f"- {item}" for item in card.phat_hien] or ["- (để trống)"]
        lines += [f"luu_y: {card.luu_y or '(để trống)'}", f"gia_thuyet: {card.gia_thuyet or '(để trống)'}"]
    lines.append("Chỗ trống {khóa} nghĩa là lấy đúng giá trị của khóa đó trong dữ kiện; khóa nào không có trong dữ "
                 "kiện thì bỏ câu.")
    return "\n".join(lines) + "\n"


def chart_cards_block(cards: list[ChartCard]) -> str:
    """Block for the V3 prompt: each card as a figure title, the sentences beside the figure and the "so what"."""
    if not cards:
        return ""
    lines = ["Thẻ mẫu cách chuyên gia viết cạnh biểu đồ (chỉ để học cấu trúc và văn phong; mỗi thẻ viết cho một cửa "
             "hàng và một biểu đồ khác):"]
    for number, card in enumerate(cards, start=1):
        lines += [f"Thẻ {number} (biểu đồ {card.chart}). Câu hỏi mẫu: {card.question}", f"ket_luan: {card.tieu_de}",
                  "phat_hien:"]
        lines += [f"- {item}" for item in card.phan_tich]
        lines.append(f"gia_thuyet: {card.y_nghia}")
    lines.append("Chỗ trống {tên} nghĩa là lấy đúng số hoặc tên mục trong dữ kiện của câu hỏi hiện tại; không có thì "
                 "bỏ câu. Không chép lại câu nào của thẻ.")
    return "\n".join(lines) + "\n"


__all__ = ["FACT_KEYS", "STYLE_DIR", "TIER", "ChartCard", "ChartFile", "StyleBank", "StyleCard", "StyleFile",
           "chart_cards_block", "default_bank", "load_chart_file", "load_file", "style_cards_block", "style_text"]
