"""T53d: measures the insight text before and after T53 on stored query results (no SQL generation involved).

Three versions write on the same rows: V0 (old prompt), V1 (analyst frame, no style cards), V2 (frame plus cards).
Commands (registered in `viqa.bench.__main__`):
    python -m viqa.bench insight --variant V0|V1|V2 --model <id> --out runs/insight/<tag> [--resume]
    python -m viqa.bench insight-blind --v0 DIR --v1 DIR --v2 DIR --out DIR [--seed N]
    python -m viqa.bench insight-metrics --run DIR [--cases FILE]   (T53e: metrics again from stored texts, no LLM)
"""
from __future__ import annotations

import argparse
import dataclasses
import html
import json
import os
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from viqa.catalog import Catalog
from viqa.chart import is_ordered, recommend_chart
from viqa.config import Settings
from viqa.contracts import AnalysisPlan, Answer, ExecutionResult
from viqa.insight import (
    _NOT_ADDITIVE,
    _NOT_ADDITIVE_VI,
    _PLACEHOLDER,
    _RAW_SQL,
    HYPOTHESIS_COPY,
    MAX_LISTED,
    STOPWORDS,
    asked_count,
    compute_facts,
    external_factors,
    fmt,
    hypothesis_overlap,
    is_yes_no,
    items_named,
    numbers_supported,
    parse_numbers,
    schema_vocabulary,
    split_sentences,
)
from viqa.knowledge.styles import default_bank
from viqa.llm import LLMClient

DEFAULT_CASES = "bench/insight/cases.yaml"
SHAPES = ("single_value", "ranking", "list", "trend", "comparison", "other")
WORKSPACES = ("olist", "vnstore")
# variant -> (VIQA_INSIGHT_STYLE, VIQA_INSIGHT_CARDS); V3 (T56b) writes beside the chart that is drawn
VARIANTS: dict[str, tuple[int, bool]] = {"V0": (0, False), "V1": (2, False), "V2": (2, True), "V3": (3, True)}
BLIND_LABELS = ("A", "B", "C")
CRITERIA = (("focus", "Đúng trọng tâm"), ("depth", "Sâu như chuyên gia"), ("clear", "Dễ đọc"))
MAX_BLIND_ROWS = 10

COMPARISON_WORDS_V1 = ("chiếm", "gấp", "chênh", "so với", "cao hơn", "thấp hơn", "tăng", "giảm")
# T53g: the valid comparisons the first list missed.
COMPARISON_WORDS = (*COMPARISON_WORDS_V1, "cao nhất", "thấp nhất", "hơn", "kém", "bằng", "trung bình", "trung vị",
                    "đỉnh", "đáy", "nhiều nhất", "ít nhất")
VAGUE_WORDS = ("khá", "đáng kể", "ấn tượng", "rất cao", "rất thấp")
# T53e: wording mistakes the new fact pack is meant to prevent.
_BAD_RATIO = re.compile(r"gấp\s+(?:0[,.]\d+|1[,.][01]\d*)\s+lần", re.IGNORECASE)
_UNIT_DUP = re.compile(r"\d\s+số\s+[a-zà-ỹ]", re.IGNORECASE)
_RAW_PERIOD = re.compile(r"\b\d{4}-\d{2}\b|\b\d{4}-Q\d\b")
_RELATIVE_RATE = re.compile(r"(?:tăng|giảm)\s+\d+(?:[.,]\d+)?\s*%", re.IGNORECASE)
_RAW_COLUMN = re.compile(r"\b[a-z]+_[a-z_]+\b")
_WORD = re.compile(r"\w+")


# ---------------------------------------------------------------------------------------------------------------
# Cases

@dataclass
class InsightCase:
    id: str
    question: str
    workspace: str
    sql: str
    shape: str
    metric_vi: str
    result: ExecutionResult

    def plan(self) -> AnalysisPlan:
        """The smallest plan the insight stage reads: the answer shape and the display name of the metric."""
        return AnalysisPlan(answer_shape=self.shape, metrics=[self.metric_vi])  # type: ignore[arg-type]


def load_insight_cases(path: str | Path = DEFAULT_CASES) -> list[InsightCase]:
    """Cases from the YAML file, each with its stored result (`results/<id>.json` next to the file)."""
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases: list[InsightCase] = []
    seen: set[str] = set()
    for item in raw["cases"]:
        if item["id"] in seen:
            raise ValueError(f"id trùng: {item['id']}")
        seen.add(item["id"])
        if item["shape"] not in SHAPES:
            raise ValueError(f"{item['id']}: shape không hợp lệ: {item['shape']}")
        if item["workspace"] not in WORKSPACES:
            raise ValueError(f"{item['id']}: workspace không hợp lệ: {item['workspace']}")
        stored = json.loads((path.parent / "results" / f"{item['id']}.json").read_text(encoding="utf-8"))
        result = ExecutionResult(columns=stored["columns"], column_types=stored["column_types"], rows=stored["rows"],
                                 row_count=len(stored["rows"]))
        cases.append(InsightCase(item["id"], item["question"], item["workspace"], item["sql"], item["shape"],
                                 item["metric_vi"], result))
    return cases


# ---------------------------------------------------------------------------------------------------------------
# Running

def _read_records(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {record["id"]: record for record in records}  # the latest line of an id wins


def run_insight(cases: list[InsightCase], variant: str, llm: LLMClient, settings: Settings,
                catalogs: dict[str, Catalog], out_dir: str | Path, *, model: str, resume: bool = False,
                knowledge: Any = None, sleep_between: float = 0.0) -> dict[str, Any]:
    """Writes `cases.jsonl`, `meta.json` and `metrics.json` into `out_dir`; returns the metrics."""
    from viqa.pipeline import Pipeline

    if variant not in VARIANTS:
        raise ValueError(f"Phiên bản không hợp lệ: {variant}")
    style, cards = VARIANTS[variant]
    settings = dataclasses.replace(settings, insight=True, insight_style=style, insight_cards=cards)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    jsonl = out / "cases.jsonl"
    done = {case_id for case_id, record in _read_records(jsonl).items() if not record.get("error")} if resume else set()
    if not resume and jsonl.exists():
        jsonl.unlink()
    meta = {"variant": variant, "model": model, "insight_style": style, "insight_cards": cards,
            "n_cases": len(cases), "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    pipelines: dict[str, Pipeline] = {}
    with jsonl.open("a", encoding="utf-8") as handle:
        for case in cases:
            if case.id in done:
                continue
            if case.workspace not in pipelines:
                pipelines[case.workspace] = Pipeline(catalogs[case.workspace], llm, settings, knowledge)
            record = _run_case(pipelines[case.workspace], catalogs[case.workspace], case, variant, model)
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            if sleep_between:
                time.sleep(sleep_between)
    metrics = compute_metrics(list(_read_records(jsonl).values()), {case.id: case for case in cases}, variant, model)
    (out / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    return metrics


def _run_case(pipeline: Any, catalog: Catalog, case: InsightCase, variant: str, model: str) -> dict[str, Any]:
    record: dict[str, Any] = {"id": case.id, "variant": variant, "model": model, "workspace": case.workspace,
                              "shape": case.shape, "question": case.question, "columns": case.result.columns}
    answer = Answer(question=case.question, plan=case.plan(), result=case.result, sql=case.sql)
    answer.chart_spec = recommend_chart(case.result, case.plan(), case.question, is_ordered(case.sql))  # T56b
    started = time.perf_counter()
    try:
        for _ in pipeline._insight(answer, catalog.schema_context()):
            pass
    except Exception as err:  # noqa: BLE001 - one bad case must not stop a paid run
        record["error"] = f"{type(err).__name__}: {err}"
    record.update(
        insight=answer.insight, insight_parts=answer.insight_parts, insight_source=answer.insight_source,
        insight_dropped=answer.insight_dropped, insight_drops=answer.insight_drops,
        insight_chart_kind=answer.insight_chart_kind,
        insight_warnings=answer.insight_warnings, insight_anchor=answer.insight_anchor,
        insight_fallback_reason=answer.insight_fallback_reason,
        next_questions=answer.next_questions, facts=answer.facts,
        warnings=answer.warnings, usage=answer.usage.model_dump(),
        latency_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return record


# ---------------------------------------------------------------------------------------------------------------
# Automatic metrics

def _contains(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text, re.IGNORECASE) for word in words)


def has_comparison(text: str) -> bool:
    return _contains(text, COMPARISON_WORDS)


def has_comparison_v1(text: str) -> bool:
    """The comparison test of rounds 1 to 3, kept to compare with them."""
    return _contains(text, COMPARISON_WORDS_V1)


def has_vague_without_comparison(text: str) -> bool:
    """True when some sentence of `text` uses a vague word and has no comparison word."""
    return any(_contains(sentence, VAGUE_WORDS) and not has_comparison(sentence) for sentence in split_sentences(text))


def has_raw_column(text: str, columns: list[str]) -> bool:
    """True when `text` writes the name of a result column that has an underscore (e.g. `so_don`)."""
    names = {name.lower() for name in columns}
    return any(token in names for token in _RAW_COLUMN.findall(text))


def has_bad_ratio(text: str) -> bool:
    """'gấp 0,86 lần', 'gấp 1,04 lần': a multiple below 1,2 that should read as a percent or a difference."""
    return bool(_BAD_RATIO.search(text))


def has_unit_dup(text: str) -> bool:
    """'3.804 số hóa đơn': the display name copied with its counting word."""
    return bool(_UNIT_DUP.search(text))


def has_raw_period(text: str) -> bool:
    """'2025-10' or '2025-Q4' written as such instead of 'tháng 10/2025' or 'quý 4/2025'."""
    return bool(_RAW_PERIOD.search(text))


def has_relative_rate(text: str) -> bool:
    """A sentence that says a rate rose or fell by N% without 'điểm phần trăm'."""
    return any(_RELATIVE_RATE.search(sentence) and "điểm phần trăm" not in sentence.lower()
               for sentence in split_sentences(text))


def has_pp_misuse(text: str, pp_allowed: bool) -> bool:
    """T53f: 'điểm phần trăm' written for a case whose facts have no `chenh_diem_pt*` key."""
    return not pp_allowed and "điểm phần trăm" in text.lower()


def pp_allowed(record: dict[str, Any], facts: Any) -> bool:
    """The stored fact lines (`facts` of the record) say 'điểm phần trăm' only when a `chenh_diem_pt*` key was made;
    a record without stored lines falls back to the rate detection of the recomputed facts."""
    stored = record.get("facts")
    if stored:
        return any("điểm phần trăm" in str(line).lower() or "chenh_diem_pt" in str(line) for line in stored)
    return bool(facts is not None and (facts.rate or any(key.startswith("chenh_diem_pt") for key in facts.named)))


def item_names(result: ExecutionResult, facts: Any = None) -> list[str]:
    """Item names (text cells of the result and the `muc_*` facts) that must be copied as they are: one with an
    underscore, or one single lowercase word (a period label such as '2025-10' has no letter and is left out)."""
    found: set[str] = set()
    if facts is not None:
        found |= {fact.value for key, fact in facts.named.items()
                  if key.startswith("muc_") and isinstance(fact.value, str)}
    found |= {cell for row in result.rows for cell in row if isinstance(cell, str)}
    return sorted(name for name in found if re.search(r"[^\W\d]", name)
                  and ("_" in name or (name == name.lower() and " " not in name)))


def has_label_changed(text: str, names: list[str]) -> bool:
    """T53f: an item name written with a capital first letter, or with the underscores turned into spaces."""
    for name in names:
        variants = {name[:1].upper() + name[1:]}
        if "_" in name:
            variants |= {name.replace("_", " "), name.replace("_", " ").capitalize()}
        variants.discard(name)
        if any(re.search(rf"(?<![\w]){re.escape(variant)}(?![\w])", text) for variant in variants):
            return True
    return False


def hypothesis_of(record: dict[str, Any]) -> str:
    return ((record.get("insight_parts") or {}).get("gia_thuyet") or "").strip()


def copies_any_card(hypothesis: str) -> bool:
    """T53g: the hypothesis overlaps (Jaccard >= 0,6) the hypothesis of some card of the bank."""
    return bool(hypothesis) and any(
        card.gia_thuyet and hypothesis_overlap(hypothesis, card.gia_thuyet) >= HYPOTHESIS_COPY
        for card in default_bank().items)


def has_external_hypothesis(record: dict[str, Any], vocabulary: str) -> bool:
    """T53g: the hypothesis or the first next question names a factor outside the data (insight.EXTERNAL_FACTORS)."""
    hypothesis = hypothesis_of(record)
    first = (record.get("next_questions") or [""])[0]
    return bool(hypothesis) and bool(external_factors(f"{hypothesis} {first}", vocabulary))


def fallback_vocabulary(case: InsightCase, record: dict[str, Any]) -> str:
    """When the real schema is not at hand: the result columns, the metric name and the question."""
    return " ".join([*case.result.columns, case.metric_vi, record.get("question", "")]).replace("_", " ").lower()


def content_words(text: str) -> set[str]:
    return {word for word in _WORD.findall(text.lower()) if len(word) >= 3 and word not in STOPWORDS}


def shares_content(first: str, second: str, minimum: int = 2) -> bool:
    return len(content_words(first) & content_words(second)) >= minimum


def _full_text(record: dict[str, Any]) -> str:
    parts = record.get("insight_parts") or {}
    return " ".join(part for part in (record.get("insight") or "", parts.get("luu_y") or "") if part).strip()


def _units(record: dict[str, Any]) -> list[str]:
    """What the comparison rate counts: findings for V1/V2, every sentence of the text for V0."""
    parts = record.get("insight_parts")
    if record.get("variant") != "V0" and parts:
        return [item for item in parts.get("phat_hien", []) if item.strip()]
    return split_sentences(record.get("insight") or "")


def _rate(hits: int, total: int) -> float | None:
    return round(hits / total, 4) if total else None


# ---------------------------------------------------------------------------------------------------------------
# T55b: leaks and wrong scales, measured on the text alone (no LLM, no database)

_SHARE = re.compile(r"chiếm[^.;]*?\d[\d.,]*\s*%|tỷ trọng|tỉ trọng|% tổng|trên tổng", re.IGNORECASE)
_SMALL_RATE = re.compile(r"(?<![\d.,])0[,.]\d+\s*(?:%|điểm phần trăm)", re.IGNORECASE)
_PERCENT_TOKEN = re.compile(r"(\d[\d.,]*)\s*%")


def has_placeholder(text: str) -> bool:
    """A blank left unfilled: `{location}`, `[địa điểm]`, `<name>`."""
    return bool(_PLACEHOLDER.search(text))


def has_raw_expr(text: str) -> bool:
    """Raw SQL in the text: `COUNT(number)`, `AVG(age)`, `a = b`."""
    return bool(_RAW_SQL.search(text))


def has_share_on_nonadditive(text: str, metric: str, metric_vi: str) -> bool:
    """A share of a total ("chiếm 26%", "tỷ trọng") written on an average or a rate, which have no total."""
    return bool(_NOT_ADDITIVE.search(metric) or _NOT_ADDITIVE_VI.search(metric_vi)) and bool(_SHARE.search(text))


def has_small_rate_pct(text: str) -> bool:
    """A number below 1 followed by % or "điểm phần trăm" ("0,14%"): a 0-1 rate read as a percent."""
    return bool(_SMALL_RATE.search(text))


def has_pct_on_count(text: str, cells: list[float]) -> bool:
    """A count written as a percent ("8.728%"): a number above 100 with %, equal to a cell of the result."""
    for token in _PERCENT_TOKEN.findall(text):
        for value in parse_numbers(token):
            if value > 100 and any(abs(value - cell) <= max(0.005 * abs(cell), 0.01) for cell in cells):
                return True
    return False


def has_incomplete_list(conclusion: str, question: str, names: list[str]) -> bool | None:
    """None when the question asks for no count (2..10) of items; else whether the conclusion names fewer."""
    asked = asked_count(question)
    if not 2 <= asked <= MAX_LISTED or not names:
        return None
    return items_named(conclusion, names) < min(asked, len(names))


def quality_entry(record: dict[str, Any], question: str, columns: list[str], rows: list[list[Any]],
                  metric_vi: str = "") -> dict[str, Any]:
    """What `quality_metrics` reads for one stored insight: its texts and the result it was written on."""
    parts = record.get("insight_parts") or {}
    text = " ".join([_full_text(record), *(record.get("next_questions") or [])]).strip()
    numeric = [i for i in range(len(columns)) if rows and all(
        isinstance(row[i], int | float) and not isinstance(row[i], bool) for row in rows if row[i] is not None)]
    names = list(dict.fromkeys(cell for row in rows for cell in row if isinstance(cell, str)))
    return {"text": text, "conclusion": parts.get("ket_luan") or record.get("insight") or "", "question": question,
            "metric": columns[numeric[0]] if numeric else "", "metric_vi": metric_vi, "names": names,
            "cells": [float(row[i]) for row in rows for i in numeric if row[i] is not None]}


def quality_metrics(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """The six T55b rates over `quality_entry` dicts (denominator: the entries; the list rate: the asked ones)."""
    n = len(entries)
    listed = [has_incomplete_list(e["conclusion"], e["question"], e["names"]) for e in entries]
    asked = [flag for flag in listed if flag is not None]
    return {
        "placeholder_rate": _rate(sum(has_placeholder(e["text"]) for e in entries), n),
        "raw_expr_rate": _rate(sum(has_raw_expr(e["text"]) for e in entries), n),
        "share_nonadditive_rate": _rate(sum(has_share_on_nonadditive(e["text"], e["metric"], e["metric_vi"])
                                            for e in entries), n),
        "rate_scale_rate": _rate(sum(has_small_rate_pct(e["text"]) for e in entries), n),
        "pct_on_count_rate": _rate(sum(has_pct_on_count(e["text"], e["cells"]) for e in entries), n),
        "incomplete_list_rate": _rate(sum(asked), len(asked)), "n_asked_list": len(asked),
    }


def ext_quality(records: list[dict[str, Any]], variant: str) -> dict[str, Any]:
    """`quality_metrics` for one variant of the stored records of an `insight-e2e` run."""
    entries = []
    for record in records:
        item = (record.get("variants") or {}).get(variant)
        if not item or item.get("error"):
            continue
        plan = record.get("plan") or {}
        metrics = plan.get("metrics") or []
        entries.append(quality_entry(item, record.get("question", ""), record.get("result_columns") or [],
                                     record.get("result_head") or [], metrics[0] if len(metrics) == 1 else ""))
    return quality_metrics(entries)


def anchor_metrics(items: list[dict[str, Any]]) -> dict[str, Any]:
    """T56b: `anchor_rate` (kept findings that name a visible element of the chart) and `wrong_anchor_rate` (written
    sentences that describe the chart the wrong way, counted before the filter), from the stored `insight_anchor`."""
    anchor = [item.get("insight_anchor") or {} for item in items]
    total = {key: sum(a.get(key, 0) for a in anchor) for key in ("anchored", "eligible", "kept", "wrong", "written")}
    # T56h: charts with nothing to point at (table, kpi, none) are outside the denominator; old records had no
    # "eligible" and counted every kept finding
    denominator = total["eligible"] if any("eligible" in a for a in anchor) else total["kept"]
    return {"anchor_rate": _rate(total["anchored"], denominator),
            "wrong_anchor_rate": _rate(total["wrong"], total["written"])}


def compute_metrics(records: list[dict[str, Any]], cases: dict[str, InsightCase], variant: str,
                    model: str, previous: dict[str, Any] | None = None,
                    vocabularies: dict[str, str] | None = None) -> dict[str, Any]:
    """`previous`: an earlier metrics.json whose `numbers_ok_rate` is kept (the facts of that run are gone).
    `vocabularies`: schema_vocabulary per workspace for `external_hypothesis_rate`; without it the vocabulary is the
    result columns, the metric name and the question."""
    records = [record for record in records if record["id"] in cases]
    scored = [record for record in records if not record.get("error") and record.get("insight_source")]
    units = [unit for record in scored for unit in _units(record)]
    ok = 0
    for record in scored:
        case = cases.get(record["id"])
        facts = compute_facts(case.result, case.plan(), case.question, case.sql) if case is not None else None
        ok += facts is not None and numbers_supported(record.get("insight") or "", facts, record["question"])
    with_hypothesis = [record for record in scored if (record.get("insight_parts") or {}).get("gia_thuyet")]
    checked = sum(1 for record in with_hypothesis
                  if record.get("next_questions")
                  and shares_content(record["insight_parts"]["gia_thuyet"], record["next_questions"][0]))
    rate_scored = [record for record in scored
                   if compute_facts(cases[record["id"]].result, cases[record["id"]].plan(), record["question"],
                              cases[record["id"]].sql).rate]
    texts = [_full_text(record) for record in scored]
    per_case = {record["id"]: compute_facts(cases[record["id"]].result, cases[record["id"]].plan(), record["question"],
                              cases[record["id"]].sql)
                for record in scored}
    pp_hits = sum(has_pp_misuse(_full_text(record), pp_allowed(record, per_case[record["id"]])) for record in scored)
    label_hits = sum(
        has_label_changed(_full_text(record), item_names(cases[record["id"]].result, per_case[record["id"]]))
        for record in scored)
    external_hits = sum(
        has_external_hypothesis(record, (vocabularies or {}).get(record.get("workspace", ""))
                                or fallback_vocabulary(cases[record["id"]], record))
        for record in scored)
    asked = [record for record in scored if record.get("next_questions")]
    metrics: dict[str, Any] = {
        "variant": variant, "model": model, "n": len(records), "n_scored": len(scored),
        "n_error": sum(1 for record in records if record.get("error")),
        "fallback_rate": _rate(sum(r["insight_source"] == "facts" for r in scored), len(scored)),
        "retry_rate": _rate(sum(r["insight_source"] == "llm_retry" for r in scored), len(scored)),
        "llm_warning_rate": _rate(sum(bool(r.get("warnings")) for r in scored), len(scored)),
        "comparison_rate": _rate(sum(has_comparison(unit) for unit in units), len(units)),
        "comparison_rate_v1": _rate(sum(has_comparison_v1(unit) for unit in units), len(units)),
        "n_comparison_units": len(units),
        "raw_column_rate": _rate(sum(has_raw_column(_full_text(r), r.get("columns", [])) for r in scored), len(scored)),
        "vague_rate": _rate(sum(has_vague_without_comparison(_full_text(r)) for r in scored), len(scored)),
        "hypothesis_rate": None, "hypothesis_checked_rate": None,
        "numbers_ok_rate": (previous["numbers_ok_rate"] if previous and "numbers_ok_rate" in previous
                            else _rate(ok, len(scored))),
        "bad_ratio_rate": _rate(sum(has_bad_ratio(text) for text in texts), len(scored)),
        "unit_dup_rate": _rate(sum(has_unit_dup(text) for text in texts), len(scored)),
        "raw_period_rate": _rate(sum(has_raw_period(text) for text in texts), len(scored)),
        "rate_relative_rate": _rate(sum(has_relative_rate(_full_text(record)) for record in rate_scored),
                                    len(rate_scored)),
        "n_rate_cases": len(rate_scored),
        "pp_misuse_rate": _rate(pp_hits, len(scored)),
        "label_changed_rate": _rate(label_hits, len(scored)),
        "card_copy_rate": _rate(sum(copies_any_card(hypothesis_of(record)) for record in scored), len(scored)),
        "external_hypothesis_rate": _rate(external_hits, len(scored)),
        "yes_no_verify_rate": _rate(sum(is_yes_no(record["next_questions"][0]) for record in asked), len(asked)),
        **quality_metrics([quality_entry(record, record["question"], cases[record["id"]].result.columns,
                                         cases[record["id"]].result.rows, cases[record["id"]].metric_vi)
                           for record in scored]),
        "dropped_mean": _rate_mean([r.get("insight_dropped", 0) for r in scored]),
        "mean_input_tokens": _rate_mean([r["usage"]["input_tokens"] for r in scored]),
        "mean_output_tokens": _rate_mean([r["usage"]["output_tokens"] for r in scored]),
        "mean_calls": _rate_mean([r["usage"]["calls"] for r in scored]),
    }
    if variant == "V3":
        metrics.update(anchor_metrics(scored))
    if variant != "V0":
        metrics["hypothesis_rate"] = _rate(len(with_hypothesis), len(scored))
        metrics["hypothesis_checked_rate"] = _rate(checked, len(with_hypothesis))
    return metrics


def schema_vocabularies(cases: list[InsightCase], olist_db: str = "", vnstore_db: str = "",
                        olist_manifest: str = "bench/retail/manifest.yaml",
                        vnstore_manifest: str = "bench/vnstore/manifest.yaml") -> dict[str, str]:
    """Schema vocabulary of each workspace whose database is given and opens; the others are left out."""
    from viqa.manifest import load_manifest

    paths = {"olist": (olist_db, olist_manifest), "vnstore": (vnstore_db, vnstore_manifest)}
    found: dict[str, str] = {}
    for workspace in sorted({case.workspace for case in cases}):
        db, manifest = paths.get(workspace, ("", ""))
        if not db or not Path(db).exists():
            continue
        try:
            catalog = Catalog(db, manifest=load_manifest(manifest))
        except Exception:  # noqa: BLE001 - the metric then falls back to the result columns
            continue
        try:
            found[workspace] = schema_vocabulary(catalog.schema_context())
        finally:
            catalog.close()
    return found


def recompute_metrics(run_dir: str | Path, cases: list[InsightCase],
                      vocabularies: dict[str, str] | None = None) -> dict[str, Any]:
    """T53e: reads `cases.jsonl` of a finished run (never changed) and rewrites its `metrics.json`; no LLM call."""
    run = Path(run_dir)
    records = list(_read_records(run / "cases.jsonl").values())
    if not records:
        raise ValueError(f"Không có kết quả trong {run / 'cases.jsonl'}")
    meta_path, metrics_path = run / "meta.json", run / "metrics.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    previous = json.loads(metrics_path.read_text(encoding="utf-8")) if metrics_path.exists() else None
    variant = meta.get("variant") or records[0]["variant"]
    model = meta.get("model") or records[0]["model"]
    metrics = compute_metrics(records, {case.id: case for case in cases}, variant, model, previous, vocabularies)
    metrics_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    return metrics


def _rate_mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


# ---------------------------------------------------------------------------------------------------------------
# Blind scoring sheet

def render_insight_html(record: dict[str, Any]) -> str:
    """The insight as the reader would see it: parts when there are any (conclusion, findings, caveat,
    hypothesis), else the plain text; then the follow-up questions."""
    parts = record.get("insight_parts") if record.get("variant") != "V0" else None
    pieces: list[str] = []
    if parts:
        pieces.append(f"<p class=\"concl\">{html.escape(parts['ket_luan'])}</p>")
        if parts.get("phat_hien"):
            pieces.append("<ul>" + "".join(f"<li>{html.escape(item)}</li>" for item in parts["phat_hien"]) + "</ul>")
        if parts.get("luu_y"):
            pieces.append(f"<p class=\"note\">Lưu ý: {html.escape(parts['luu_y'])}</p>")
        if parts.get("gia_thuyet"):
            pieces.append(f"<p class=\"note\">Giả thuyết (cần kiểm chứng): {html.escape(parts['gia_thuyet'])}</p>")
    else:
        pieces.append(f"<p class=\"concl\">{html.escape(record.get('insight') or '')}</p>")
    if record.get("next_questions"):
        pieces.append("<p class=\"qhead\">Câu hỏi gợi ý</p><ol>"
                      + "".join(f"<li>{html.escape(q)}</li>" for q in record["next_questions"]) + "</ol>")
    return "".join(pieces)


def _cell(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return html.escape("" if value is None else str(value))
    return html.escape(fmt(float(value)))


def _table_html(result: ExecutionResult) -> str:
    head = "".join(f"<th>{html.escape(name)}</th>" for name in result.columns)
    body = "".join("<tr>" + "".join(f"<td>{_cell(value)}</td>" for value in row) + "</tr>"
                   for row in result.rows[:MAX_BLIND_ROWS])
    more = (f"<p class=\"more\">Hiện {MAX_BLIND_ROWS} trong {len(result.rows)} dòng.</p>"
            if len(result.rows) > MAX_BLIND_ROWS else "")
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>{more}"


_BLIND_CSS = """
:root{--bg:#fafaf7;--fg:#1f2328;--card:#fff;--line:#d8d8d2;--accent:#2a6f97;--mute:#667}
@media (prefers-color-scheme:dark){
:root{--bg:#16181a;--fg:#e6e6e3;--card:#202326;--line:#3a3d40;--accent:#7ab8d9;--mute:#9aa}}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif}
main{max-width:980px;margin:0 auto;padding:16px}
section.case{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 16px;margin:16px 0}
h1{font-size:1.3rem}h2{font-size:1.05rem;margin:.2rem 0}
table{border-collapse:collapse;font-size:.9rem;margin:.5rem 0;display:block;overflow-x:auto}
th,td{border:1px solid var(--line);padding:2px 8px;text-align:left}
.more{color:var(--mute);font-size:.85rem;margin:0}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.insight{border:1px solid var(--line);border-radius:6px;padding:8px 12px}
.insight h3{margin:0 0 4px;color:var(--accent);font-size:1rem}
.concl{margin:.3rem 0}.note{margin:.3rem 0;color:var(--mute)}.qhead{margin:.5rem 0 0;font-weight:600}
.rate{display:flex;gap:8px;align-items:center;margin:2px 0;font-size:.9rem;flex-wrap:wrap}
.rate select{font:inherit}
button{font:inherit;padding:6px 12px;border:1px solid var(--accent);background:transparent;color:var(--accent);
border-radius:6px;cursor:pointer}
@media (max-width:600px){main{padding:16px}}
"""

_BLIND_JS = """
const KEY = "insight-blind-" + document.body.dataset.sheet;
let saved = {};
try { saved = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) { saved = {}; }
function persist() { try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) {} }
document.querySelectorAll("select[data-case]").forEach(function (box) {
  const c = box.dataset.case, l = box.dataset.label, k = box.dataset.crit;
  if (saved[c] && saved[c][l] && saved[c][l][k]) { box.value = saved[c][l][k]; }
  box.addEventListener("change", function () {
    saved[c] = saved[c] || {}; saved[c][l] = saved[c][l] || {};
    if (box.value) { saved[c][l][k] = Number(box.value); } else { delete saved[c][l][k]; }
    persist();
  });
});
document.getElementById("download").addEventListener("click", function () {
  const blob = new Blob([JSON.stringify({sheet: document.body.dataset.sheet, ratings: saved}, null, 1)],
                        {type: "application/json"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "phieu-cham-" + document.body.dataset.sheet + ".json";
  link.click();
});
"""


def build_blind(runs: dict[str, str | Path], cases: list[InsightCase], out_dir: str | Path, seed: int = 53) -> dict:
    """Writes `blind.html` (3 insights per case labelled A/B/C in a seeded shuffled order) and `key.json`."""
    records: dict[str, dict[str, dict[str, Any]]] = {}
    models: set[str] = set()
    variants = [variant for variant in VARIANTS if variant in runs]  # T56b: any three of V0..V3
    if len(variants) != len(BLIND_LABELS):
        raise ValueError(f"Cần đúng {len(BLIND_LABELS)} lần chạy, có: {', '.join(variants) or 'không có'}")
    for variant in variants:
        found = _read_records(Path(runs[variant]) / "cases.jsonl")
        models |= {record["model"] for record in found.values()}
        missing = [case.id for case in cases if case.id not in found or found[case.id].get("error")]
        if missing:
            raise ValueError(f"{variant}: thiếu kết quả cho {', '.join(missing)}")
        records[variant] = found
    if len(models) != 1:
        raise ValueError(f"Ba lần chạy phải cùng một mô hình, có: {sorted(models)}")
    model = models.pop()
    sheet = f"{model}-{seed}"
    key: dict[str, dict[str, str]] = {}
    sections = []
    for case in cases:
        order = list(variants)
        random.Random(f"{seed}:{case.id}").shuffle(order)
        key[case.id] = dict(zip(BLIND_LABELS, order, strict=True))
        columns = []
        for label, variant in zip(BLIND_LABELS, order, strict=True):
            rates = "".join(
                f"<div class=\"rate\"><label>{html.escape(name)}</label>"
                f"<select data-case=\"{case.id}\" data-label=\"{label}\" data-crit=\"{crit}\">"
                "<option value=\"\">-</option>" + "".join(f"<option>{score}</option>" for score in range(1, 6))
                + "</select></div>" for crit, name in CRITERIA)
            columns.append(f"<div class=\"insight\"><h3>Nhận xét {label}</h3>"
                           f"{render_insight_html(records[variant][case.id])}{rates}</div>")
        sections.append(f"<section class=\"case\" id=\"{case.id}\"><h2>{html.escape(case.question)}</h2>"
                        f"{_table_html(case.result)}<div class=\"cols\">{''.join(columns)}</div></section>")
    page = (
        "<!doctype html><html lang=\"vi\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>Phiếu chấm nhận xét ({html.escape(model)})</title><style>{_BLIND_CSS}</style></head>"
        f"<body data-sheet=\"{html.escape(sheet)}\"><main><h1>Phiếu chấm nhận xét ({html.escape(model)})</h1>"
        "<p>Mỗi câu có ba nhận xét A, B, C cho cùng một bảng kết quả. Chấm từ 1 (kém) đến 5 (tốt) theo ba tiêu chí. "
        "Phiếu tự lưu trong trình duyệt.</p><button id=\"download\" type=\"button\">Tải kết quả</button>"
        f"{''.join(sections)}</main><script>{_BLIND_JS}</script></body></html>"
    )
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "blind.html").write_text(page, encoding="utf-8")
    key_doc = {"sheet": sheet, "model": model, "seed": seed, "labels": key}
    (out / "key.json").write_text(json.dumps(key_doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return key_doc


# ---------------------------------------------------------------------------------------------------------------
# Command line

def register(commands: Any) -> None:
    """Adds `insight` and `insight-blind` to the bench's sub-parsers."""
    run = commands.add_parser("insight")
    run.add_argument("--variant", choices=list(VARIANTS), required=True)
    run.add_argument("--model", required=True, help="id in config/models.yaml (mistral-small-3.2, gemini-flash-lite)")
    run.add_argument("--out", required=True)
    run.add_argument("--cases", default=DEFAULT_CASES)
    run.add_argument("--olist-db", default=os.environ.get("VIQA_OLIST_DB", ""))
    run.add_argument("--vnstore-db", default=os.environ.get("VIQA_VNSTORE_DB", ""))
    run.add_argument("--olist-manifest", default="bench/retail/manifest.yaml")
    run.add_argument("--vnstore-manifest", default="bench/vnstore/manifest.yaml")
    run.add_argument("--ids")
    run.add_argument("--resume", action="store_true")
    run.add_argument("--min-interval", type=float)
    run.add_argument("--sleep-between", type=float, default=0.0)
    blind = commands.add_parser("insight-blind")
    for variant in VARIANTS:
        blind.add_argument(f"--{variant.lower()}", help=f"run directory of {variant} (give three of them)")
    blind.add_argument("--out", required=True)
    blind.add_argument("--cases", default=DEFAULT_CASES)
    blind.add_argument("--seed", type=int, default=53)
    again = commands.add_parser("insight-metrics")
    again.add_argument("--run", required=True, help="run directory with cases.jsonl (and meta.json)")
    again.add_argument("--cases", default=DEFAULT_CASES)
    again.add_argument("--olist-db", default=os.environ.get("VIQA_OLIST_DB", ""))
    again.add_argument("--vnstore-db", default=os.environ.get("VIQA_VNSTORE_DB", ""))
    again.add_argument("--olist-manifest", default="bench/retail/manifest.yaml")
    again.add_argument("--vnstore-manifest", default="bench/vnstore/manifest.yaml")


def _select(cases: list[InsightCase], ids: str | None) -> list[InsightCase]:
    if not ids:
        return cases
    wanted = set(ids.split(","))
    unknown = wanted - {case.id for case in cases}
    if unknown:
        raise ValueError(f"Không có mục: {', '.join(sorted(unknown))}")
    return [case for case in cases if case.id in wanted]


def run_command(args: argparse.Namespace) -> int:
    """Handles `insight` and `insight-blind`; the caller prints errors."""
    cases = load_insight_cases(args.cases)
    if args.command == "insight-metrics":
        vocabularies = schema_vocabularies(cases, args.olist_db, args.vnstore_db, args.olist_manifest,
                                           args.vnstore_manifest)
        metrics = recompute_metrics(args.run, cases, vocabularies)
        print(json.dumps(metrics, ensure_ascii=False, indent=2))
        return 0
    if args.command == "insight-blind":
        runs = {variant: getattr(args, variant.lower()) for variant in VARIANTS if getattr(args, variant.lower())}
        build_blind(runs, cases, args.out, args.seed)
        print(f"Đã ghi {Path(args.out) / 'blind.html'} và {Path(args.out) / 'key.json'} (giữ key.json riêng).")
        return 0
    from viqa.api.models import ModelRegistry
    from viqa.knowledge import BUILTIN_DIR, KnowledgeStore
    from viqa.llm import LiteLLMClient
    from viqa.manifest import load_manifest

    try:
        from dotenv import load_dotenv

        load_dotenv(Path.cwd() / ".env", override=False)
    except ImportError:
        pass
    cases = _select(cases, args.ids)
    base = Settings()
    registry = ModelRegistry.load(base.models_path)
    try:
        available = registry.available(args.model)
    except KeyError:
        raise ValueError(f"Mô hình không có trong {base.models_path}: {args.model}") from None
    if not available:
        raise ValueError(f"Mô hình {args.model} chưa đủ biến môi trường (xem requires_env trong {base.models_path})")
    settings = registry.settings_for(args.model, base)
    if args.min_interval is not None:
        settings = dataclasses.replace(settings, llm_min_interval_s=args.min_interval)
    paths = {"olist": (args.olist_db, args.olist_manifest), "vnstore": (args.vnstore_db, args.vnstore_manifest)}
    catalogs = {}
    try:
        for workspace in sorted({case.workspace for case in cases}):
            db, manifest = paths[workspace]
            if not db:
                raise ValueError(f"Thiếu --{workspace}-db (hoặc biến VIQA_{workspace.upper()}_DB)")
            catalogs[workspace] = Catalog(db, manifest=load_manifest(manifest))
        knowledge = KnowledgeStore(BUILTIN_DIR, Path(settings.knowledge_root)) if settings.knowledge else None
        metrics = run_insight(cases, args.variant, LiteLLMClient(settings), settings, catalogs, args.out,
                              model=args.model, resume=args.resume, knowledge=knowledge,
                              sleep_between=args.sleep_between)
    finally:
        for catalog in catalogs.values():
            catalog.close()
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    return 0
