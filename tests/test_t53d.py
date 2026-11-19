"""T53d: the insight measure set (25 stored results), the run command with a fake LLM, the metrics, the blind sheet."""
from __future__ import annotations

import importlib.util
import json
import os
import re
from pathlib import Path

import pytest
import yaml

from viqa.bench.__main__ import _parser, main
from viqa.bench.insight_eval import (
    BLIND_LABELS,
    build_blind,
    compute_metrics,
    content_words,
    has_comparison,
    has_raw_column,
    has_vague_without_comparison,
    load_insight_cases,
    run_insight,
    shares_content,
)
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import InsightOutput, InsightOutputV2, Usage
from viqa.insight import _NOT_ADDITIVE, compute_facts
from viqa.manifest import load_manifest

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "bench" / "insight" / "cases.yaml"
OLIST_DB = Path(os.environ.get("VIQA_OLIST_DB", ROOT.parent / "data" / "olist.duckdb"))
VNSTORE_DB = Path(os.environ.get("VIQA_VNSTORE_DB", ROOT.parent / "data" / "vnstore.duckdb"))
needs_data = pytest.mark.skipif(not (OLIST_DB.is_file() and VNSTORE_DB.is_file()), reason="databases not found")


def _build_module():
    spec = importlib.util.spec_from_file_location("insight_build", ROOT / "bench" / "insight" / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def cases():
    return load_insight_cases(CASES)


@pytest.fixture(scope="module")
def catalogs():
    if not (OLIST_DB.is_file() and VNSTORE_DB.is_file()):
        pytest.skip("databases not found")
    made = {"olist": Catalog(OLIST_DB, manifest=load_manifest(ROOT / "bench" / "retail" / "manifest.yaml")),
            "vnstore": Catalog(VNSTORE_DB, manifest=load_manifest(ROOT / "bench" / "vnstore" / "manifest.yaml"))}
    yield made
    for catalog in made.values():
        catalog.close()


class TextLLM:
    """Fake model: no number in its text, so every text passes the check; V2 (cards in the prompt) says so."""

    def __init__(self):
        self.calls = 0

    def complete(self, messages, schema):
        self.calls += 1
        usage = Usage(calls=1, input_tokens=100, output_tokens=20)
        if schema is InsightOutput:
            return InsightOutput(insight="Mục đầu cao hơn hẳn các mục còn lại. Mức này khá cao.",
                                 next_questions=["Câu một?", "Câu hai?", "Câu ba?"]), usage
        cards = "Thẻ mẫu của nhà phân tích" in messages[0]["content"]
        listed = re.search(r"^- danh_sach = (.*?) — ", messages[0]["content"], re.MULTILINE)  # T55b: a count asked
        return InsightOutputV2(
            ket_luan=("Kết luận bản hai." if cards else "Kết luận bản một.") + (f" Gồm {listed.group(1)}." if listed
                                                                              else ""),
            phat_hien=["Mục đầu cao hơn hẳn mục thứ hai."], luu_y="",
            gia_thuyet="Nhiều khả năng khách hàng tập trung ở khu vực lớn.",
            next_questions=["Khách hàng tập trung ở khu vực lớn đúng không?", "Câu hai?", "Câu ba?"]), usage


# ---------------------------------------------------------------------------------------------------------------
# 1. the set

def test_the_set_has_25_cases_with_the_asked_distribution(cases):
    assert len(cases) == 25
    assert len({case.id for case in cases}) == 25
    counts = {shape: sum(case.shape == shape for case in cases) for shape in
              ("single_value", "ranking", "list", "trend", "comparison", "other")}
    assert counts == {"single_value": 3, "ranking": 6, "list": 5, "trend": 6, "comparison": 3, "other": 2}
    assert sum(case.workspace == "vnstore" for case in cases) >= 5
    assert {case.workspace for case in cases} == {"olist", "vnstore"}


def test_the_set_has_thin_last_periods_and_non_additive_metrics(cases):
    thin = 0
    for case in cases:
        if case.shape != "trend" or len(case.result.rows) < 4:
            continue
        facts = compute_facts(case.result, case.plan())
        thin += "ky_cuoi_bat_thuong" in facts.named
    assert thin >= 2
    olist_thin = [case.id for case in cases if case.workspace == "olist" and case.shape == "trend"
                  and case.result.rows[-1][0] in {"2018-09", "2018-10"}]
    assert len(olist_thin) >= 2
    non_additive = [case.id for case in cases
                    if any(_NOT_ADDITIVE.search(name) for name in case.result.columns)]
    assert len(non_additive) >= 2


def test_every_case_has_the_fields_and_a_matching_plan(cases):
    for case in cases:
        assert case.question.strip() and case.sql.strip() and case.metric_vi.strip()
        assert case.result.rows
        plan = case.plan()
        assert plan.answer_shape == case.shape
        assert plan.metrics == [case.metric_vi]


def test_questions_do_not_repeat_the_development_questions(cases):
    seen = set()
    for name in ("retail/cases.yaml", "retail/cases_dev2.yaml", "vnstore/cases_dev.yaml"):
        raw = yaml.safe_load((ROOT / "bench" / name).read_text(encoding="utf-8"))
        seen |= {item["question"] for item in raw["cases"]}
    assert not {case.question for case in cases} & seen


def test_cases_file_matches_the_build_script():
    build = _build_module()
    raw = yaml.safe_load(CASES.read_text(encoding="utf-8"))
    assert raw["cases"] == build.CASES


@needs_data
def test_every_sql_runs_and_matches_the_stored_result(cases):
    build = _build_module()
    for case in cases:
        again = build.run_case({"workspace": case.workspace, "sql": case.sql}, str(OLIST_DB), str(VNSTORE_DB))
        stored = {"columns": case.result.columns, "column_types": case.result.column_types, "rows": case.result.rows}
        assert again == stored, case.id


# ---------------------------------------------------------------------------------------------------------------
# 2. the run command

@needs_data
@pytest.mark.parametrize("variant", ["V0", "V1", "V2"])
def test_a_run_writes_cases_jsonl_and_metrics(cases, catalogs, tmp_path, variant):
    llm = TextLLM()
    out = tmp_path / variant
    metrics = run_insight(cases, variant, llm, Settings(), catalogs, out, model="fake")
    records = [json.loads(line) for line in (out / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [record["id"] for record in records] == [case.id for case in cases]
    for record in records:
        assert {"insight", "insight_parts", "insight_source", "insight_dropped", "usage"} <= set(record)
        assert record["insight_source"] == "llm" and record["insight"] and not record.get("error")
        assert record["usage"]["calls"] == 1
    if variant == "V0":
        assert all(record["insight_parts"] is None for record in records)
        assert "khá cao" in records[0]["insight"]
    else:
        assert all(record["insight_parts"]["gia_thuyet"] for record in records)
        assert ("bản hai" in records[0]["insight"]) == (variant == "V2")
    assert json.loads((out / "metrics.json").read_text(encoding="utf-8")) == metrics
    assert (out / "meta.json").exists()
    assert llm.calls == 25
    assert metrics["n_scored"] == 25 and metrics["numbers_ok_rate"] == 1.0
    assert metrics["fallback_rate"] == 0.0 and metrics["retry_rate"] == 0.0
    assert metrics["mean_input_tokens"] == 100 and metrics["mean_output_tokens"] == 20
    if variant == "V0":
        assert metrics["hypothesis_rate"] is None and metrics["hypothesis_checked_rate"] is None
        assert metrics["vague_rate"] == 1.0
    else:
        assert metrics["hypothesis_rate"] == 1.0 and metrics["hypothesis_checked_rate"] == 1.0
        assert metrics["vague_rate"] == 0.0


@needs_data
def test_resume_skips_the_cases_already_done(cases, catalogs, tmp_path):
    out = tmp_path / "run"
    first = TextLLM()
    run_insight(cases[:4], "V1", first, Settings(), catalogs, out, model="fake")
    assert first.calls == 4
    second = TextLLM()
    metrics = run_insight(cases, "V1", second, Settings(), catalogs, out, model="fake", resume=True)
    assert second.calls == 21
    lines = (out / "cases.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 25 and metrics["n"] == 25
    third = TextLLM()
    run_insight(cases, "V1", third, Settings(), catalogs, out, model="fake", resume=True)
    assert third.calls == 0
    run_insight(cases[:2], "V1", TextLLM(), Settings(), catalogs, out, model="fake")  # no resume starts over
    assert len((out / "cases.jsonl").read_text(encoding="utf-8").splitlines()) == 2


@needs_data
def test_a_failing_model_falls_back_and_counts(cases, catalogs, tmp_path):
    from viqa.llm import LLMError

    class Broken:
        def complete(self, messages, schema):
            raise LLMError("hỏng", Usage(calls=1))

    metrics = run_insight(cases[:3], "V1", Broken(), Settings(), catalogs, tmp_path / "run", model="fake")
    assert metrics["fallback_rate"] == 1.0 and metrics["llm_warning_rate"] == 1.0
    assert metrics["numbers_ok_rate"] == 1.0  # the written-out facts pass the same check


def test_the_command_line_is_registered_and_rejects_an_unknown_model(capsys, tmp_path):
    args = _parser().parse_args(["insight", "--variant", "V2", "--model", "gemini-flash-lite", "--out", "x"])
    assert args.command == "insight" and args.variant == "V2" and args.resume is False
    assert _parser().parse_args(["insight", "--variant", "V0", "--model", "m", "--out", "x", "--resume"]).resume
    code = main(["insight", "--variant", "V1", "--model", "khong-co", "--out", str(tmp_path / "o"),
                 "--cases", str(CASES)])
    assert code == 1
    assert "khong-co" in capsys.readouterr().err


# ---------------------------------------------------------------------------------------------------------------
# 3. the metrics on small samples

def test_comparison_words():
    assert has_comparison("Hà Nội chiếm 60% tổng.")
    assert has_comparison("A gấp 2 lần B")
    assert has_comparison("Tháng 8 tăng 3% so với tháng 7.")
    assert has_comparison("Mức này cao hơn năm ngoái.")
    assert not has_comparison("Doanh thu là 100 triệu.")
    assert not has_comparison("Khách hàng ở Hà Nội.")  # "khách" is not a comparison word


def test_vague_words_need_a_comparison_in_the_same_sentence():
    assert has_vague_without_comparison("Doanh thu khá cao.")
    assert has_vague_without_comparison("Tăng 3% so với tháng trước. Mức đáng kể.")  # the vague sentence has none
    assert not has_vague_without_comparison("Doanh thu khá cao, gấp 2 lần tháng trước.")
    assert not has_vague_without_comparison("Khách hàng ở Hà Nội mua nhiều.")  # "khách" is not "khá"
    assert has_vague_without_comparison("Một kết quả ấn tượng; điểm rất thấp ở Bắc Ninh.")
    assert not has_vague_without_comparison("Doanh thu là 100 triệu.")


def test_raw_column_names_must_be_result_columns():
    columns = ["trang_thai", "so_don", "thang"]
    assert has_raw_column("Số so_don của delivered là 5.", columns)
    assert has_raw_column("Theo trang_thai thì delivered nhiều nhất.", columns)
    assert not has_raw_column("Số đơn của delivered là 5.", columns)
    assert not has_raw_column("Thanh toán bằng credit_card nhiều nhất.", columns)  # underscore, but not a column
    assert not has_raw_column("Theo tháng.", columns)


def test_hypothesis_check_needs_two_shared_content_words():
    hypothesis = "Nhiều khả năng đơn hàng ở trạng thái shipped đang trên đường giao."
    assert {"đơn", "hàng", "trạng", "thái", "shipped", "đường", "giao"} <= content_words(hypothesis)
    assert "nhiều" not in content_words(hypothesis)
    assert shares_content(hypothesis, "Có bao nhiêu đơn hàng đang ở trạng thái shipped?")
    assert not shares_content(hypothesis, "Doanh thu theo tháng là bao nhiêu?")
    assert not shares_content(hypothesis, "Đơn nào lớn nhất?")  # one shared word only


def _record(variant, insight, parts=None, questions=None, source="llm", columns=("so_don",)):
    return {"id": "x1", "variant": variant, "model": "m", "question": "Số đơn?", "columns": list(columns),
            "insight": insight, "insight_parts": parts, "insight_source": source, "insight_dropped": 0,
            "next_questions": questions or [], "warnings": [],
            "usage": {"calls": 1, "input_tokens": 10, "output_tokens": 4, "llm_ms": 1.0}}


def test_metrics_on_hand_made_records(cases):
    case = next(item for item in cases if item.id == "in07")
    first = _record("V1", "Đứng đầu là A. Mức khá cao.",
                    {"ket_luan": "Đứng đầu là A.", "phat_hien": ["A chiếm nhiều nhất.", "B thấp."], "luu_y": "",
                     "gia_thuyet": "Nhiều khả năng đơn shipped còn trên đường giao."},
                    ["Đơn shipped còn trên đường giao không?", "Câu hai?", "Câu ba?"])
    first["id"] = "in07"
    second = _record("V1", "Kết quả có so_don cao.", {"ket_luan": "Kết quả có so_don cao.", "phat_hien": [],
                                                      "luu_y": "", "gia_thuyet": ""}, source="facts")
    second["id"] = "in07"
    second["warnings"] = ["lỗi"]
    metrics = compute_metrics([first, second], {"in07": case}, "V1", "m")
    assert metrics["n_scored"] == 2
    assert metrics["fallback_rate"] == 0.5 and metrics["retry_rate"] == 0.0
    assert metrics["llm_warning_rate"] == 0.5
    assert metrics["comparison_rate"] == 0.5  # units: "A chiếm nhiều nhất." yes, "B thấp." no
    assert metrics["raw_column_rate"] == 0.5
    assert metrics["vague_rate"] == 0.5
    assert metrics["hypothesis_rate"] == 0.5 and metrics["hypothesis_checked_rate"] == 1.0
    assert metrics["numbers_ok_rate"] == 1.0  # neither text carries a number


def test_metrics_numbers_check_uses_the_facts(cases):
    case = next(item for item in cases if item.id == "in07")
    facts = compute_facts(case.result, case.plan())
    good = f"Cao nhất là {facts.named['muc_1'].value} với {facts.named['gia_tri_1'].value:,.0f}".replace(",", ".")
    ok = _record("V0", good + ".")
    bad = _record("V0", "Cao nhất với 123456789 đồng.")
    ok["id"] = bad["id"] = "in07"
    metrics = compute_metrics([ok, bad], {"in07": case}, "V0", "m")
    assert metrics["numbers_ok_rate"] == 0.5
    assert metrics["hypothesis_rate"] is None
    assert metrics["comparison_rate_v1"] == 0.0  # V0 counts every sentence
    assert metrics["comparison_rate"] == 1.0  # T53g: "cao nhất" is a comparison


def test_metrics_ignore_records_with_an_error(cases):
    case = cases[0]
    broken = _record("V0", "", source="")
    broken["id"] = case.id
    broken["error"] = "ValueError: x"
    metrics = compute_metrics([broken], {case.id: case}, "V0", "m")
    assert metrics["n"] == 1 and metrics["n_scored"] == 0 and metrics["n_error"] == 1
    assert metrics["fallback_rate"] is None and metrics["mean_input_tokens"] is None


# ---------------------------------------------------------------------------------------------------------------
# 4. the blind sheet

@needs_data
def test_blind_sheet_has_75_unlabelled_insights_and_a_matching_key(cases, catalogs, tmp_path):
    runs = {}
    for variant in ("V0", "V1", "V2"):  # T56b: V3 exists now; the sheet takes any three
        runs[variant] = tmp_path / variant
        run_insight(cases, variant, TextLLM(), Settings(), catalogs, runs[variant], model="fake-model")
    out = tmp_path / "blind"
    key = build_blind(runs, cases, out, seed=7)
    page = (out / "blind.html").read_text(encoding="utf-8")
    assert page.count("class=\"case\"") == 25
    assert page.count("class=\"insight\"") == 75
    assert not re.search(r"V[012]", page)  # no version label
    assert "localStorage" in page and "Tải kết quả" in page
    stored = json.loads((out / "key.json").read_text(encoding="utf-8"))
    assert stored == key and stored["model"] == "fake-model" and stored["seed"] == 7
    assert set(stored["labels"]) == {case.id for case in cases}
    orders = set()
    for case in cases:
        labels = stored["labels"][case.id]
        assert tuple(labels) == BLIND_LABELS and sorted(labels.values()) == ["V0", "V1", "V2"]
        orders.add(tuple(labels.values()))
        section = re.search(rf'<section class="case" id="{case.id}">(.*?)</section>', page, re.S).group(1)
        for label, variant in labels.items():
            block = re.search(rf"<h3>Nhận xét {label}</h3>(.*?)</div></div>", section, re.S).group(1)
            if variant == "V0":
                assert "khá cao" in block
            else:
                assert ("bản hai" in block) == (variant == "V2")
        assert section.count("<tr>") <= 11  # header plus at most 10 rows
    assert len(orders) > 1  # the order is shuffled, not fixed
    again = build_blind(runs, cases, tmp_path / "blind2", seed=7)
    assert again == key  # same seed, same order
    assert build_blind(runs, cases, tmp_path / "blind3", seed=8)["labels"] != key["labels"]


@needs_data
def test_blind_sheet_needs_all_cases_and_one_model(cases, catalogs, tmp_path):
    runs = {variant: tmp_path / variant for variant in ("V0", "V1", "V2")}
    run_insight(cases, "V0", TextLLM(), Settings(), catalogs, runs["V0"], model="a")
    run_insight(cases, "V1", TextLLM(), Settings(), catalogs, runs["V1"], model="b")
    run_insight(cases[:5], "V2", TextLLM(), Settings(), catalogs, runs["V2"], model="a")
    with pytest.raises(ValueError, match="thiếu"):
        build_blind(runs, cases, tmp_path / "out")
    run_insight(cases, "V2", TextLLM(), Settings(), catalogs, runs["V2"], model="a")
    with pytest.raises(ValueError, match="cùng một mô hình"):
        build_blind(runs, cases, tmp_path / "out")
