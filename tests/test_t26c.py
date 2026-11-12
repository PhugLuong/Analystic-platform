"""T26c: seven new retail KPI items with sources, and method (tier C) skills in the insight prompt."""
from __future__ import annotations

import pytest

from viqa.config import Settings
from viqa.contracts import AnalysisPlan, ExecutionResult, InsightOutput, SQLCandidate
from viqa.insight import compute_facts, write_insight
from viqa.knowledge import BUILTIN_DIR, KnowledgeStore, method_context
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline

NEW_KPIS = ["so_mon_moi_don", "ty_le_tra_hang", "gia_tri_vong_doi", "ty_le_roi_bo", "ty_le_ban_het",
            "so_ngay_ton_kho", "gmroi"]
RANKING_SQL = ("SELECT p.product_name, COUNT(*) AS so_lan FROM order_products op "
               "JOIN products p ON p.product_id = op.product_id GROUP BY 1 ORDER BY 2 DESC")


@pytest.fixture(scope="module")
def store() -> KnowledgeStore:
    return KnowledgeStore(BUILTIN_DIR, None)


@pytest.mark.parametrize("slug", NEW_KPIS)
def test_new_kpi_items_are_domain_items_with_checked_sources(store: KnowledgeStore, slug: str) -> None:
    item = store.get(f"ban_le/{slug}")
    assert item.tier == "domain" and not item.always_apply
    assert item.references and all(ref.accessed == "2026-11-12" for ref in item.references)
    assert "=" in item.body  # every KPI item states its formula


@pytest.mark.parametrize(("question", "expected"), [
    ("Số món trung bình mỗi đơn (UPT)", "so_mon_moi_don"),
    ("tỷ lệ hoàn hàng theo danh mục", "ty_le_tra_hang"),
    ("CLV của khách hàng", "gia_tri_vong_doi"),
    ("khach roi bo theo quy", "ty_le_roi_bo"),
    ("sell-through hàng nhập", "ty_le_ban_het"),
    ("hàng nằm kho bao lâu", "so_ngay_ton_kho"),
    ("GMROI theo nhóm hàng", "gmroi"),
])
def test_new_kpi_items_are_found_by_bm25(store: KnowledgeStore, question: str, expected: str) -> None:
    found = [item.id for item, _ in store.search(question, k=4, mode="bm25")]
    assert f"ban_le/{expected}" in found


def test_cancel_item_no_longer_defines_returns(store: KnowledgeStore) -> None:
    assert "Tỷ lệ trả hàng tính tương tự" not in store.get("ban_le/ty_le_huy").body


def test_method_context_puts_the_writing_rules_first_then_fitting_frameworks(store: KnowledgeStore) -> None:
    monthly = [item.id for item in method_context(store, "analyze", "Doanh thu theo tháng năm 2017")]
    assert monthly[0] == "phuong_phap/viet_nhan_xet" and "phuong_phap/so_sanh_ky" in monthly
    assert len(monthly) <= 3
    share = [item.id for item in method_context(store, "analyze", "Tỷ trọng doanh thu của từng danh mục")]
    assert "phuong_phap/pareto" in share
    # Only skills of the requested kind: the storytelling skill is for reports.
    assert "phuong_phap/bao_cao_storytelling" not in [item.id for item in method_context(store, "analyze", "báo cáo")]


def test_method_context_without_a_question_still_lists_every_skill_of_the_kind(store: KnowledgeStore) -> None:
    every = method_context(store, "analyze")
    assert len(every) > 3 and all("analyze" in item.kinds for item in every)


def test_insight_prompt_carries_the_methods_and_says_not_to_take_numbers_from_them(catalog, store) -> None:
    facts = compute_facts(ExecutionResult(columns=["danh_muc", "doanh_thu"], column_types=["VARCHAR", "DOUBLE"],
                                          rows=[["A", 6000.0], ["B", 4000.0]], row_count=2),
                          AnalysisPlan(answer_shape="other", intent="ranking"))  # type: ignore[arg-type]
    good = InsightOutput(insight="A dẫn đầu với 6.000.", next_questions=["Q1"])
    llm = FakeLLM([good])
    methods = method_context(store, "analyze", "Doanh thu theo tháng")
    write_insight(llm, "Doanh thu theo tháng", facts, catalog.schema_context(), methods)
    system = llm.calls[0][0]["content"]
    assert "Viết nhận xét có số liệu:" in system and "không lấy con số từ phần này" in system
    plain = FakeLLM([good])
    write_insight(plain, "q", facts, catalog.schema_context())
    assert "- (không có)" in plain.calls[0][0]["content"]


def test_pipeline_sends_method_skills_only_when_knowledge_is_on(catalog, store) -> None:
    insight = InsightOutput(insight="Banana dẫn đầu với 3 lần.", next_questions=[])
    with_knowledge = FakeLLM([SQLCandidate(sql=RANKING_SQL), insight])
    Pipeline(catalog, with_knowledge, Settings(planner=False, insight=True), store).run("Sản phẩm đặt nhiều nhất")
    assert "Viết nhận xét có số liệu:" in with_knowledge.calls[-1][0]["content"]
    without = FakeLLM([SQLCandidate(sql=RANKING_SQL), insight])
    Pipeline(catalog, without, Settings(planner=False, knowledge=False, insight=True), store).run("Sản phẩm")
    assert "Viết nhận xét có số liệu:" not in without.calls[-1][0]["content"]
