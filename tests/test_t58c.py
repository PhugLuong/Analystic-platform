"""T58c: the reason for every dropped insight sentence, and the SQL attempts in the ext run records."""
from __future__ import annotations

import json

from test_t57c import CONCLUSION, SCHEMA, kpi_vocab, out, plan_facts, result
from test_t57e import CASES, DATA4, HOLDOUT3, ScriptedLLM, needs_data

from viqa.bench.ext_eval import compute_e2e_metrics, drop_reasons, load_ext_cases, open_catalogs, reason_group, run_e2e
from viqa.config import Settings
from viqa.contracts import AnalysisPlan, Answer, InsightOutputV2
from viqa.insight import (
    _check_parts,
    _keep_supported,
    compute_facts,
    drop_repeated_findings,
    leak_context,
    write_insight_v2,
)
from viqa.insight_v3 import write_insight_v3
from viqa.llm import FakeLLM

QUESTION = "Số yêu cầu theo gói?"
REPEAT = "trùng kết luận"


def _kept(text: str):
    facts = plan_facts(QUESTION)
    drops: list[dict] = []
    kept, count = _keep_supported(text, facts, QUESTION, leak_context(facts, SCHEMA, QUESTION), drops, "phat_hien")
    return kept, count, drops


# ---- 1. _keep_supported -----------------------------------------------------------------------------------------

def test_unknown_number_is_dropped_with_its_reason():
    kept, count, drops = _kept("Gói monthly_subscription có 5.555 yêu cầu.")
    assert kept == "" and count == 1
    assert drops == [{"part": "phat_hien", "reason": "số không có trong dữ kiện",
                      "text": "Gói monthly_subscription có 5.555 yêu cầu."}]


def test_foreign_item_name_is_dropped_with_its_reason():
    kept, count, drops = _kept("Gói annual_subscription có 79 yêu cầu.")
    assert kept == "" and count == 1
    assert drops[0]["reason"].startswith("tên mục không có trong kết quả") and drops[0]["part"] == "phat_hien"


def test_valid_sentence_is_not_recorded():
    kept, count, drops = _kept("Gói monthly_subscription có 79 yêu cầu.")
    assert kept and count == 0 and drops == []


def test_no_list_given_still_works():
    facts = plan_facts(QUESTION)
    assert _keep_supported("Có 5.555 yêu cầu.", facts, QUESTION)[1] == 1


# ---- 2. hypothesis ----------------------------------------------------------------------------------------------

def test_hypothesis_with_a_digit_is_recorded():
    facts = plan_facts(QUESTION)
    reply = InsightOutputV2(ket_luan="Gói monthly_subscription có 79 yêu cầu.", phat_hien=[], luu_y="",
                            gia_thuyet="Có thể do 2 đợt khuyến mãi.", next_questions=["Q1", "Q2", "Q3"])
    drops: list[dict] = []
    parts, dropped = _check_parts(reply, facts, QUESTION, leak_context(facts, SCHEMA, QUESTION), drops)
    assert parts["gia_thuyet"] == "" and dropped == 1
    assert drops == [{"part": "gia_thuyet", "reason": "giả thuyết có chữ số", "text": "Có thể do 2 đợt khuyến mãi."}]


# ---- 3. repeated finding ----------------------------------------------------------------------------------------

def test_repeated_finding_is_recorded_as_repeat():
    parts = {"ket_luan": CONCLUSION, "phat_hien": ["Tổng điện năng tiêu thụ là 13.101,42 kWh."], "luu_y": "",
             "gia_thuyet": ""}
    drops: list[dict] = []
    kept, _ = drop_repeated_findings(parts, drops)
    assert kept["phat_hien"] == []
    assert drops == [{"part": "phat_hien", "reason": REPEAT, "text": "Tổng điện năng tiêu thụ là 13.101,42 kWh."}]


# ---- 4. whole writers: the count convention ---------------------------------------------------------------------

def _counted(drops: list[dict]) -> int:
    """`insight_dropped` counts every entry except the repeated findings."""
    return sum(1 for drop in drops if drop["reason"] != REPEAT)


def test_v3_drops_match_dropped_count():
    facts = plan_facts(QUESTION)
    reply = InsightOutputV2(
        ket_luan="Gói monthly_subscription có 79 yêu cầu.",
        phat_hien=["Gói annual_subscription có 79 yêu cầu.", "Gói monthly_subscription có 5.555 yêu cầu."],
        luu_y="Có 7.777 gói bị lỗi.", gia_thuyet="Có thể do 2 đợt khuyến mãi.", next_questions=["Q1", "Q2", "Q3"])
    insight = write_insight_v3(FakeLLM([reply]), QUESTION, facts, SCHEMA, "", None, [], kpi_vocab(facts))
    assert insight.source == "llm" and insight.dropped == 4
    assert len(insight.drops) == insight.dropped == _counted(insight.drops)
    assert {drop["part"] for drop in insight.drops} == {"phat_hien", "luu_y", "gia_thuyet"}


def test_v2_drops_match_dropped_count():
    facts = plan_facts(QUESTION)
    reply = InsightOutputV2(ket_luan="Gói monthly_subscription có 79 yêu cầu.", phat_hien=["Có 5.555 yêu cầu."],
                            luu_y="", gia_thuyet="Do 3 lý do.", next_questions=["Q1", "Q2", "Q3"])
    insight = write_insight_v2(FakeLLM([reply]), QUESTION, facts, SCHEMA)
    assert insight.dropped == 2 and len(insight.drops) == 2


def test_v3_repeat_is_in_drops_but_not_in_the_count():
    data = result([("energy", "DOUBLE")], [[13101.42]])
    facts = compute_facts(data, AnalysisPlan(answer_shape="single_value", metrics=["tổng điện năng tiêu thụ"]), "q")
    reply = out(CONCLUSION, ["Tổng điện năng tiêu thụ là 13.101,42 kWh."])
    insight = write_insight_v3(FakeLLM([reply]), "q", facts, SCHEMA, "", None, [], kpi_vocab(facts))
    assert insight.dropped == 0
    assert [drop["reason"] for drop in insight.drops] == [REPEAT]


def test_conclusion_fallback_is_recorded_with_the_last_message():
    facts = plan_facts(QUESTION)
    bad = out("Gói monthly_subscription có 5.555 yêu cầu.")
    for writer, extra in ((write_insight_v2, ()), (write_insight_v3, ([], kpi_vocab(facts)))):
        args = (QUESTION, facts, SCHEMA, "", None, *extra)
        insight = writer(FakeLLM([bad, bad]), *args)
        assert insight.source == "facts"
        assert len(insight.drops) == 1 and insight.drops[0]["part"] == "ket_luan"
        assert "5.555" in insight.drops[0]["reason"] and insight.drops[0]["text"] == bad.ket_luan


def test_clean_answer_has_no_drops():
    facts = plan_facts(QUESTION)
    insight = write_insight_v3(FakeLLM([out("Gói monthly_subscription có 79 yêu cầu.")]), QUESTION, facts, SCHEMA,
                               "", None, [], kpi_vocab(facts))
    assert insight.drops == [] and insight.dropped == 0


def test_answer_has_insight_drops_default_empty():
    assert Answer(question="q").insight_drops == []


# ---- 5. ext_eval ------------------------------------------------------------------------------------------------

def test_reason_groups_merge_the_names():
    assert reason_group("tên mục không có trong kết quả Hanoi") == "tên mục không có trong kết quả"
    assert reason_group("tên mục không có trong kết quả Saigon") == "tên mục không có trong kết quả"
    assert reason_group("số không có trong dữ kiện") == "số không có trong dữ kiện"
    assert reason_group("tên cột thô order_id") == "tên cột thô"


def test_metrics_have_drop_reasons():
    def drop(reason: str) -> dict:
        return {"part": "phat_hien", "reason": reason, "text": "x"}

    def item(drops: list[dict]) -> dict:
        return {"insight_source": "llm", "insight_drops": drops, "numbers_hits": 1, "numbers_total": 1,
                "usage": {"calls": 1}}

    records = [{"id": "a", "variants": {"V3": item([drop("tên mục không có trong kết quả A"), drop(REPEAT)])}},
               {"id": "b", "variants": {"V3": item([drop("tên mục không có trong kết quả B")])}},
               {"id": "c", "variants": {"V3": {"error": "boom"}}}]
    metrics = compute_e2e_metrics(records, ["V3"], "fake")
    assert metrics["variants"]["V3"]["drop_reasons"] == {"tên mục không có trong kết quả": 2, REPEAT: 1}
    assert drop_reasons([]) == {}


@needs_data
def test_e2e_records_attempts_and_drops(tmp_path):
    cases = [case for case in load_ext_cases(CASES) if case.id in {"k05", "k20"}]
    llm = ScriptedLLM({case.question: case.gold_sql for case in cases})
    settings = Settings(planner=False, knowledge=False, insight=True, clarify=False, max_repairs=1)
    catalogs = open_catalogs(cases, DATA4 / "db", HOLDOUT3)
    run = tmp_path / "run"
    try:
        metrics = run_e2e(cases, ["V0", "V2"], llm, settings, catalogs, run, model="fake")
    finally:
        for catalog in catalogs.values():
            catalog.close()
    records = [json.loads(line) for line in (run / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    for record in records:
        assert record["attempts"] and set(record["attempts"][0]) == {
            "sql", "stage", "error", "shape_rejected", "lint_rejected"}
        assert record["attempts"][0]["sql"]
        for variant in record["variants"].values():
            assert isinstance(variant["insight_drops"], list)
    on_disk = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
    assert all(isinstance(on_disk["variants"][name]["drop_reasons"], dict) for name in ("V0", "V2"))
    assert metrics["variants"]["V2"]["drop_reasons"] == on_disk["variants"]["V2"]["drop_reasons"]
