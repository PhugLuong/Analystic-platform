"""T53b: style cards, the analyst's parts, the per-sentence number check with one rewrite, and the stored parts."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_api_app import create_session, events, make_client
from viqa.api.devfake import ScriptedLLM
from viqa.config import Settings
from viqa.contracts import AnalysisPlan, ExecutionResult, InsightOutput, InsightOutputV2, SQLCandidate
from viqa.insight import (
    HYPOTHESIS_LABEL,
    compose_text,
    compute_facts,
    display_names,
    keyed_facts,
    split_sentences,
    write_insight,
    write_insight_v2,
)
from viqa.knowledge.model import KnowledgeError
from viqa.knowledge.styles import FACT_KEYS, StyleBank, style_cards_block
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline

RANKING_SQL = ("SELECT p.product_name, COUNT(*) AS so_lan FROM order_products op "
               "JOIN products p ON p.product_id = op.product_id GROUP BY 1 ORDER BY 2 DESC")
QUESTION = "Số đơn theo trạng thái"
STATUS = [["delivered", 96478], ["shipped", 1107], ["canceled", 625], ["unavailable", 609], ["invoiced", 314],
          ["processing", 301], ["created", 5], ["approved", 2]]
CONCLUSION = "Delivered dẫn đầu về số đơn với 96.478, chiếm 97,0% trong tổng 99.441."
FINDING = "Delivered gấp 87,15 lần shipped (1.107)."
HYPOTHESIS = "Nhiều khả năng đơn shipped là đơn đang trên đường giao ở cuối kỳ dữ liệu."


def result(columns: list[tuple[str, str]], rows: list[list[object]]) -> ExecutionResult:
    return ExecutionResult(columns=[name for name, _ in columns], column_types=[dtype for _, dtype in columns],
                           rows=rows, row_count=len(rows))


def status_facts():
    data = result([("trang_thai", "VARCHAR"), ("so_don", "BIGINT")], STATUS)
    return compute_facts(data, AnalysisPlan(answer_shape="ranking", metrics=["số đơn"]))


def output(ket_luan: str = CONCLUSION, phat_hien: list[str] | None = None, luu_y: str = "", gia_thuyet: str = "",
           next_questions: list[str] | None = None) -> InsightOutputV2:
    return InsightOutputV2(ket_luan=ket_luan, phat_hien=[FINDING] if phat_hien is None else phat_hien, luu_y=luu_y,
                           gia_thuyet=gia_thuyet, next_questions=next_questions or ["Q1", "Q2", "Q3"])


def card_yaml(cards: str, sources: str = "  s:\n    url: https://example.org\n    license: CC0\n") -> str:
    return f"sources:\n{sources}placeholders: x\ncards:\n{cards}"


def card(card_id: str = "x1", shape: str = "trend", question: str = "Doanh thu theo tháng?",
         ket_luan: str = "Doanh thu tăng {ty_le_thay_doi}%.", source: str = "s", extra: str = "") -> str:
    return (f"- id: {card_id}\n  shape: {shape}\n  source: {source}\n  question: {question}\n"
            f"  ket_luan: \"{ket_luan}\"\n{extra}")


def bank_from(tmp_path: Path, *cards: str) -> StyleBank:
    (tmp_path / "t.yaml").write_text(card_yaml("".join(cards)), encoding="utf-8")
    return StyleBank(tmp_path)


@pytest.fixture(scope="module")
def bank() -> StyleBank:
    return StyleBank()


# ---------------------------------------------------------------------------------------------------- the bank

def test_the_builtin_bank_has_33_cards_over_the_six_shapes(bank: StyleBank) -> None:
    assert len(bank.items) == 33 and len({card.id for card in bank.items}) == 33
    assert {card.shape for card in bank.items} == {"single_value", "ranking", "list", "trend", "comparison", "other"}
    assert all(card.source in bank.sources and card.cau_hoi_tiep for card in bank.items)
    assert bank.version() == StyleBank().version()


def test_a_number_outside_a_blank_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(KnowledgeError, match="số ngoài chỗ trống"):
        bank_from(tmp_path, card(ket_luan="Doanh thu tăng 12% so với tháng trước."))
    bank_from(tmp_path, card(question="Doanh thu năm 2024?", ket_luan="Năm 2024 doanh thu tăng {ty_le_thay_doi}%."))
    bank_from(tmp_path, card(extra="  cau_hoi_tiep: [\"Top 5 tháng?\"]\n"))  # numbers are free in follow-up questions


def test_an_unknown_blank_key_or_a_bad_field_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(KnowledgeError, match="khóa chỗ trống lạ"):
        bank_from(tmp_path, card(ket_luan="Doanh thu tăng {abc}%."))
    with pytest.raises(KnowledgeError, match="shape"):
        bank_from(tmp_path, card(shape="pie"))
    with pytest.raises(KnowledgeError, match="source"):
        bank_from(tmp_path, card(source="nowhere"))
    with pytest.raises(KnowledgeError, match="id bị trùng"):
        bank_from(tmp_path, card("a"), card("a"))
    with pytest.raises(KnowledgeError, match="danh sách chuỗi"):
        bank_from(tmp_path, card(extra="  phat_hien: just a string\n"))
    assert "ty_le_thay_doi" in FACT_KEYS and "abc" not in FACT_KEYS


def test_search_gives_the_two_cards_of_the_shape_closest_to_the_question(bank: StyleBank) -> None:
    found = bank.search("Số đơn hàng theo tháng", "trend")
    assert len(found) == 2 and {card.shape for card in found} == {"trend"}
    assert found[0].id == "ban_le/t02"  # "Số đơn hàng theo tháng?" is a sample question of its own
    assert bank.search("Số đơn hàng theo tháng", "trend") == found  # deterministic
    # a ranking-like question must not pull ranking cards when the plan says trend
    assert {card.shape for card in bank.search("10 sản phẩm có doanh thu cao nhất", "trend")} == {"trend"}
    assert {card.shape for card in bank.search("Doanh thu theo tháng", "ranking")} == {"ranking"}


def test_search_tops_up_from_other_when_the_shape_has_too_few_cards(tmp_path: Path) -> None:
    small = bank_from(tmp_path, card("l1", "list", "Số đơn theo trạng thái?"),
                      card("o1", "other", "Phân bố giá trị đơn?"), card("o2", "other", "Danh sách đơn lớn?"),
                      card("t1", "trend", "Doanh thu theo tháng?"))
    found = small.search("Số đơn theo trạng thái", "list")
    assert [card.id for card in found] == ["t/l1", "t/o2"]  # the "other" card closest to the question comes first
    assert [card.id for card in small.search("zzz", "list")] == ["t/l1", "t/o1"]  # no similarity: ties go by id
    assert [card.id for card in small.search("x", "list", k=1)] == ["t/l1"]
    assert small.search("x", "list", k=0) == []


def test_search_uses_the_vectors_when_attached_and_stays_deterministic(tmp_path: Path) -> None:
    class FakeVectors:
        def __init__(self) -> None:
            self.synced: list[str] = []

        def sync(self, items, scope, text):
            self.synced = [text(item) for item in items]
            return len(self.synced)

        def search(self, query, tier, k):
            assert tier == "style"
            return [("t/t2", 0.9), ("t/t1", 0.5)][:k]

    small = bank_from(tmp_path, card("t1", "trend", "Doanh thu theo tháng?"),
                      card("t2", "trend", "Số đơn theo tuần?"), card("r1", "ranking", "Top sản phẩm?"))
    fake = FakeVectors()
    assert small.attach_vectors(fake) == 3 and fake.synced[0] == "Doanh thu theo tháng?"  # type: ignore[arg-type]
    assert [card.id for card in small.search("doanh thu theo tháng", "trend")] == ["t/t2", "t/t1"]


# ---------------------------------------------------------------------------------------------------- the prompt

def test_the_prompt_has_keyed_facts_two_cards_and_the_hypothesis_rule(catalog, bank: StyleBank) -> None:
    llm = FakeLLM([output()])
    cards = bank.search(QUESTION, "list")
    write_insight_v2(llm, QUESTION, status_facts(), catalog.schema_context(), "số đơn, trạng thái", None, cards)
    system = llm.calls[0][0]["content"]
    assert system.startswith("Bạn là chuyên viên phân tích dữ liệu bán lẻ, viết nhận xét cho quản lý cửa hàng.")
    assert "- metric_vi = số đơn, trạng thái — " in system
    assert "- muc_1 = delivered — Mục xếp thứ 1: delivered." in system
    assert "- ty_trong_1 = 97,0 — delivered chiếm 97,0% tổng." in system
    assert system.count("Câu hỏi mẫu:") == 2 and "{ty_trong_1}" in system and "{muc_1}" in system
    assert "Chỗ trống {khóa} nghĩa là lấy đúng giá trị của khóa đó trong dữ kiện" in system
    assert "gia_thuyet: tối đa 1 câu" in system and "không chứa con số" in system
    assert "câu đầu tiên phải là câu kiểm chứng giả thuyết" in system
    assert llm.calls[0][1] == {"role": "user", "content": QUESTION}


def test_without_cards_the_prompt_has_no_card_block(catalog) -> None:
    llm = FakeLLM([output()])
    write_insight_v2(llm, QUESTION, status_facts(), catalog.schema_context(), "số đơn", None, [])
    assert "Câu hỏi mẫu" not in llm.calls[0][0]["content"] and "Chỗ trống" not in llm.calls[0][0]["content"]
    assert style_cards_block([]) == ""


def test_display_names_come_from_the_plan_or_the_column_names() -> None:
    plan = AnalysisPlan(metrics=["số đơn"], dimensions=["trạng thái"])
    assert display_names(["trang_thai", "so_don"], plan) == "số đơn, trạng thái"
    assert display_names(["trang_thai", "so_don"], None) == "trang thai, so don"
    names = display_names(["trang_thai", "so_don"], None)
    assert "- metric_vi = trang thai, so don" in keyed_facts(status_facts(), names)


def test_the_card_flags_switch_cards_on_and_off_in_the_pipeline(catalog) -> None:
    def system_prompt(**flags: bool) -> str:
        llm = FakeLLM([SQLCandidate(sql=RANKING_SQL), output(CONCLUSION)])
        settings = Settings(planner=False, knowledge=False, insight=True, insight_style=True, **flags)
        list(Pipeline(catalog, llm, settings).stream("Sản phẩm nào được đặt nhiều nhất?"))
        return llm.calls[-1][0]["content"]

    assert "Câu hỏi mẫu" in system_prompt(insight_cards=True)
    assert "Câu hỏi mẫu" not in system_prompt(insight_cards=False)


# ---------------------------------------------------------------------------------------------------- the check

def test_split_sentences_keeps_decimals_whole() -> None:
    assert split_sentences("A có 1.234,5 đơn. B có 2,5; C có 7.") == ["A có 1.234,5 đơn.", "B có 2,5;", "C có 7."]
    assert split_sentences("  ") == []


def test_a_finding_with_an_invented_number_is_dropped_and_the_rest_kept(catalog) -> None:
    llm = FakeLLM([output(phat_hien=[FINDING, "Delivered chiếm 85% tổng.", "Hai ý. Ý hai có 6,43 lần."],
                          luu_y="Tỷ trọng tính trên các mục được liệt kê. Đã tăng 1234 lần.")])
    insight = write_insight_v2(llm, QUESTION, status_facts(), catalog.schema_context())
    assert insight.source == "llm" and insight.dropped == 3 and len(llm.calls) == 1
    assert insight.parts == {"ket_luan": CONCLUSION, "phat_hien": [FINDING, "Hai ý."],
                             "luu_y": "Tỷ trọng tính trên các mục được liệt kê.", "gia_thuyet": ""}


def test_a_hypothesis_with_any_digit_is_dropped(catalog) -> None:
    with_digit = write_insight_v2(FakeLLM([output(gia_thuyet="Khoảng 30% đơn có thể bị hủy.")]), QUESTION,
                                  status_facts(), catalog.schema_context())
    assert with_digit.parts["gia_thuyet"] == "" and with_digit.dropped == 1 and with_digit.source == "llm"
    assert HYPOTHESIS_LABEL not in with_digit.text
    even_a_fact = write_insight_v2(FakeLLM([output(gia_thuyet="Có thể 97,0% là do dữ liệu cuối kỳ.")]), QUESTION,
                                   status_facts(), catalog.schema_context())
    assert even_a_fact.parts["gia_thuyet"] == ""  # a number from the facts is still not a hypothesis' to use
    kept = write_insight_v2(FakeLLM([output(gia_thuyet=HYPOTHESIS)]), QUESTION, status_facts(),
                            catalog.schema_context())
    assert kept.parts["gia_thuyet"] == HYPOTHESIS and kept.dropped == 0


def test_a_conclusion_without_findings_is_still_used(catalog) -> None:
    insight = write_insight_v2(FakeLLM([output(phat_hien=["Delivered chiếm 85% tổng."])]), QUESTION, status_facts(),
                               catalog.schema_context())
    assert insight.source == "llm" and insight.parts["phat_hien"] == [] and insight.text == CONCLUSION


def test_an_invented_conclusion_is_rewritten_once(catalog) -> None:
    llm = FakeLLM([output("Delivered dẫn đầu với 99.999 đơn.", next_questions=["A", "B", "C"]),
                   output(next_questions=["Q1", "Q2", "Q3"])])
    insight = write_insight_v2(llm, QUESTION, status_facts(), catalog.schema_context())
    assert insight.source == "llm_retry" and len(llm.calls) == 2 and insight.usage.calls == 2
    retry = llm.calls[1][-1]
    assert retry["role"] == "user" and "99.999" in retry["content"] and "không có trong dữ kiện" in retry["content"]
    assert retry["content"].endswith("Viết lại toàn bộ JSON, chỉ dùng số trong dữ kiện.")
    assert insight.parts["ket_luan"] == CONCLUSION and insight.next_questions == ["Q1", "Q2", "Q3"]


def test_a_conclusion_still_wrong_after_the_rewrite_falls_back_to_the_facts(catalog) -> None:
    llm = FakeLLM([output("Delivered dẫn đầu với 99.999 đơn.", next_questions=["A", "B", "C"]),
                   output("Delivered dẫn đầu với 88.888 đơn.", next_questions=["D", "E", "F"])])
    insight = write_insight_v2(llm, QUESTION, status_facts(), catalog.schema_context())
    assert insight.source == "facts" and len(llm.calls) == 2 and insight.dropped == 0
    assert insight.parts["ket_luan"] == "Mục delivered" + CONCLUSION[len("Delivered"):]  # fallback of T53a/T53f
    assert insight.text == f"Mục d{CONCLUSION[1:]} Mục d{FINDING[1:]} 7 mục còn lại cộng lại chỉ chiếm 3,0%."
    assert insight.next_questions == ["D", "E", "F"]  # the model's own questions are kept


def test_an_error_in_the_first_or_second_call_falls_back_without_failing(catalog) -> None:
    first = write_insight_v2(FakeLLM([]), QUESTION, status_facts(), catalog.schema_context())
    assert first.source == "facts" and first.warning and first.next_questions == []
    second = write_insight_v2(FakeLLM([output("Delivered có 99.999 đơn.")]), QUESTION, status_facts(),
                              catalog.schema_context())
    assert second.source == "facts" and second.warning and second.next_questions == ["Q1", "Q2", "Q3"]


def test_the_flat_text_joins_conclusion_findings_and_the_labelled_hypothesis() -> None:
    parts = {"ket_luan": "A.", "phat_hien": ["B.", "C."], "luu_y": "Lưu ý.", "gia_thuyet": "Có thể D."}
    assert compose_text(parts) == f"A. B. C. {HYPOTHESIS_LABEL} Có thể D."
    assert HYPOTHESIS_LABEL == "Giả thuyết (cần kiểm chứng):"
    assert compose_text({**parts, "gia_thuyet": ""}) == "A. B. C."


# ---------------------------------------------------------------------------------------------------- the record

def _stored_answer(catalog, monkeypatch, tmp_path, script, settings):
    def factory(_):
        return FakeLLM(script)

    with make_client(catalog, monkeypatch, tmp_path, factory, settings=settings) as client:
        sid = create_session(client)
        stream = events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Sản phẩm đặt nhiều nhất"}))
        record = stream[-2][1]
        return stream, record, client.get(f"/api/sessions/{sid}/results/{record['id']}").json()


def test_the_answer_text_the_parts_and_the_event_agree_and_are_stored(catalog, monkeypatch, tmp_path) -> None:
    good = InsightOutputV2(
        ket_luan="Banana dẫn đầu với 3, chiếm 60,0% trong tổng 5.",
        phat_hien=["Banana gấp 3 lần Whole Milk (1).", "Banana chiếm 99% tổng."], luu_y="",
        gia_thuyet="Có thể Banana là mặt hàng mua lặp lại nhiều.", next_questions=["Q1", "Q2", "Q3"])
    settings = Settings(row_limit=100, max_repairs=1, planner=False, knowledge=False, insight=True,
                        insight_style=True)
    stream, record, stored = _stored_answer(catalog, monkeypatch, tmp_path,
                                            [SQLCandidate(sql=RANKING_SQL), good], settings)
    assert record["insight"] == ("Banana dẫn đầu với 3, chiếm 60,0% trong tổng 5. Banana gấp 3 lần Whole Milk (1). "
                                 "Giả thuyết (cần kiểm chứng): Có thể Banana là mặt hàng mua lặp lại nhiều.")
    assert record["insight_source"] == "llm" and record["insight_dropped"] == 1
    assert record["insight_parts"] == {
        "ket_luan": "Banana dẫn đầu với 3, chiếm 60,0% trong tổng 5.",
        "phat_hien": ["Banana gấp 3 lần Whole Milk (1)."], "luu_y": "",
        "gia_thuyet": "Có thể Banana là mặt hàng mua lặp lại nhiều."}
    assert stored["insight_parts"] == record["insight_parts"] and stored["insight_dropped"] == 1
    event = dict(stream)["insight"]
    assert event["parts"] == record["insight_parts"] and event["source"] == "llm" and event["dropped"] == 1


def test_the_old_prompt_still_runs_when_the_style_flag_is_off(catalog) -> None:
    good = InsightOutput(insight="Banana dẫn đầu với 3 lần, chiếm 60,0% tổng.", next_questions=["Q1"])
    llm = FakeLLM([SQLCandidate(sql=RANKING_SQL), good])
    settings = Settings(planner=False, knowledge=False, insight=True, insight_style=False)
    answer = Pipeline(catalog, llm, settings).run("Sản phẩm nào được đặt nhiều nhất?")
    assert (answer.insight, answer.insight_source, answer.insight_parts) == (good.insight, "llm", None)
    assert "Yêu cầu cho insight" in llm.calls[-1][0]["content"] and "Câu hỏi mẫu" not in llm.calls[-1][0]["content"]
    facts = status_facts()
    assert write_insight(FakeLLM([good]), QUESTION, facts, catalog.schema_context()).dropped == 0


def test_the_style_flags_default_to_on(monkeypatch) -> None:
    monkeypatch.delenv("VIQA_INSIGHT_STYLE", raising=False)
    monkeypatch.delenv("VIQA_INSIGHT_CARDS", raising=False)
    assert Settings().insight_style == 3 and Settings().insight_cards is True  # T56b: V3 is the default
    monkeypatch.setenv("VIQA_INSIGHT_STYLE", "0")
    assert Settings().insight_style == 0


def test_dev_mode_answers_with_valid_parts_and_a_hypothesis_without_digits(catalog, monkeypatch, tmp_path) -> None:
    def factory(_):
        return ScriptedLLM({"Sản phẩm đặt nhiều nhất": [RANKING_SQL]})

    settings = Settings(row_limit=100, max_repairs=1, planner=False, knowledge=False, insight=True,
                        insight_style=True)
    with make_client(catalog, monkeypatch, tmp_path, factory, settings=settings) as client:
        sid = create_session(client)
        stream = events(client.post(f"/api/sessions/{sid}/ask", json={"question": "Sản phẩm đặt nhiều nhất"}))
        record = stream[-2][1]
        parts = client.get(f"/api/sessions/{sid}/results/{record['id']}").json()["insight_parts"]
    assert record["insight_source"] == "llm" and record["insight_dropped"] == 0
    assert set(parts) == {"ket_luan", "phat_hien", "luu_y", "gia_thuyet"}
    assert parts["ket_luan"].startswith("Banana dẫn đầu") and parts["phat_hien"]
    assert parts["gia_thuyet"] and not any(ch.isdigit() for ch in parts["gia_thuyet"])
    assert HYPOTHESIS_LABEL in record["insight"] and len(record["next_questions"]) == 3

