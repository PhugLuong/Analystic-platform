"""T56F: ext-blind with 2 or 3 variants, the comprehension questions and the chart kind per case."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from viqa.bench.ext_eval import build_ext_blind, load_comprehension

IDS = [f"e{number:02d}" for number in range(1, 31)]
QUESTIONS = {"q": "Câu hỏi?", "a": "Đáp án."}


def run_dir(tmp_path: Path, variants: tuple[str, ...], ids: list[str] = IDS, extra: tuple[str, ...] = ()) -> Path:
    run = tmp_path / "run"
    run.mkdir()
    lines = []
    for case_id in ids:
        found = {name: {"insight": f"{name} {case_id}", "next_questions": [f"{name} tiếp"], "insight_parts": None,
                        "insight_chart_kind": "barV" if name == "V3" else ""} for name in (*variants, *extra)}
        lines.append(json.dumps({
            "id": case_id, "question": "q", "question_en": "q", "reference_en": "r", "reference_check": "match",
            "sql_match": True, "gold_result": {"columns": ["a"], "rows": [[1]], "row_count": 1},
            "variants": found}, ensure_ascii=False))
    (run / "cases.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (run / "meta.json").write_text(json.dumps({"model": "fake", "variants": [*variants, *extra]}), encoding="utf-8")
    return run


def sheet_of(out: Path) -> list[dict]:
    return [json.loads(line) for line in (out / "blind.jsonl").read_text(encoding="utf-8").splitlines()]


def test_three_variants_are_labelled_a_b_c_in_a_seeded_order(tmp_path):
    run = run_dir(tmp_path, ("V0", "V2", "V3"))
    key = build_ext_blind(run, tmp_path / "a", seed=54)
    assert key["variants"] == ["V0", "V2", "V3"]
    assert key == build_ext_blind(run, tmp_path / "b", seed=54) and key["labels"] != build_ext_blind(
        run, tmp_path / "c", seed=7)["labels"]
    assert all(sorted(labels.values()) == ["V0", "V2", "V3"] and tuple(labels) == ("A", "B", "C")
               for labels in key["labels"].values())
    assert len({tuple(labels.values()) for labels in key["labels"].values()}) > 1
    stored = json.loads((tmp_path / "a" / "key.json").read_text(encoding="utf-8"))
    assert stored["labels"] == key["labels"]
    for item in sheet_of(tmp_path / "a"):
        for label in "ABC":
            assert item[label]["insight"] == f"{key['labels'][item['id']][label]} {item['id']}"
        assert set(item["A"]) == {"insight", "next_questions"}  # no variant name in the sheet


def test_two_variants_and_the_old_default_still_work(tmp_path):
    run = run_dir(tmp_path, ("V0", "V2"))
    key = build_ext_blind(run, tmp_path / "a")
    assert key["variants"] == ["V0", "V2"]
    item = sheet_of(tmp_path / "a")[0]
    assert "C" not in item and {"A", "B", "insight_chart_kind"} <= set(item) and "comprehension" not in item
    four = run_dir(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, ("V0", "V1", "V2"), extra=("V3",))
    assert build_ext_blind(four, tmp_path / "f")["variants"] == ["V0", "V2", "V3"]
    chosen = build_ext_blind(four, tmp_path / "g", variants=["V2", "V3"])
    assert chosen["variants"] == ["V2", "V3"]
    with pytest.raises(ValueError, match="2 hoặc 3"):
        build_ext_blind(four, tmp_path / "h", variants=["V3"])


def test_the_chart_kind_is_the_same_for_every_label_and_names_no_variant(tmp_path):
    run = run_dir(tmp_path, ("V0", "V2", "V3"))
    build_ext_blind(run, tmp_path / "a")
    for item in sheet_of(tmp_path / "a"):
        assert item["insight_chart_kind"] == "barV"
        assert "insight_chart_kind" not in item["A"] and "insight_chart_kind" not in item["B"]
    plain = run_dir(tmp_path / "p" if (tmp_path / "p").mkdir() is None else tmp_path, ("V0", "V2"))
    build_ext_blind(plain, tmp_path / "b")
    assert sheet_of(tmp_path / "b")[0]["insight_chart_kind"] == ""


def test_comprehension_questions_are_added_when_the_file_sits_next_to_the_cases(tmp_path):
    bench = tmp_path / "bench"
    bench.mkdir()
    items = [{"id": "e01", "q_main": QUESTIONS, "q_detail": {**QUESTIONS, "number": 7, "tolerance": 0},
              "q_compare": QUESTIONS}]
    (bench / "comprehension.yaml").write_text(yaml.safe_dump({"items": items}, allow_unicode=True), encoding="utf-8")
    assert load_comprehension(bench / "cases.yaml")["e01"]["q_detail"]["a"] == "Đáp án."
    assert load_comprehension(tmp_path / "none" / "cases.yaml") == {} and load_comprehension(None) == {}
    run = run_dir(tmp_path, ("V0", "V2", "V3"), ids=["e01", "e02"])
    build_ext_blind(run, tmp_path / "out", cases_path=bench / "cases.yaml")
    first, second = sheet_of(tmp_path / "out")
    assert set(first["comprehension"]) == {"q_main", "q_detail", "q_compare"} and "comprehension" not in second
    assert first["comprehension"]["q_main"] == QUESTIONS


def test_the_real_comprehension_files_load():
    root = Path(__file__).resolve().parents[1] / "bench"
    for name in ("ext", "ext_holdout", "ext_holdout2"):
        found = load_comprehension(root / name / "cases.yaml")
        assert found and all(set(value) == {"q_main", "q_detail", "q_compare"} for value in found.values())


def test_the_command_line_takes_cases_and_variants():
    from tests.test_t54b import _parser

    args = _parser().parse_args(["ext-blind", "--run", "r", "--out", "o", "--cases", "c.yaml", "--variants", "V0,V3"])
    assert args.cases == "c.yaml" and args.variants == "V0,V3"
