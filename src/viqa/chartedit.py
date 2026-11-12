"""Edit a chart by an instruction in Vietnamese (T17d). The model proposes an encoding; the server checks it with
the same channel rules as the web chart builder and asks the model once more with the reason when it is wrong."""
from __future__ import annotations

import json
from typing import Any

from viqa import prompts
from viqa.chart import CHART_LABELS, CHART_RULES, validate_encoding
from viqa.contracts import ChartEditOutput, Usage
from viqa.llm import LLMClient

MAX_ATTEMPTS = 2


class ChartEditError(Exception):
    """The model's encoding still breaks the chart rules after the retry."""


def _rules() -> str:
    lines = []
    for kind, (required, optional) in CHART_RULES.items():
        def show(channels: dict[str, set[str]]) -> str:
            return ", ".join(f"{channel} ({'/'.join(sorted(kinds))})" for channel, kinds in channels.items())
        text = f"- {kind} ({CHART_LABELS[kind]}): bắt buộc {show(required) or 'không có'}"
        if optional:
            text += f"; tùy chọn {show(optional)}"
        lines.append(text)
    return "\n".join(lines)


def _encoding(output: ChartEditOutput, ordered: bool) -> dict[str, Any]:
    channels = {item.channel: {"field": item.field, "aggregate": item.aggregate} for item in output.channels}
    return {"chartKind": output.chart_kind, "channels": channels, "ordered": ordered}


def edit_chart(
    llm: LLMClient, instruction: str, columns: dict[str, str], current: dict[str, Any] | None, ordered: bool,
) -> tuple[dict[str, Any], str, Usage]:
    """`columns` maps each result column to its kind (num/str/time/bool)."""
    system = prompts.render(
        "chart_edit",
        rules=_rules(),
        columns="\n".join(f"- {name} ({kind})" for name, kind in columns.items()),
        current=json.dumps(current, ensure_ascii=False) if current else "chưa có",
    )
    messages = [{"role": "system", "content": system}, {"role": "user", "content": instruction}]
    usage = Usage()
    reason = ""
    for _ in range(MAX_ATTEMPTS):
        output, call = llm.complete(messages, ChartEditOutput)
        usage.add(call)
        encoding = _encoding(output, ordered)
        reason = validate_encoding(encoding["chartKind"], encoding["channels"], columns) or ""
        if not reason:
            return encoding, output.explanation.strip(), usage
        messages = [*messages, {"role": "assistant", "content": output.model_dump_json()},
                    {"role": "user", "content": f"Biểu đồ trên không vẽ được: {reason}. Sửa lại cho đúng luật."}]
    raise ChartEditError(reason)
