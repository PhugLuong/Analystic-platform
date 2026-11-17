"""T53f: prompt wording after round 2, item names kept in the fallback, and the two new metrics."""
from __future__ import annotations

from pathlib import Path

import pytest

from viqa.bench.insight_eval import (
    compute_metrics,
    has_label_changed,
    has_pp_misuse,
    item_names,
    load_insight_cases,
    pp_allowed,
)
from viqa.contracts import AnalysisPlan, ExecutionResult
from viqa.insight import compute_facts
from viqa.insight_fallback import fallback_text

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "bench" / "insight" / "cases.yaml"


def result(columns, rows):
    return ExecutionResult(columns=[name for name, _ in columns], column_types=[dtype for _, dtype in columns],
                           rows=rows, row_count=len(rows))


@pytest.fixture(scope="module")
def cases():
    return {case.id: case for case in load_insight_cases(CASES)}


def pack(cases, case_id):
    case = cases[case_id]
    return compute_facts(case.result, case.plan(), case.question)


def test_the_prompt_has_the_new_sentences():
    text = (ROOT / "src/viqa/prompts/insight_v2.md").read_text("utf-8")
    assert ("Tên mục dữ liệu (giá trị như health_beauty, SP, Tối) thì chép nguyên văn như trong dữ kiện: "
            "không viết hoa, không bỏ dấu gạch dưới, không dịch.") in text
    assert ("Không viết lưu ý để khen tính hợp lệ của phép so sánh, và không lặp lại kết luận; "
            "nếu không có giới hạn thì để chuỗi rỗng.") in text
    assert ("Câu kiểm chứng giả thuyết phải trả lời được bằng các bảng và cột đã cho; "
            "nếu giả thuyết không kiểm chứng được bằng dữ liệu thì bỏ giả thuyết.") in text
    assert ("Chỉ dùng 'điểm phần trăm' khi dữ kiện có khóa `chenh_diem_pt…`; mọi thay đổi khác viết bằng '%'. "
            "Chênh lệch của điểm đánh giá hay giá trị trung bình thì viết bằng đơn vị của chỉ số "
            "(ví dụ 0,45 điểm), không quy ra phần trăm.") in text


def test_the_fallback_keeps_item_names_and_capitalises_period_labels(cases):
    in05 = fallback_text(pack(cases, "in05"), "ranking")
    assert in05["ket_luan"].startswith("Mục office_furniture có điểm đánh giá trung bình thấp nhất")
    assert fallback_text(pack(cases, "in15"), "trend")["ket_luan"].startswith("Số đơn ")
    rows = [["2018-08", 10], ["2018-09", 12]]
    facts = compute_facts(result([("thang", "VARCHAR"), ("so_don", "BIGINT")], rows), AnalysisPlan(
        answer_shape="comparison", metrics=["số đơn"]))  # type: ignore[arg-type]
    texts = fallback_text(facts, "comparison")
    assert texts["ket_luan"].startswith("Tháng 9/2018 ")


def test_item_names_in_a_capitalised_item_are_not_prefixed():
    data = result([("nhom", "VARCHAR"), ("so_don", "BIGINT")], [["SP", 50], ["HN", 30], ["DN", 10], ["HP", 5]])
    parts = fallback_text(compute_facts(data, AnalysisPlan(answer_shape="ranking", metrics=["số đơn"])), "ranking")  # type: ignore[arg-type]
    assert parts["ket_luan"].startswith("SP ")


def test_label_changed_metric_on_sample_strings():
    data = result([("nhom", "VARCHAR"), ("diem", "DOUBLE")], [["health_beauty", 4.1], ["office_furniture", 3.6],
                                                              ["SP", 3.9]])
    names = item_names(data)
    assert names == ["health_beauty", "office_furniture"]
    assert has_label_changed("Health_beauty dẫn đầu.", names)
    assert has_label_changed("Office furniture thấp nhất.", names)
    assert has_label_changed("health beauty dẫn đầu.", names)
    assert not has_label_changed("health_beauty dẫn đầu, SP thấp nhất.", names)
    assert not has_label_changed("SP dẫn đầu.", names)


def test_pp_misuse_metric(cases):
    assert has_pp_misuse("Số đơn giảm 10,4 điểm phần trăm.", False)
    assert not has_pp_misuse("Số đơn giảm 10,4%.", False)
    assert not has_pp_misuse("Tỷ lệ giảm 1,05 điểm phần trăm.", True)
    assert not pp_allowed({"facts": ["Số đơn giảm 10,4%."]}, None)
    assert pp_allowed({"facts": ["giảm 1,05 điểm phần trăm."]}, None)
    in20, in15 = pack(cases, "in20"), pack(cases, "in15")
    assert pp_allowed({}, in20) and not pp_allowed({}, in15)


def test_the_new_rates_in_compute_metrics(cases):
    def record(case_id, text, facts=None):
        return {"id": case_id, "variant": "V2", "model": "m", "question": cases[case_id].question, "columns": [],
                "insight": text, "insight_parts": None, "insight_source": "llm", "insight_dropped": 0,
                "next_questions": [], "warnings": [], "facts": facts,
                "usage": {"input_tokens": 1, "output_tokens": 1, "calls": 1}}

    records = [record("in15", "Số đơn giảm 10,4 điểm phần trăm."), record("in05", "Office furniture thấp nhất."),
               record("in20", "Tỷ lệ hủy giảm 1,05 điểm phần trăm.")]
    metrics = compute_metrics(records, cases, "V2", "m")
    assert metrics["pp_misuse_rate"] == pytest.approx(1 / 3, abs=1e-3)
    assert metrics["label_changed_rate"] == pytest.approx(1 / 3, abs=1e-3)
