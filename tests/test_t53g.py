"""T53g: a checkable hypothesis, no copying of sample cards, a leaner fact pack and the new metrics."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from viqa.bench.insight_eval import (
    COMPARISON_WORDS_V1,
    compute_metrics,
    has_comparison,
    has_comparison_v1,
    load_insight_cases,
    recompute_metrics,
)
from viqa.contracts import AnalysisPlan, ColumnInfo, ExecutionResult, InsightOutputV2, SchemaContext, TableInfo
from viqa.insight import (
    EXTERNAL_FACTORS,
    _tables,
    compute_facts,
    external_factors,
    hypothesis_overlap,
    is_yes_no,
    schema_vocabulary,
    write_insight_v2,
)
from viqa.knowledge.styles import default_bank
from viqa.llm import FakeLLM

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "bench" / "insight" / "cases.yaml"
RUNS = ROOT / "runs" / "insight"
QUESTION = "Số đơn theo trạng thái"
CONCLUSION = "Delivered dẫn đầu về số đơn với 96.478, chiếm 97,0% trong tổng 99.441."
STATUS = [["delivered", 96478], ["shipped", 1107], ["canceled", 625], ["unavailable", 609], ["invoiced", 314],
          ["processing", 301], ["created", 5], ["approved", 2]]


def result(columns, rows):
    return ExecutionResult(columns=[name for name, _ in columns], column_types=[dtype for _, dtype in columns],
                           rows=rows, row_count=len(rows))


def plan(shape="ranking", metrics=None):
    return AnalysisPlan(answer_shape=shape, metrics=metrics or [])  # type: ignore[arg-type]


def schema(*columns: tuple[str, str]) -> SchemaContext:
    infos = [ColumnInfo(name=name, dtype="VARCHAR", description_vi=meaning) for name, meaning in columns]
    return SchemaContext(tables=[TableInfo(name="orders", columns=infos, description_vi="Đơn hàng.")])


def facts_of():
    data = result([("trang_thai", "VARCHAR"), ("so_don", "BIGINT")], STATUS)
    return compute_facts(data, plan(metrics=["số đơn"]))


def run(output: InsightOutputV2, context: SchemaContext, cards=None):
    insight = write_insight_v2(FakeLLM([output]), QUESTION, facts_of(), context, "số đơn", None, cards or [])
    return insight


def out(gia_thuyet: str, questions: list[str] | None = None) -> InsightOutputV2:
    return InsightOutputV2(ket_luan=CONCLUSION, phat_hien=[], luu_y="", gia_thuyet=gia_thuyet,
                           next_questions=questions or ["Q1", "Q2", "Q3"])


def value(facts, key):
    return facts.named[key].value


# ---- A. tables with meanings --------------------------------------------------------------------------------------

def test_tables_list_the_vietnamese_meaning_of_each_column():
    context = SchemaContext(tables=[TableInfo(name="orders", description_vi="Đơn hàng của khách.", columns=[
        ColumnInfo(name="order_id", dtype="VARCHAR", description_vi="Mã đơn hàng."),
        ColumnInfo(name="status", dtype="VARCHAR", description_vi="Trạng thái đơn (tri thức chung)"),
        ColumnInfo(name="note", dtype="VARCHAR", description_vi='Cột "note"'),
        ColumnInfo(name="detail", dtype="VARCHAR", description_vi="x" * 80),
        ColumnInfo(name="plain", dtype="VARCHAR")])])
    text = _tables(context)
    assert text.startswith("- orders — Đơn hàng của khách.: order_id (Mã đơn hàng.), status (Trạng thái đơn), note, ")
    assert "detail (" + "x" * 49 + "…)" in text and text.endswith(", plain")


def test_a_table_lists_at_most_15_columns():
    columns = [ColumnInfo(name=f"c{index}", dtype="INTEGER") for index in range(20)]
    text = _tables(SchemaContext(tables=[TableInfo(name="t", columns=columns)]))
    assert text == "- t: " + ", ".join(f"c{index}" for index in range(15))


def test_the_prompt_heading_says_only_these_factors_can_be_checked():
    prompt = (ROOT / "src/viqa/prompts/insight_v2.md").read_text("utf-8")
    assert "Các bảng và cột của dữ liệu (chỉ các yếu tố này mới kiểm chứng được):" in prompt
    assert ("Giả thuyết phải nêu một yếu tố có cột tương ứng trong danh sách bảng và cột ở trên (ví dụ danh mục, "
            "khu vực, thời gian giao hàng, phương thức thanh toán, nhóm khách). Không dùng yếu tố ngoài dữ liệu "
            "(khuyến mãi, chính sách, chiến lược, marketing, quảng cáo, đối thủ, cạnh tranh, thời tiết, kinh tế, "
            "dịch bệnh, tâm lý) trừ khi danh sách có cột tương ứng. Không chép nguyên văn giả thuyết hay câu nào "
            "của thẻ mẫu; thẻ chỉ cho thấy cách lập luận.") in prompt
    assert ("Câu kiểm chứng là câu hỏi phân tích (bao nhiêu, thế nào, theo …, so sánh …), không phải câu hỏi "
            "có/không về nguyên nhân.") in prompt


# ---- B. checkable hypotheses -------------------------------------------------------------------------------------

def test_a_hypothesis_about_marketing_is_dropped_but_a_schema_column_allows_it():
    bare = schema(("order_id", "Mã đơn hàng."), ("trang_thai", "Trạng thái đơn."))
    questions = ["Số đơn theo từng tháng?", "Q2", "Q3"]
    dropped = run(out("Có thể do chiến lược marketing của cửa hàng.", questions), bare)
    assert dropped.parts["gia_thuyet"] == "" and dropped.dropped == 1
    assert dropped.next_questions == questions and "Giả thuyết" not in dropped.text
    with_column = schema(("order_id", "Mã đơn hàng."), ("khuyen_mai", "Mức giảm giá"))
    kept = run(out("Có thể do khuyến mãi của một số đơn.", questions), with_column)
    assert kept.parts["gia_thuyet"] == "Có thể do khuyến mãi của một số đơn." and kept.dropped == 0


def test_the_first_next_question_with_an_outside_factor_also_drops_the_hypothesis():
    context = schema(("order_id", "Mã đơn hàng."))
    insight = run(out("Có thể do nhóm khách khác nhau.", ["Đối thủ cạnh tranh ảnh hưởng thế nào?", "Q2", "Q3"]),
                  context)
    assert insight.parts["gia_thuyet"] == "" and insight.dropped == 1
    assert insight.next_questions[0] == "Đối thủ cạnh tranh ảnh hưởng thế nào?"


def test_external_factors_match_with_and_without_diacritics():
    vocabulary = schema_vocabulary(schema(("khuyen_mai", "")))
    assert external_factors("Do khuyến mãi.", vocabulary) == []
    assert external_factors("Do chinh sach hoàn trả và thời tiết.", vocabulary) == ["chinh sach", "thoi tiet"]
    assert external_factors("Do nhóm khách khu vực khác.", vocabulary) == []
    assert "marketing" in EXTERNAL_FACTORS and "tâm lý" in EXTERNAL_FACTORS and "tam ly" in EXTERNAL_FACTORS


def test_a_hypothesis_close_to_a_sample_card_is_dropped_and_a_different_one_kept():
    bank = default_bank()
    t01 = bank.get("ban_le/t01")
    assert t01 is not None
    context = schema(("order_id", "Mã đơn hàng."), ("khuyen_mai", "Khuyến mãi"))
    copy = run(out("Đỉnh cuối năm thường gắn với mùa mua sắm và khuyến mãi."), context, [t01])
    assert copy.parts["gia_thuyet"] == "" and copy.dropped == 1
    other = run(out("Đơn bị hủy có thể tập trung ở một nhóm khách."), context, [t01])
    assert other.parts["gia_thuyet"] == "Đơn bị hủy có thể tập trung ở một nhóm khách." and other.dropped == 0
    assert hypothesis_overlap("{ty_trong_1} thấp hơn", "{muc_1} thấp hơn") == 1.0


def test_a_yes_no_first_question_goes_last_when_the_hypothesis_is_dropped():
    context = schema(("order_id", "Mã đơn hàng."))
    questions = ["Có thể nào do khu vực không?", "Số đơn theo tháng?", "Số đơn theo khu vực?"]
    dropped = run(out("Có thể do chiến lược giá.", questions), context)
    assert dropped.next_questions == [questions[1], questions[2], questions[0]]
    kept = run(out("Có thể do nhóm khách.", questions), context)  # nothing dropped: the order is kept
    assert kept.next_questions == questions
    plain = run(out("", questions), context)  # no hypothesis written: nothing to demote
    assert plain.next_questions == questions


def test_is_yes_no():
    for yes in ("Có thể nào do giá không?", "Doanh thu có tăng không?", "Có phải do mùa vụ không?",
                "Có thể nào đơn hủy cao hơn?"):
        assert is_yes_no(yes)
    for analytic in ("Số đơn theo tháng là bao nhiêu?", "Những danh mục nào không có doanh thu?",
                     "Có bao nhiêu khách quay lại?", "So sánh doanh thu theo khu vực"):
        assert not is_yes_no(analytic)


# ---- C. leaner fact pack -----------------------------------------------------------------------------------------

def test_lan_1_cuoi_is_not_made_above_20():
    rows = [["a", 3000], ["b", 400], ["c", 200], ["d", 100]]  # first over last = 30
    facts = compute_facts(result([("nhom", "VARCHAR"), ("so_don", "BIGINT")], rows), plan(metrics=["số đơn"]))
    assert "lan_1_cuoi" not in facts.named
    edge = compute_facts(result([("nhom", "VARCHAR"), ("so_don", "BIGINT")],
                                [["a", 2000], ["b", 400], ["c", 200], ["d", 100]]), plan(metrics=["số đơn"]))
    assert value(edge, "lan_1_cuoi") == 20.0


def test_lan_1_tb_needs_four_items_and_ty_le_chenh_stays_below_95():
    three = compute_facts(result([("nhom", "VARCHAR"), ("so_don", "BIGINT")], [["a", 900], ["b", 50], ["c", 50]]),
                          plan(metrics=["số đơn"]))
    assert "lan_1_tb" not in three.named
    four = compute_facts(result([("nhom", "VARCHAR"), ("so_don", "BIGINT")],
                                [["a", 900], ["b", 50], ["c", 30], ["d", 20]]), plan(metrics=["số đơn"]))
    assert "lan_1_tb" in four.named
    assert "ty_le_chenh" not in four.named  # (900 - 20) / 900 = 97,8
    mild = compute_facts(result([("nhom", "VARCHAR"), ("so_don", "BIGINT")], [["a", 100], ["b", 90], ["c", 60]]),
                         plan(metrics=["số đơn"]))
    assert 0 < value(mild, "ty_le_chenh") < 95


def test_chenh_1_2_is_left_out_when_lan_1_2_says_it():
    rows = [["a", 600], ["b", 100], ["c", 90], ["d", 80]]
    facts = compute_facts(result([("nhom", "VARCHAR"), ("so_don", "BIGINT")], rows), plan(metrics=["số đơn"]))
    assert "lan_1_2" in facts.named and "chenh_1_2" not in facts.named
    close = compute_facts(result([("nhom", "VARCHAR"), ("so_don", "BIGINT")], [["a", 105], ["b", 100], ["c", 90]]),
                          plan(metrics=["số đơn"]))
    assert "lan_1_2" not in close.named and "chenh_1_2" in close.named


# ---- D. metrics --------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def cases():
    return {case.id: case for case in load_insight_cases(CASES)}


def test_the_comparison_list_grows_and_v1_stays():
    assert not has_comparison_v1("Quận 1 là nơi bán cao nhất.") and has_comparison("Quận 1 là nơi bán cao nhất.")
    assert has_comparison("Đơn trung bình kém hơn tháng trước.") and has_comparison("Đỉnh vào tháng 11.")
    assert has_comparison_v1("Doanh thu tăng.") and COMPARISON_WORDS_V1[0] == "chiếm"
    assert not has_comparison("Có 8 nhóm hàng.")


def test_the_new_rates_on_sample_strings(cases):
    def record(case_id, hypothesis, questions):
        return {"id": case_id, "variant": "V2", "model": "m", "workspace": "olist", "question": "q", "columns": [],
                "insight": "Doanh thu cao nhất.", "insight_parts": {"gia_thuyet": hypothesis, "phat_hien": []},
                "insight_source": "llm", "insight_dropped": 0, "next_questions": questions, "warnings": [],
                "usage": {"input_tokens": 1, "output_tokens": 1, "calls": 1}}

    copy = "Đỉnh cuối năm thường gắn với mùa mua sắm và khuyến mãi."
    records = [record("in01", copy, ["Có thể nào do mùa vụ không?", "b", "c"]),
               record("in02", "Do chiến lược marketing của cửa hàng.", ["Số đơn theo tháng?", "b", "c"]),
               record("in03", "Do nhóm khách ở khu vực khác nhau.", ["Số đơn theo khu vực?", "b", "c"]),
               record("in04", "", ["Doanh thu có tăng không?", "b", "c"])]
    metrics = compute_metrics(records, cases, "V2", "m", None, {"olist": "don hang khach hang khu vuc"})
    assert metrics["card_copy_rate"] == 0.25
    assert metrics["external_hypothesis_rate"] == 0.5  # the copy talks about khuyến mãi too
    assert metrics["yes_no_verify_rate"] == 0.5
    assert "comparison_rate_v1" in metrics


def test_insight_metrics_runs_on_an_old_run(cases, tmp_path):
    old = RUNS / "mistral-small-3.2_V2_r3"
    if not (old / "cases.jsonl").exists():
        pytest.skip("no stored run")
    run_dir = tmp_path / "run"
    shutil.copytree(old, run_dir)
    metrics = recompute_metrics(run_dir, list(cases.values()))
    for key in ("comparison_rate", "comparison_rate_v1", "card_copy_rate", "external_hypothesis_rate",
                "yes_no_verify_rate"):
        assert metrics[key] is not None
    assert metrics["comparison_rate"] >= metrics["comparison_rate_v1"]
    assert json.loads((run_dir / "metrics.json").read_text("utf-8"))["card_copy_rate"] == metrics["card_copy_rate"]
