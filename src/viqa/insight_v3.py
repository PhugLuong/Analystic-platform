"""Insight V3 (T56b): the analyst's note written beside the chart that is drawn.

The prompt carries the chart vocabulary (`chart_vocab`) and two chart cards of the same kind of chart. Every rule of
V2 (number check per sentence, leaks, basis of a comparison, hypothesis checks, one rewrite of a bad conclusion)
stays; V3 adds, with no model: a sentence that describes the chart the wrong way (the "highest" bar that is not the
highest item) is dropped, a sentence copied from a chart card is dropped, and findings that name no visible element
are only noted (`anchor_rate`).
"""
from __future__ import annotations

import re
from typing import Any

from viqa import prompts
from viqa.chart_vocab import NO_CHART, PLAIN_KINDS, TABLE_ELEMENT, ChartVocab, anchored, wrong_anchor
from viqa.contracts import InsightOutputV2, SchemaContext
from viqa.insight import (
    FALLBACK_FACTS,
    MAX_NEXT_QUESTIONS,
    Facts,
    Insight,
    LeakContext,
    _check_parts,
    _clean_questions,
    _settle,
    _tables,
    column_meanings,
    compose_text,
    conclusion_problem,
    drop_repeated_findings,
    fallback_reason,
    hypothesis_overlap,
    keyed_facts,
    leak_context,
    record_drop,
    resolve_names,
    schema_vocabulary,
    sentence_problem,
    split_sentences,
    with_currency,
    with_name_numbers,
)
from viqa.knowledge.model import KnowledgeItem
from viqa.knowledge.styles import ChartCard, chart_cards_block
from viqa.llm import LLMClient, LLMError
from viqa.metricname import alias_words, is_identifier

_PLAIN = "giá trị"
ANCHORLESS = PLAIN_KINDS  # T56h: nothing to point at; outside the anchor rate
LAYOUT = re.compile(  # T56i: a sentence about where things sit on a figure, which a number or a table does not have
    r"ô chỉ số|nằm cạnh|mốc so sánh|hiển thị ở phần|góc trên|phía dưới ô", re.IGNORECASE)
CARD_COPY = 0.6  # Jaccard overlap with any text of a chart card from which a sentence counts as a copy


LAYOUT_REASON = "câu tả bố cục"
WRONG_ANCHOR_REASON = "tả sai biểu đồ"
CARD_COPY_REASON = "chép thẻ mẫu"


def copies_chart_card(text: str, cards: list[ChartCard]) -> bool:
    """The text overlaps (Jaccard >= CARD_COPY on content words) with the title, an analysis sentence or the
    "so what" line of a chart card."""
    return any(hypothesis_overlap(text, line) >= CARD_COPY for card in cards for line in card.texts())


def _without_layout(text: str, dropped: int, notes: list[str], drops: list[dict[str, str]] | None = None,
                    part: str = "") -> tuple[str, int]:
    """`text` without the sentences about layout, the dropped count raised and a note for each (T56i)."""
    kept = []
    for sentence in split_sentences(text):
        if LAYOUT.search(sentence):
            dropped += 1
            notes.append(f"Bỏ câu tả bố cục: {sentence}")
            record_drop(drops, part, LAYOUT_REASON, sentence)
        else:
            kept.append(sentence)
    return " ".join(kept), dropped


def _check_parts_v3(output: InsightOutputV2, facts: Facts, question: str, context: LeakContext | None,
                    vocab: ChartVocab, cards: list[ChartCard],
                    drops: list[dict[str, str]] | None = None) -> tuple[dict[str, Any], int, dict[str, int], list[str]]:
    """V2's filter plus the V3 rules on the findings: wrong-way chart description and copies are dropped.
    Returns parts, dropped, anchor counts (written, kept, anchored, wrong) and the notes."""
    # V2 filter for the caveat and the hypothesis; the findings are redone below sentence by sentence.
    base, dropped = _check_parts(output.model_copy(update={"phat_hien": []}), facts, question, context,
                              drops)
    stats = {"written": 0, "kept": 0, "eligible": 0, "anchored": 0, "wrong": 0}
    eligible = vocab.kind not in ANCHORLESS
    notes: list[str] = []
    if not eligible:
        base["ket_luan"], dropped = _without_layout(base["ket_luan"], dropped, notes, drops, "ket_luan")
        base["luu_y"], dropped = _without_layout(base["luu_y"], dropped, notes, drops, "luu_y")
        if LAYOUT.search(base["gia_thuyet"]):
            notes.append(f"Bỏ câu tả bố cục: {base['gia_thuyet']}")
            record_drop(drops, "gia_thuyet", LAYOUT_REASON, base["gia_thuyet"])
            base["gia_thuyet"], dropped = "", dropped + 1
    findings = []
    for item in output.phat_hien:
        kept = []
        for sentence in split_sentences(item):
            stats["written"] += 1
            if not eligible and LAYOUT.search(sentence):
                dropped += 1
                notes.append(f"Bỏ câu tả bố cục: {sentence}")
                record_drop(drops, "phat_hien", LAYOUT_REASON, sentence)
            elif wrong_anchor(sentence, facts):
                stats["wrong"] += 1
                dropped += 1
                record_drop(drops, "phat_hien", WRONG_ANCHOR_REASON, sentence)
            elif problem := sentence_problem(sentence, facts, question, context):
                dropped += 1
                record_drop(drops, "phat_hien", problem, sentence)
            elif copies_chart_card(sentence, cards):
                dropped += 1
                record_drop(drops, "phat_hien", CARD_COPY_REASON, sentence)
            else:
                kept.append(sentence)
                stats["kept"] += 1
                stats["eligible"] += eligible
                if not eligible:
                    continue
                if anchored(sentence, vocab):
                    stats["anchored"] += 1
                else:
                    notes.append(f"Phát hiện không nhắc yếu tố hình: {sentence}")
        if kept:
            findings.append(" ".join(kept))
    if base["gia_thuyet"] and copies_chart_card(base["gia_thuyet"], cards):
        record_drop(drops, "gia_thuyet", CARD_COPY_REASON, base["gia_thuyet"])
        base["gia_thuyet"], dropped = "", dropped + 1
    base["phat_hien"] = findings
    return base, dropped, stats, notes


def _conclusion_problem_v3(text: str, facts: Facts, question: str, context: LeakContext | None,
                           cards: list[ChartCard]) -> str:
    problem = conclusion_problem(text, facts, question, context)
    if problem:
        return problem
    if wrong_anchor(text, facts):
        return ("Kết luận tả sai biểu đồ: chỉ nói 'cao nhất', 'thấp nhất', 'đỉnh', 'đáy' về đúng mục nổi bật trong "
                "khối biểu đồ. Viết lại toàn bộ JSON.")
    if copies_chart_card(text, cards):
        return "Kết luận chép lại câu của thẻ mẫu. Viết lại toàn bộ JSON bằng lời của dữ kiện hiện tại."
    return ""


def write_insight_v3(llm: LLMClient, question: str, facts: Facts, schema: SchemaContext, names: str = "",
                     methods: list[KnowledgeItem] | None = None, cards: list[ChartCard] | None = None,
                     vocab: ChartVocab | None = None) -> Insight:
    """V2's one call and one rewrite, with the chart vocabulary and chart cards in the prompt and the V3 checks."""
    from viqa.insight_fallback import _listing, fallback_text_v3  # late import: that module needs this one's formatters

    cards = cards or []
    vocab = vocab or ChartVocab(NO_CHART, TABLE_ELEMENT, (TABLE_ELEMENT, "dòng"))
    meanings = column_meanings(schema)
    fallback_parts = fallback_text_v3(facts, facts.shape, vocab, meanings)
    fallback = compose_text(fallback_parts) or " ".join(facts.lines[:FALLBACK_FACTS])
    guide = "\n".join(f"- {item.prompt_line()}" for item in methods or []) or "- (không có)"
    vocabulary = schema_vocabulary(schema)
    context = leak_context(facts, schema, question)
    names = ", ".join(  # an identifier is no display name (T56i): the aggregate over its source column, else words
        (alias_words(facts.sql, part, meanings) or _PLAIN) if is_identifier(part, facts.columns) else part
        for part in resolve_names(facts, schema, names).split(", "))
    system = prompts.render("insight_v3", facts=with_currency(keyed_facts(facts, names), schema.currency),
                            tables=_tables(schema), methods=guide, vocab=vocab.block(), cards=chart_cards_block(cards))
    facts = with_name_numbers(facts, names)  # T70: a number inside a display name is not a stray number
    messages = [{"role": "system", "content": system}, {"role": "user", "content": question}]

    def made(text: str, source: str, questions: list[str], usage: Any, parts: dict[str, Any], dropped: int = 0,
             stats: dict[str, int] | None = None, notes: list[str] | None = None, reason: str = "",
             lost: list[dict[str, str]] | None = None) -> Insight:
        return Insight(text, source, questions, usage, None, parts, dropped, vocab.kind, notes or [], stats or {},
                       reason, lost or [])

    try:
        output, usage = llm.complete(messages, InsightOutputV2)
    except LLMError as error:
        result = made(fallback, "facts", [], error.usage, fallback_parts, reason="llm_error")
        result.warning = f"Không viết được nhận xét: {error}"
        return result
    questions = _clean_questions(
        [item.strip() for item in output.next_questions if item.strip()][:MAX_NEXT_QUESTIONS], context)
    drops: list[dict[str, str]] = []
    parts, dropped, stats, notes = _check_parts_v3(output, facts, question, context, vocab, cards, drops)
    parts, questions, dropped = _settle(parts, output.gia_thuyet, questions, vocabulary, cards, dropped, drops)
    source = "llm"
    problem = _conclusion_problem_v3(parts["ket_luan"], facts, question, context, cards)
    if problem:
        messages = [*messages, {"role": "assistant", "content": output.model_dump_json()},
                    {"role": "user", "content": problem}]
        try:
            second, extra = llm.complete(messages, InsightOutputV2)
        except LLMError as error:
            usage.add(error.usage)
            result = made(fallback, "facts", questions, usage, fallback_parts, reason="llm_error")
            result.warning = f"Không viết lại được nhận xét: {error}"
            return result
        usage.add(extra)
        questions = _clean_questions(
            [item.strip() for item in second.next_questions if item.strip()][:MAX_NEXT_QUESTIONS], context) or questions
        drops = []
        parts, dropped, stats, notes = _check_parts_v3(second, facts, question, context, vocab, cards, drops)
        parts, questions, dropped = _settle(parts, second.gia_thuyet, questions, vocabulary, cards, dropped, drops)
        source = "llm_retry"
        last = _conclusion_problem_v3(parts["ket_luan"], facts, question, context, cards)
        if last and fallback_reason(last) == "list_incomplete" and (listing := _listing(facts)):
            # T56h: only the list is short: keep what the model wrote and put the full list in front of it
            parts = {**parts, "ket_luan": f"{listing} {parts['ket_luan']}".strip()}
            parts, repeats = drop_repeated_findings(parts, drops)
            return made(compose_text(parts), "llm_list", questions, usage, parts, dropped, stats, [*notes, *repeats],
                        lost=drops)
        if last:
            drops = []
            record_drop(drops, "ket_luan", last, parts["ket_luan"])
            return made(fallback, "facts", questions, usage, fallback_parts, 0, stats, reason=fallback_reason(last),
                        lost=drops)
    parts, repeats = drop_repeated_findings(parts, drops)
    return made(compose_text(parts), source, questions, usage, parts, dropped, stats, [*notes, *repeats], lost=drops)
