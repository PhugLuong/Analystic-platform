"""T54b: the expert-answer set (33 questions on 9 outside datasets) and the full-pipeline insight run.

Commands (registered in `viqa.bench.__main__`):
    python -m viqa.bench ext-build [--raw DIR] [--db-dir DIR] [--ext-dir bench/ext]
        (builds one DuckDB file per dataset the way an upload would; writes the manifests under bench/ext)
    python -m viqa.bench insight-e2e --cases bench/ext/cases.yaml --model <id> --variants V0,V2 --out DIR
        (per question: question -> plan -> SQL -> result once, then one insight per variant on that same result)
    python -m viqa.bench ext-rescore --run <cases.jsonl> --cases <cases.yaml> --db-dir <db> --out DIR
        (T57a: no LLM; re-runs the stored SQL and the gold SQL read-only and judges with `answer_match`)
    python -m viqa.bench ext-blind --run DIR --out DIR --seed 54
        (the sheet for the blind judge: the answers of two variants per question, A/B in a seeded order)
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import random
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from viqa.bench.answer_match import AnswerSpec, answer_match
from viqa.bench.compare import compare_results
from viqa.bench.insight_eval import VARIANTS, anchor_metrics, ext_quality
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import AnalysisPlan, Answer, ExecutionResult, Usage
from viqa.executor import execute
from viqa.insight import compute_facts, parse_numbers
from viqa.llm import LLMClient
from viqa.manifest import load_manifest
from viqa.workspaces import catalog_file, importer

DEFAULT_CASES = "bench/ext/cases.yaml"
DEFAULT_RAW = "../data/ext_bench/raw"
DEFAULT_DB_DIR = "../data/ext_bench/db"
MAX_HEAD = 30
SHAPES = ("single_value", "ranking", "list", "trend", "comparison", "other")
REQUIRED = ("id", "workspace", "shape", "question", "question_en", "reference_en", "goal_en", "gold_sql",
            "reference_check", "domain", "source")

# workspace -> source files, relative to the raw folder (the order is the table order)
WORKSPACE_FILES: dict[str, list[str]] = {
    "ext_flag43": ["insightbench/data/notebooks/csvs/flag-43.csv"],
    "ext_flag1": ["insightbench/data/notebooks/csvs/flag-1.csv"],
    "ext_flag28": ["insightbench/data/notebooks/csvs/flag-28.csv"],
    "ext_flag4": ["insightbench/data/notebooks/csvs/flag-4.csv"],
    "ext_dspp1": [f"daco_csv/kaggle__gsagar12__dspp1/{name}.csv"
                  for name in ("customer_cases", "customer_info", "customer_product", "product_info")],
    "ext_retention": ["daco_csv/kaggle__davinwijaya__customer-retention/data.csv"],
    "ext_restaurants": [f"daco_csv/kaggle__michau96__restaurant-business-rankings-2020/{name}.csv"
                        for name in ("Future50", "Independence100", "Top250")],
    "ext_smartphones": ["daco_csv/kaggle__pranav941__evolution-of-smartphones/Smartphone_Evolution.csv"],
    "ext_scms": ["daco_csv/kaggle__divyeshardeshana__supply-chain-shipment-pricing-data/"
                 "SCMS_Delivery_History_Dataset.csv"],
}


def db_path(workspace: str, db_dir: str | Path) -> Path:
    return Path(db_dir) / f"{workspace}.duckdb"


def manifest_path(workspace: str, ext_dir: str | Path) -> Path:
    return Path(ext_dir) / "manifests" / f"{workspace}.yaml"


def catalog_csv_path(workspace: str, ext_dir: str | Path) -> Path:
    return Path(ext_dir) / "catalog" / f"{workspace}.csv"


# ---------------------------------------------------------------------------------------------------------------
# A. Building the databases

def load_sources(path: str | Path) -> dict[str, list[str]]:
    """T55c: the source files of another bench (`workspace: [file, ...]`, relative to the raw folder)."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return {str(name): [str(item) for item in files] for name, files in raw.items()}


def build_workspace(workspace: str, raw_root: str | Path, db_dir: str | Path,
                    ext_dir: str | Path = "bench/ext", sources: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """Imports the files of `workspace` like an upload, copies the DuckDB file to `db_dir/<workspace>.duckdb`, and
    writes `<ext_dir>/manifests/<workspace>.yaml` with the Vietnamese meanings of `<ext_dir>/catalog/<ws>.csv`."""
    files = (sources or {}).get(workspace) or WORKSPACE_FILES[workspace]
    uploads = []
    for relative in files:
        path = Path(raw_root) / relative
        if not path.is_file():
            raise FileNotFoundError(f"Thiếu {path}")
        uploads.append(importer.SourceFile(path, path.name))
    with tempfile.TemporaryDirectory(prefix="ext_build_") as tmp:
        created = importer.import_workspace(uploads, Path(tmp), workspace)
        directory = Path(tmp) / created["id"]
        manifest = load_manifest(directory / "manifest.yaml")
        catalog = Catalog(directory / "data.duckdb", manifest=manifest)
        try:
            schema = catalog.schema_context()
        finally:
            catalog.close()
        summary: dict[str, Any] = {"tables": [table["name"] for table in created["tables"]], "described": 0,
                                   "skipped": []}
        csv_path = catalog_csv_path(workspace, ext_dir)
        if csv_path.is_file():
            rows = catalog_file.read_rows(csv_path.name, csv_path.read_bytes())
            payload, tables_done, columns_done, skipped = catalog_file.catalog_payload(rows, schema)
            for table, updates in payload["tables"].items():
                if "description_vi" in updates:
                    manifest["tables"][table]["description_vi"] = updates["description_vi"]
                for column, text in updates.get("columns", {}).items():
                    manifest["tables"][table]["columns"][column] = text
            summary.update(described=columns_done, skipped=skipped, tables_described=tables_done)
        for table in created["tables"]:  # T55a: the catalog text replaces the importer's text, so keep the % unit
            for item in table.get("converted_columns", []):
                summary.setdefault("converted", []).append(f"{table['name']}.{item['column']}")
                text = manifest["tables"][table["name"]]["columns"].get(item["column"], "")
                if item["unit"] == "%" and importer.PERCENT_NOTE.strip() not in text:
                    manifest["tables"][table["name"]]["columns"][item["column"]] = text + importer.PERCENT_NOTE
        manifest["dataset"]["name"] = workspace
        manifest["dataset"]["source"] = "Bộ dữ liệu ngoài (InsightBench hoặc DACO), tải từ nguồn công khai"
        target_manifest = manifest_path(workspace, ext_dir)
        target_manifest.parent.mkdir(parents=True, exist_ok=True)
        importer._write_yaml(target_manifest, manifest)
        target = db_path(workspace, db_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(directory / "data.duckdb", target)
    return summary


# ---------------------------------------------------------------------------------------------------------------
# B. Cases

@dataclass
class ExtCase:
    id: str
    workspace: str
    shape: str
    question: str
    question_en: str
    reference_en: str
    goal_en: str
    gold_sql: str
    reference_check: str
    domain: str
    source: str
    answer: AnswerSpec = field(default_factory=AnswerSpec)  # T57a: what counts as an answer to the question

    def plan(self) -> AnalysisPlan:
        """The smallest plan that carries the expected answer shape (used on the gold result)."""
        return AnalysisPlan(answer_shape=self.shape)  # type: ignore[arg-type]


def load_ext_cases(path: str | Path = DEFAULT_CASES) -> list[ExtCase]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    cases: list[ExtCase] = []
    seen: set[str] = set()
    for item in raw["cases"]:
        missing = [key for key in REQUIRED if not str(item.get(key) or "").strip()]
        if missing:
            raise ValueError(f"{item.get('id')}: thiếu trường {', '.join(missing)}")
        if item["id"] in seen:
            raise ValueError(f"id trùng: {item['id']}")
        seen.add(item["id"])
        if item["shape"] not in SHAPES:
            raise ValueError(f"{item['id']}: shape không hợp lệ: {item['shape']}")
        beside = manifest_path(item["workspace"], Path(path).parent).is_file()  # T55c: another bench's own workspace
        if item["workspace"] not in WORKSPACE_FILES and not beside:
            raise ValueError(f"{item['id']}: workspace không hợp lệ: {item['workspace']}")
        answer = AnswerSpec.from_dict(item.get("answer"))
        cases.append(ExtCase(**{key: str(item[key]) for key in REQUIRED}, answer=answer))
    return cases


def open_catalogs(cases: list[ExtCase], db_dir: str | Path, ext_dir: str | Path) -> dict[str, Catalog]:
    """One catalog per workspace the cases use; the caller closes them."""
    catalogs: dict[str, Catalog] = {}
    try:
        for workspace in sorted({case.workspace for case in cases}):
            path = db_path(workspace, db_dir)
            if not path.is_file():
                raise FileNotFoundError(f"Thiếu {path} (chạy `python -m viqa.bench ext-build`)")
            catalogs[workspace] = Catalog(path, manifest=load_manifest(manifest_path(workspace, ext_dir)))
    except Exception:
        for catalog in catalogs.values():
            catalog.close()
        raise
    return catalogs


def gold_result(catalog: Catalog, case: ExtCase, settings: Settings) -> ExecutionResult:
    result = execute(catalog, case.gold_sql, settings.row_limit, settings.query_timeout_s)
    if result.error:
        raise ValueError(f"{case.id}: gold_sql lỗi: {result.error}")
    return result


# ---------------------------------------------------------------------------------------------------------------
# Number check against the gold result

_NUMBER = re.compile(r"(?<![\w/,.])(?<!\d-)\d+(?:[.,]\d+)*(?![\w/])(?!-\d)")
_SCALES = (("nghìn", 1e3), ("ngàn", 1e3), ("triệu", 1e6), ("tỷ", 1e9), ("tỉ", 1e9))
_ORDINAL_BEFORE = ("top", "thứ", "hạng", "vị trí", "tháng", "quý", "ngày", "nhóm", "bảng")
_REL_TOLERANCE = 0.005


def _decimals(token: str) -> int:
    """Digits written after the decimal mark: '12,5' -> 1; '1.234' (grouped) and '1.234,56' -> 0 and 2."""
    if "," in token:
        tail = token.rsplit(",", 1)[1]
        return len(tail) if token.count(",") == 1 or "." in token else 0
    if "." in token and not re.fullmatch(r"\d{1,3}(\.\d{3})+", token):
        return len(token.rsplit(".", 1)[1])
    return 0


def _is_skipped(text: str, start: int, value: float, token: str) -> bool:
    """Years (four digits, 1900-2100) and ordinals ('top 3', 'thứ 2', 'tháng 10') are not measured values."""
    if re.fullmatch(r"\d{4}", token) and 1900 <= value <= 2100:
        return True
    before = text[max(0, start - 12):start].lower().rstrip()
    return any(before.endswith(word) for word in _ORDINAL_BEFORE)


def _gold_numbers(gold: ExecutionResult, case: ExtCase) -> list[float]:
    """Numbers the reader may take from the gold result: its cells and the facts `compute_facts` makes on it."""
    values = [float(cell) for row in gold.rows for cell in row
              if isinstance(cell, int | float) and not isinstance(cell, bool)]
    facts = compute_facts(gold, case.plan(), case.question, case.gold_sql)
    for line in facts.lines:
        values.extend(parse_numbers(line))
    values.extend(fact.value for fact in facts.named.values() if isinstance(fact.value, int | float))
    return values


def numbers_vs_gold(text: str, gold: ExecutionResult, case: ExtCase) -> tuple[int, int]:
    """(numbers that match, numbers measured) of `text`. A number matches a gold value (a cell, or a fact computed
    on the gold result) within its own rounding or 0,5% relative; years and ordinals are left out."""
    reference = _gold_numbers(gold, case)
    hits = total = 0
    for found in _NUMBER.finditer(text):
        token = found.group(0)
        parsed = parse_numbers(token)
        if len(parsed) != 1:
            continue
        value = parsed[0]
        if _is_skipped(text, found.start(), value, token):
            continue
        after = text[found.end():found.end() + 8].lstrip().lower()
        scales = [1.0] + [factor for word, factor in _SCALES if after.startswith(word)]
        half_unit = 0.5 * 10 ** -_decimals(token)
        total += 1
        if any(abs(value * scale - ref) <= max(_REL_TOLERANCE * abs(ref), half_unit * scale)
               for scale in scales for ref in reference):
            hits += 1
    return hits, total


def insight_text(record: dict[str, Any]) -> str:
    """What the number check reads: `ket_luan` plus `phat_hien` when the answer has parts, else the plain text."""
    parts = record.get("insight_parts")
    if parts:
        return " ".join([parts.get("ket_luan") or "", *[str(item) for item in parts.get("phat_hien") or []]]).strip()
    return record.get("insight") or ""


# ---------------------------------------------------------------------------------------------------------------
# C. The full-pipeline run

def _read_records(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {record["id"]: record for record in records}  # the latest line of an id wins


def record_done(record: dict[str, Any], variants: list[str]) -> bool:
    """A record that `--resume` keeps: no error (a real SQL failure that was measured also counts) and, unless the
    SQL failed, one insight per asked variant."""
    if record.get("exec_failed"):
        return True
    if record.get("error"):
        return False
    return all(name in record.get("variants", {}) and not record["variants"][name].get("error") for name in variants)


def _tokens(usage: dict[str, Any]) -> int:
    return int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))


def _insight_for(variant: str, base: Answer, catalog: Catalog, llm: LLMClient, settings: Settings,
                 knowledge: Any, pipelines: dict[str, Any]) -> Answer:
    """The insight of `variant` written on a copy of the answer of the SQL stage (same plan, SQL and result)."""
    from viqa.pipeline import Pipeline

    if variant not in pipelines:
        style, cards = VARIANTS[variant]
        pipelines[variant] = Pipeline(
            catalog, llm, dataclasses.replace(settings, insight=True, insight_style=style, insight_cards=cards),
            knowledge)
    answer = base.model_copy(deep=True)
    answer.usage = Usage()
    answer.insight, answer.insight_source, answer.insight_parts = "", "", None
    answer.insight_dropped, answer.next_questions, answer.facts, answer.insight_drops = 0, [], [], []
    answer.insight_chart_kind, answer.insight_warnings, answer.insight_anchor = "", [], {}
    answer.insight_fallback_reason = ""
    for _ in pipelines[variant]._insight(answer, catalog.schema_context()):
        pass
    return answer


def run_case(case: ExtCase, catalog: Catalog, llm: LLMClient, settings: Settings, variants: list[str], model: str,
             knowledge: Any, sql_pipeline: Any, pipelines: dict[str, Any]) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": case.id, "workspace": case.workspace, "shape": case.shape, "model": model, "question": case.question,
        "question_en": case.question_en, "reference_en": case.reference_en, "reference_check": case.reference_check,
        "variants": {}}
    started = time.perf_counter()
    try:
        gold = gold_result(catalog, case, settings)
        record["gold_result"] = {"columns": gold.columns, "rows": gold.rows[:MAX_HEAD], "row_count": len(gold.rows)}
        answer = sql_pipeline.run(case.question)  # insight is off: plan, SQL, result
        record.update(
            sql=answer.sql, error=answer.error, exec_error=bool(answer.error),
            exec_failed=bool(answer.error and answer.attempts and answer.attempts[-1].error == answer.error),
            row_count=answer.result.row_count if answer.result is not None else 0,
            result_columns=answer.result.columns if answer.result is not None else [],
            result_head=answer.result.rows[:MAX_HEAD] if answer.result is not None else [],
            plan=answer.plan.model_dump(mode="json") if answer.plan is not None else None,
            sql_usage=answer.usage.model_dump(),
            attempts=[{"sql": attempt.sql, "stage": attempt.stage, "error": attempt.error,
                       "shape_rejected": attempt.shape_rejected, "lint_rejected": attempt.lint_rejected}
                      for attempt in answer.attempts])
        comparison = compare_results(gold, answer.result, False)
        record.update(sql_match=comparison.match, sql_strict=comparison.strict_match, sql_equiv=comparison.equiv_match,
                      sql_reason=comparison.reason)
        judged = answer_match(gold, answer.result, case.answer)
        record.update(answer_match=judged.match, answer_reason=judged.reason)
        if answer.result is not None and not answer.error:
            for variant in variants:
                try:
                    written = _insight_for(variant, answer, catalog, llm, settings, knowledge, pipelines)
                    hits, total = numbers_vs_gold(insight_text(
                        {"insight": written.insight, "insight_parts": written.insight_parts}), gold, case)
                    record["variants"][variant] = {
                        "insight": written.insight, "insight_parts": written.insight_parts,
                        "insight_source": written.insight_source, "insight_dropped": written.insight_dropped,
                        "insight_drops": written.insight_drops,
                        "insight_chart_kind": written.insight_chart_kind,
                        "insight_warnings": written.insight_warnings, "insight_anchor": written.insight_anchor,
                        "insight_fallback_reason": written.insight_fallback_reason,
                        "next_questions": written.next_questions, "warnings": written.warnings,
                        "usage": written.usage.model_dump(), "numbers_hits": hits, "numbers_total": total}
                except Exception as err:  # noqa: BLE001 - one bad variant must not stop a paid run
                    record["variants"][variant] = {"error": f"{type(err).__name__}: {err}"}
                    record["error"] = record.get("error") or f"{variant}: {type(err).__name__}: {err}"
    except Exception as err:  # noqa: BLE001 - one bad case must not stop a paid run
        record["error"] = f"{type(err).__name__}: {err}"
    sql_tokens = _tokens(record.get("sql_usage", {}))
    by_variant = {name: _tokens(value.get("usage", {})) for name, value in record["variants"].items()}
    record["tokens"] = {"sql": sql_tokens, **by_variant, "total": sql_tokens + sum(by_variant.values())}
    record["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return record


def run_e2e(cases: list[ExtCase], variants: list[str], llm: LLMClient, settings: Settings,
            catalogs: dict[str, Catalog], out_dir: str | Path, *, model: str, resume: bool = False,
            knowledge: Any = None, sleep_between: float = 0.0) -> dict[str, Any]:
    """Writes `cases.jsonl`, `meta.json` and `metrics.json` into `out_dir`; returns the metrics. The SQL is made
    once per case; every variant writes its insight on that same result."""
    from viqa.pipeline import Pipeline

    for variant in variants:
        if variant not in VARIANTS:
            raise ValueError(f"Phiên bản không hợp lệ: {variant}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    jsonl = out / "cases.jsonl"
    done = ({case_id for case_id, record in _read_records(jsonl).items() if record_done(record, variants)}
            if resume else set())
    if not resume and jsonl.exists():
        jsonl.unlink()
    meta = {"model": model, "variants": variants, "n_cases": len(cases),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    sql_settings = dataclasses.replace(settings, insight=False, clarify=False)
    sql_pipelines: dict[str, Pipeline] = {}
    variant_pipelines: dict[str, dict[str, Any]] = {}
    with jsonl.open("a", encoding="utf-8") as handle:
        for case in cases:
            if case.id in done:
                continue
            catalog = catalogs[case.workspace]
            if case.workspace not in sql_pipelines:
                sql_pipelines[case.workspace] = Pipeline(catalog, llm, sql_settings, knowledge)
                variant_pipelines[case.workspace] = {}
            record = run_case(case, catalog, llm, settings, variants, model, knowledge,
                              sql_pipelines[case.workspace], variant_pipelines[case.workspace])
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            handle.flush()
            if sleep_between:
                time.sleep(sleep_between)
    wanted = {case.id for case in cases}
    records = [record for record in _read_records(jsonl).values() if record["id"] in wanted]
    metrics = compute_e2e_metrics(records, variants, model)
    (out / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    return metrics


def _rate(hits: int | float, total: int | float) -> float | None:
    return round(hits / total, 4) if total else None


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def reason_group(reason: str) -> str:
    """T58c: the fixed beginning of a drop reason ("tên mục không có trong kết quả X" -> without the name X)."""
    for prefix in ("tên mục không có trong kết quả", "tên cột thô", "nhãn tiếng Anh"):
        if reason.startswith(prefix):
            return prefix
    return reason.split(":")[0].strip()


def drop_reasons(scored: list[dict[str, Any]]) -> dict[str, int]:
    """T58c: how many sentences were dropped, by group of reason, over the scored variant records."""
    counts: dict[str, int] = {}
    for item in scored:
        for drop in item.get("insight_drops") or []:
            group = reason_group(drop.get("reason", ""))
            counts[group] = counts.get(group, 0) + 1
    return dict(sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])))


def compute_e2e_metrics(records: list[dict[str, Any]], variants: list[str], model: str) -> dict[str, Any]:
    """`sql_match_rate` and `exec_error_rate` over all cases; per variant `fallback_rate`, `numbers_vs_gold_rate`
    (matching numbers over measured numbers, all cases together) and mean tokens."""
    n = len(records)
    metrics: dict[str, Any] = {
        "model": model, "n": n,
        "n_error": sum(1 for record in records if record.get("error") and not record.get("exec_failed")),
        "sql_match_rate": _rate(sum(bool(record.get("sql_match")) for record in records), n),
        "answer_match_rate": _rate(sum(bool(record.get("answer_match")) for record in records), n),
        "exec_error_rate": _rate(sum(bool(record.get("exec_error", True)) for record in records), n),
        "mean_tokens_sql": _mean([_tokens(record.get("sql_usage", {})) for record in records]),
        "mean_tokens_total": _mean([record.get("tokens", {}).get("total", 0) for record in records]),
        "variants": {}}
    for variant in variants:
        scored = [record["variants"][variant] for record in records
                  if variant in record.get("variants", {}) and not record["variants"][variant].get("error")]
        hits = sum(item["numbers_hits"] for item in scored)
        total = sum(item["numbers_total"] for item in scored)
        metrics["variants"][variant] = {
            "n_scored": len(scored),
            "fallback_rate": _rate(sum(item["insight_source"] == "facts" for item in scored), len(scored)),
            "numbers_vs_gold_rate": _rate(hits, total), "numbers_hits": hits, "numbers_total": total,
            "mean_tokens": _mean([_tokens(item["usage"]) for item in scored]),
            "mean_calls": _mean([item["usage"].get("calls", 0) for item in scored]),
            "drop_reasons": drop_reasons(scored),
            **ext_quality(records, variant), **(anchor_metrics(scored) if variant == "V3" else {})}
    return metrics


# ---------------------------------------------------------------------------------------------------------------
# D. Blind sheet for the judge

BLIND_LABELS = ("A", "B", "C")


def render_answer_text(item: dict[str, Any]) -> str:
    """The insight as the reader would see it, in plain text."""
    parts = item.get("insight_parts")
    if not parts:
        return item.get("insight") or ""
    lines = [parts.get("ket_luan") or ""]
    lines += [f"- {finding}" for finding in parts.get("phat_hien") or []]
    if parts.get("luu_y"):
        lines.append(f"Lưu ý: {parts['luu_y']}")
    if parts.get("gia_thuyet"):
        lines.append(f"Giả thuyết (cần kiểm chứng): {parts['gia_thuyet']}")
    return "\n".join(line for line in lines if line)


COMPREHENSION_FILE = "comprehension.yaml"
COMPREHENSION_KEYS = ("q_main", "q_detail", "q_compare")


def load_comprehension(cases_path: str | Path | None) -> dict[str, dict[str, Any]]:
    """T56F: the comprehension questions (T56c) next to the cases file, by case id; empty when there is no file."""
    path = Path(cases_path).parent / COMPREHENSION_FILE if cases_path else None
    if path is None or not path.exists():
        return {}
    items = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("items") or []
    return {item["id"]: {key: item[key] for key in COMPREHENSION_KEYS if key in item} for item in items if "id" in item}


def build_ext_blind(run_dir: str | Path, out_dir: str | Path, seed: int = 54,
                    variants: list[str] | None = None, cases_path: str | Path | None = None) -> dict[str, Any]:
    """Writes `blind.jsonl` (one line per case, the answers of 2 or 3 variants labelled A, B, C in a seeded order,
    the comprehension questions when `comprehension.yaml` sits next to the cases file, and the kind of chart the
    insights were written for) and `key.json`."""
    run = Path(run_dir)
    meta_path = run / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    names = list(variants or meta.get("variants") or ["V0", "V2"])
    if len(names) > len(BLIND_LABELS):  # a run of V0..V3: the three that T56d compares
        names = [name for name in names if name in ("V0", "V2", "V3")]
    if not 2 <= len(names) <= len(BLIND_LABELS):
        raise ValueError(f"Phiếu chấm cần 2 hoặc 3 phiên bản, có: {names}")
    comprehension = load_comprehension(cases_path or meta.get("cases"))
    records = _read_records(run / "cases.jsonl")
    if not records:
        raise ValueError(f"Không có kết quả trong {run / 'cases.jsonl'}")
    lines: list[str] = []
    labels: dict[str, dict[str, str]] = {}
    skipped: dict[str, str] = {}
    for case_id, record in records.items():
        found = record.get("variants", {})
        if any(name not in found or found[name].get("error") for name in names):
            skipped[case_id] = record.get("error") or "thiếu nhận xét"
            continue
        order = list(names)
        random.Random(f"{seed}:{case_id}").shuffle(order)
        labels[case_id] = dict(zip(BLIND_LABELS, order, strict=False))
        sheet: dict[str, Any] = {
            "id": case_id, "question": record["question"], "question_en": record["question_en"],
            "reference_en": record["reference_en"], "gold_result": record["gold_result"],
            "reference_check": record["reference_check"], "system_sql_match": bool(record.get("sql_match"))}
        sheet["insight_chart_kind"] = next(
            (found[name]["insight_chart_kind"] for name in names if found[name].get("insight_chart_kind")), "")
        if case_id in comprehension:
            sheet["comprehension"] = comprehension[case_id]
        for label, name in labels[case_id].items():
            sheet[label] = {"insight": render_answer_text(found[name]), "next_questions": found[name]["next_questions"]}
        lines.append(json.dumps(sheet, ensure_ascii=False))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "blind.jsonl").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    key = {"model": meta.get("model") or next(iter(records.values())).get("model"), "seed": seed,
           "variants": names, "labels": labels, "skipped": skipped}
    (out / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    return key


# ---------------------------------------------------------------------------------------------------------------
# Command line

def register(commands: Any) -> None:
    """Adds `ext-build`, `insight-e2e` and `ext-blind` to the bench's sub-parsers."""
    build = commands.add_parser("ext-build")
    build.add_argument("--raw", default=os.environ.get("VIQA_EXT_RAW", DEFAULT_RAW))
    build.add_argument("--db-dir", default=os.environ.get("VIQA_EXT_DB_DIR", DEFAULT_DB_DIR))
    build.add_argument("--ext-dir", default="bench/ext")
    build.add_argument("--workspaces")
    build.add_argument("--sources", help="yaml {workspace: [files]} of another bench (T55c: bench/ext_holdout)")
    run = commands.add_parser("insight-e2e")
    run.add_argument("--cases", default=DEFAULT_CASES)
    run.add_argument("--model", required=True, help="id in config/models.yaml (mistral-small-3.2, gemini-flash-lite)")
    run.add_argument("--variants", default="V0,V2")
    run.add_argument("--out", required=True)
    run.add_argument("--db-dir", default=os.environ.get("VIQA_EXT_DB_DIR", DEFAULT_DB_DIR))
    run.add_argument("--ids")
    run.add_argument("--resume", action="store_true")
    run.add_argument("--min-interval", type=float)
    run.add_argument("--sleep-between", type=float, default=0.0)
    rescore = commands.add_parser("ext-rescore")
    rescore.add_argument("--run", required=True, help="cases.jsonl of an insight-e2e run")
    rescore.add_argument("--cases", default=DEFAULT_CASES)
    rescore.add_argument("--db-dir", default=os.environ.get("VIQA_EXT_DB_DIR", DEFAULT_DB_DIR))
    rescore.add_argument("--out", required=True)
    blind = commands.add_parser("ext-blind")
    blind.add_argument("--run", required=True, help="run directory of insight-e2e")
    blind.add_argument("--out", required=True)
    blind.add_argument("--seed", type=int, default=54)
    blind.add_argument("--cases", default=DEFAULT_CASES, help="cases file; comprehension.yaml is read next to it")
    blind.add_argument("--variants", help="2 or 3 of the run's variants, e.g. V0,V2,V3 (default: the run's own)")


def _select(cases: list[ExtCase], ids: str | None) -> list[ExtCase]:
    if not ids:
        return cases
    wanted = set(ids.split(","))
    unknown = wanted - {case.id for case in cases}
    if unknown:
        raise ValueError(f"Không có mục: {', '.join(sorted(unknown))}")
    return [case for case in cases if case.id in wanted]


def last_clean_records(path: str | Path) -> dict[str, dict[str, Any]]:
    """Per id the last record without `error`; an id whose records all have errors keeps its last record."""
    chosen: dict[str, dict[str, Any]] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record["id"] not in chosen or not record.get("error") or chosen[record["id"]].get("error"):
            chosen[record["id"]] = record
    return chosen


def rescore_run(run_path: str | Path, cases: list[ExtCase], catalogs: dict[str, Catalog], settings: Settings,
                out_dir: str | Path) -> dict[str, Any]:
    """T57a: judges the stored SQL of every case again with `answer_match` (no LLM); writes `rescore.jsonl` and
    `summary.json` into `out_dir`."""
    records = last_clean_records(run_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for case in cases:
        record = records.get(case.id)
        if record is None:
            continue
        catalog = catalogs[case.workspace]
        gold = gold_result(catalog, case, settings)
        sql = record.get("sql")
        pred = execute(catalog, sql, settings.row_limit, settings.query_timeout_s) if sql else None
        judged = answer_match(gold, pred, case.answer)
        comparison = compare_results(gold, pred, False)
        rows.append({"id": case.id, "sql_match": bool(record.get("sql_match")), "sql_match_now": comparison.match,
                     "sql_equiv": comparison.equiv_match, "answer_match": judged.match,
                     "answer_reason": judged.reason})
    with (out / "rescore.jsonl").open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    n = len(rows)
    summary = {"n": n, "sql_match_rate": _rate(sum(r["sql_match"] for r in rows), n),
               "sql_equiv_rate": _rate(sum(r["sql_equiv"] for r in rows), n),
               "answer_match_rate": _rate(sum(r["answer_match"] for r in rows), n),
               "answer_not_sql": [r["id"] for r in rows if r["answer_match"] and not r["sql_match"]],
               "sql_not_answer": [r["id"] for r in rows if r["sql_match"] and not r["answer_match"]]}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def run_command(args: argparse.Namespace) -> int:
    """Handles `ext-build`, `insight-e2e`, `ext-blind` and `ext-rescore`; the caller prints errors."""
    if args.command == "ext-rescore":
        cases = load_ext_cases(args.cases)
        catalogs = open_catalogs(cases, args.db_dir, Path(args.cases).parent)
        try:
            summary = rescore_run(args.run, cases, catalogs, Settings(), args.out)
        finally:
            for catalog in catalogs.values():
                catalog.close()
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    if args.command == "ext-blind":
        wanted = [name.strip() for name in args.variants.split(",") if name.strip()] if args.variants else None
        key = build_ext_blind(args.run, args.out, args.seed, wanted, args.cases)
        print(f"Đã ghi {Path(args.out) / 'blind.jsonl'} ({len(key['labels'])} câu, bỏ {len(key['skipped'])}) "
              f"và {Path(args.out) / 'key.json'} (giữ key.json riêng).")
        return 0
    if args.command == "ext-build":
        sources = load_sources(args.sources) if args.sources else None
        names = args.workspaces.split(",") if args.workspaces else list(sources or WORKSPACE_FILES)
        for name in names:
            summary = build_workspace(name, args.raw, args.db_dir, args.ext_dir, sources)
            print(f"{name}: bảng {', '.join(summary['tables'])}; đã mô tả {summary['described']} cột")
            if summary.get("converted"):
                print(f"  cột chữ đổi sang số: {', '.join(summary['converted'])}")
        return 0
    from viqa.api.models import ModelRegistry
    from viqa.knowledge import BUILTIN_DIR, KnowledgeStore
    from viqa.llm import LiteLLMClient

    try:
        from dotenv import load_dotenv

        load_dotenv(Path.cwd() / ".env", override=False)
    except ImportError:
        pass
    variants = [name.strip() for name in args.variants.split(",") if name.strip()]
    cases = _select(load_ext_cases(args.cases), args.ids)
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
    catalogs = open_catalogs(cases, args.db_dir, Path(args.cases).parent)
    try:
        knowledge = KnowledgeStore(BUILTIN_DIR, Path(settings.knowledge_root)) if settings.knowledge else None
        metrics = run_e2e(cases, variants, LiteLLMClient(settings), settings, catalogs, args.out, model=args.model,
                          resume=args.resume, knowledge=knowledge, sleep_between=args.sleep_between)
    finally:
        for catalog in catalogs.values():
            catalog.close()
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    return 0
