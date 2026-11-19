"""T56a: chart-anchored insight cards (bieu_do.yaml)."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import yaml

from viqa.chart import CHART_RULES

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "src" / "viqa" / "knowledge" / "styles" / "bieu_do.yaml"
SHAPES = {"single_value", "ranking", "list", "trend", "comparison", "other"}
MAIN = ["kpi", "barV", "barH", "line", "area", "pie", "scatter", "stackedBar", "groupedBar", "table"]
FIELDS = ["id", "chart", "shape", "source", "question", "tieu_de", "phan_tich", "y_nghia", "cum_tu_hinh"]
DOC = yaml.safe_load(FILE.read_text(encoding="utf-8"))
CARDS = DOC["cards"]


def _strip(text: str) -> str:
    return re.sub(r"\{[^}]*\}", "", text)


def _words(text: str) -> set[str]:
    text = unicodedata.normalize("NFC", text).casefold()
    return set(re.findall(r"\w+", text))


def test_cards_have_every_field_and_valid_kinds():
    assert 24 <= len(CARDS) <= 30
    assert len({card["id"] for card in CARDS}) == len(CARDS)
    for card in CARDS:
        for field in FIELDS:
            assert card.get(field), (card["id"], field)
        assert card["chart"] in CHART_RULES and card["shape"] in SHAPES
        assert isinstance(card["phan_tich"], list) and 2 <= len(card["phan_tich"]) <= 3
        assert isinstance(card["cum_tu_hinh"], list) and card["cum_tu_hinh"]
        assert set(DOC["vocabulary"]) >= {card["chart"]}


def test_no_digits_outside_placeholders():
    for card in CARDS:
        for text in [card["tieu_de"], *card["phan_tich"], card["y_nghia"]]:
            assert not re.search(r"\d", _strip(text)), (card["id"], text)
            assert text.count("{") == text.count("}")


def test_every_main_chart_has_three_cards_and_sources_exist():
    for kind in MAIN:
        assert sum(card["chart"] == kind for card in CARDS) >= 3, kind
    for card in CARDS:
        assert card["source"] in DOC["sources"]
    for source in DOC["sources"].values():
        for key in ["title", "url", "license", "learned", "accessed"]:
            assert source[key]
    assert {card["shape"] for card in CARDS} == SHAPES - {"other"} | {"other"}


def test_questions_do_not_repeat_any_bench_set():
    others = []
    for path in (ROOT / "bench").rglob("cases*.yaml"):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        others += [item["question"] for item in data.get("cases", []) if "question" in item]
    assert len(others) > 100
    for card in CARDS:
        mine = _words(card["question"])
        for other in others:
            theirs = _words(other)
            assert len(mine & theirs) / len(mine | theirs) < 0.6, (card["id"], other)
    for i, first in enumerate(CARDS):
        for second in CARDS[i + 1:]:
            a, b = _words(first["question"]), _words(second["question"])
            assert len(a & b) / len(a | b) < 0.6, (first["id"], second["id"])
