from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any


def _read_latest(path: str | Path) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    file = Path(path)
    if file.is_dir():
        file = file / "cases.jsonl"
    if not file.exists():
        return latest
    for line in file.read_text(encoding="utf-8").splitlines():
        if line.strip():
            record = json.loads(line)
            latest[record["id"]] = record
    return latest


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _wilson(successes: int, total: int) -> list[float] | None:
    if total == 0:
        return None
    z = 1.959963984540054
    proportion = successes / total
    denominator = 1 + z * z / total
    centre = (proportion + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(proportion * (1 - proportion) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, centre - margin), min(1.0, centre + margin)]


def _percentile_90(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(0.9 * len(ordered)) - 1]


def _bucket(records: list[dict[str, Any]], excluded_count: int = 0) -> dict[str, Any]:
    valid = [record for record in records if not record.get("provider_error", False)]
    in_scope = [record for record in valid if record.get("gold_sql") is not None]
    out_of_scope = [record for record in valid if record.get("gold_sql") is None]
    first_errors = [record for record in in_scope if record.get("first_error", False)]
    latencies = [float(record.get("latency_ms", 0)) for record in valid]
    usages = [record.get("usage") or {} for record in valid]
    correct = sum(bool(record.get("correct")) for record in valid)
    strict = sum(bool(record.get("correct_strict")) for record in valid)
    equiv = sum(bool(record.get("correct_equiv", record.get("correct"))) for record in valid)
    link_values = [
        bool(record.get("schema_link_error")) for record in in_scope if record.get("schema_link_error") is not None
    ]
    calls = sum(int(usage.get("calls", 0)) for usage in usages)
    input_tokens = sum(int(usage.get("input_tokens", 0)) for usage in usages)
    output_tokens = sum(int(usage.get("output_tokens", 0)) for usage in usages)
    return {
        "n": len(valid),
        "n_in_scope": len(in_scope),
        "n_first_error": len(first_errors),
        "n_internal_error": sum(bool(record.get("internal_error")) for record in valid),
        "n_safety_rejected": sum(bool(record.get("first_safety_rejected")) for record in valid),
        "n_false_out_of_scope": sum(record.get("in_scope_pred") is False for record in in_scope),
        "n_describe_pred": sum(record.get("question_type_pred") == "describe" for record in in_scope),
        "n_shape_rejected": sum(
            any(bool(attempt.get("shape_rejected")) for attempt in record.get("attempts", [])) for record in valid
        ),
        "n_excluded_provider": excluded_count,
        "ea": _ratio(correct, len(valid)),
        "ea_strict": _ratio(strict, len(valid)),
        "ea_equiv": _ratio(equiv, len(valid)),
        "ea_in_scope": _ratio(sum(bool(record.get("correct")) for record in in_scope), len(in_scope)),
        "ea_ci95": _wilson(correct, len(valid)),
        "vsr": _ratio(sum(bool(record.get("executed")) for record in in_scope), len(in_scope)),
        "scr": _ratio(sum(bool(record.get("executed")) for record in first_errors), len(first_errors)),
        "scr_correct": _ratio(sum(bool(record.get("correct")) for record in first_errors), len(first_errors)),
        "schema_link_error_rate": _ratio(sum(link_values), len(link_values)),
        "oos_recall": _ratio(
            sum(record.get("in_scope_pred") is False and not record.get("executed", False) for record in out_of_scope),
            len(out_of_scope),
        ),
        "false_oos_rate": _ratio(
            sum(record.get("in_scope_pred") is False for record in in_scope), len(in_scope),
        ),
        "latency_mean_ms": statistics.fmean(latencies) if latencies else None,
        "latency_median_ms": statistics.median(latencies) if latencies else None,
        "latency_p90_ms": _percentile_90(latencies),
        "llm_calls": calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "llm_calls_mean": _ratio(calls, len(valid)),
        "input_tokens_mean": _ratio(input_tokens, len(valid)),
        "output_tokens_mean": _ratio(output_tokens, len(valid)),
    }


def summarize(path: str | Path) -> dict[str, Any]:
    latest = list(_read_latest(path).values())
    excluded = [record for record in latest if record.get("provider_error", False)]
    valid = [record for record in latest if not record.get("provider_error", False)]
    summary: dict[str, Any] = {
        "overall": _bucket(valid, len(excluded)),
        "excluded_provider_ids": sorted(record["id"] for record in excluded),
        "internal_error_ids": sorted(record["id"] for record in valid if record.get("internal_error", False)),
        "wrong": [
            {"id": record["id"], "reason": record.get("compare_reason") or record.get("error") or "Sai kết quả"}
            for record in valid
            if not record.get("correct", False)
        ],
    }
    for dimension in ("group", "difficulty", "split"):
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for record in valid:
            groups[str(record.get(dimension, ""))].append(record)
        summary[f"by_{dimension}"] = {name: _bucket(rows) for name, rows in sorted(groups.items())}
    return summary


def _format_rate(value: float | None) -> str:
    return "—" if value is None else f"{value:.1%}"


def _format_number(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}"


def render_summary_md(summary: dict[str, Any]) -> str:
    lines = ["# Kết quả benchmark", ""]
    columns = (
        "| Nhóm | n | EA | EA strict | EA tương đương | VSR | SCR | Trễ TB (ms) | Trễ trung vị (ms) "
        "| Token vào TB | Token ra TB |"
    )
    separator = "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"

    def row(name: str, metrics: dict[str, Any]) -> str:
        return (
            f"| {name} | {metrics['n']} | {_format_rate(metrics['ea'])} | {_format_rate(metrics['ea_strict'])} | "
            f"{_format_rate(metrics['ea_equiv'])} | "
            f"{_format_rate(metrics['vsr'])} | {_format_rate(metrics['scr'])} | "
            f"{_format_number(metrics['latency_mean_ms'])} | "
            f"{_format_number(metrics['latency_median_ms'])} | {_format_number(metrics['input_tokens_mean'])} | "
            f"{_format_number(metrics['output_tokens_mean'])} |"
        )

    overall = summary["overall"]
    lines += [
        "## Tổng", "",
        f"OOS recall: {_format_rate(overall['oos_recall'])}",
        f"False OOS rate: {_format_rate(overall['false_oos_rate'])}",
        f"Số câu bị từ chối hình dạng: {overall['n_shape_rejected']}", "",
        columns, separator, row("Tất cả", overall), "",
    ]
    for dimension, title in (("group", "Theo nhóm"), ("difficulty", "Theo độ khó"), ("split", "Theo split")):
        lines += [f"## {title}", "", columns, separator]
        lines += [row(name, metrics) for name, metrics in summary[f"by_{dimension}"].items()]
        lines.append("")
    lines += [f"Tỷ lệ lỗi chọn bảng/cột: {_format_rate(summary['overall']['schema_link_error_rate'])}", ""]
    lines += ["## Câu bị loại do lỗi nhà cung cấp", ""]
    lines += [", ".join(summary["excluded_provider_ids"]) or "Không có.", "", "## Câu lỗi nội bộ", ""]
    lines += [", ".join(summary["internal_error_ids"]) or "Không có.", "", "## Câu sai", ""]
    lines += [f"- {item['id']}: {str(item['reason'])[:200]}" for item in summary["wrong"]] or ["Không có."]
    return "\n".join(lines).rstrip() + "\n"


def diff_runs(run_a: str | Path, run_b: str | Path) -> dict[str, Any]:
    left, right = _read_latest(run_a), _read_latest(run_b)
    ids = sorted(set(left) & set(right))
    ids = [
        case_id
        for case_id in ids
        if not left[case_id].get("provider_error") and not right[case_id].get("provider_error")
    ]
    result = {"n": len(ids), "both_correct": 0, "both_wrong": 0, "only_a": 0, "only_b": 0, "changed_ids": []}
    for case_id in ids:
        a, b = bool(left[case_id].get("correct")), bool(right[case_id].get("correct"))
        key = "both_correct" if a and b else "both_wrong" if not a and not b else "only_a" if a else "only_b"
        result[key] += 1
        if a != b:
            result["changed_ids"].append(case_id)
    result["ea_a"] = _ratio(sum(bool(left[item].get("correct")) for item in ids), len(ids))
    result["ea_b"] = _ratio(sum(bool(right[item].get("correct")) for item in ids), len(ids))
    return result
