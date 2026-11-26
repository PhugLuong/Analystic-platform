"""T60b: report v2 - streamed Markdown text, blocks checked one by one, decisions section, page context."""
from __future__ import annotations

import pytest

import viqa.api.devfake as devfake
from tests.test_api_app import create_session, events, make_client
from tests.test_t18a import COUNT_SQL, RANKING_SQL
from viqa.api.devfake import ScriptedLLM
from viqa.config import Settings
from viqa.contracts import (
    Decision,
    DecisionsOutput,
    PageContext,
    ReportMarkdown,
    ReportPlanOutput,
    SQLCandidate,
    Usage,
)
from viqa.insight import Facts
from viqa.llm import FakeLLM, LLMError, TextStream
from viqa.report import (
    NO_DECISIONS,
    Finding,
    ReportAgent,
    check_markdown,
    ensure_decisions,
    finding_facts,
    strip_unknown_charts,
    table_markdown,
)

REQUEST = "Báo cáo doanh thu"
F1 = Finding("Doanh thu theo vùng?", "ok",
             Facts(["Doanh thu cao nhất ở SP với 41.746.", "Tổng doanh thu là 100.000."], values={"SP": 41746.0}),
             "s1", "kq_1", table=table_markdown(["vung", "doanh_thu"], [["SP", 41746], ["RJ", 20123]]))
F2 = Finding("Số đơn theo tháng?", "ok", Facts(["Tháng cao nhất có 7.777 đơn."]), "s1", "kq_2")
BAD = Finding("Câu lỗi?", "error", Facts(), "s1", "kq_3")

GOOD = """# Báo cáo doanh thu

Báo cáo này nhìn lại doanh thu và đơn hàng.

## Tóm tắt điều hành

- Doanh thu cao nhất ở SP với 41.746.
- Tháng cao nhất có 7.777 đơn.

## Doanh thu tập trung ở một vùng

Trước hết, ta xem doanh thu theo vùng.

![Doanh thu theo vùng](chart://F1)

Doanh thu cao nhất ở SP với 41.746.

## Số đơn theo tháng

![Số đơn theo tháng](chart://F2)

Tháng cao nhất có 7.777 đơn.

## Đề xuất quyết định

1. **Giữ đà** — Căn cứ: doanh thu SP là 41.746. Hành động: giữ nguồn lực. Chỉ số theo dõi: doanh thu. Ưu tiên: Cao.

## Lưu ý và giới hạn

- Cần kiểm chứng nguyên nhân.
"""


def run_agent(llm, findings, page=None, writer=None):
    agent = ReportAgent(llm, _Schema(), [], 3, writer)
    out = list(agent.run(REQUEST, lambda question: findings[0], findings, 0, page))
    return agent, out


class _Schema:
    tables: list = []


# 1 ------------------------------------------------------------------------------------------------------------------

def test_fake_stream_text_gives_pieces_that_join_to_the_script() -> None:
    text = "Một đoạn văn dài hơn hai mươi ký tự, để được cắt thành nhiều mẩu."
    stream = FakeLLM([text]).stream_text([{"role": "user", "content": "x"}])
    pieces = list(stream)
    assert len(pieces) >= 3 and all(len(piece) <= 20 for piece in pieces) and "".join(pieces) == text
    assert stream.usage.calls == 1
    with pytest.raises(AssertionError, match="chuỗi"):
        FakeLLM([DecisionsOutput(decisions=[])]).stream_text([])


def test_a_writer_without_stream_text_goes_through_complete_as_one_piece() -> None:
    class Plain:
        def __init__(self) -> None:
            self.schemas: list = []

        def complete(self, messages, schema):
            self.schemas.append(schema)
            return ReportMarkdown(markdown=GOOD), Usage(calls=1)

    writer = Plain()
    agent, out = run_agent(FakeLLM([]), [F1, F2], writer=writer)
    names = [event.type for event in out]
    assert names == ["report_plan", "report_writing", "report_delta", "report"]
    assert writer.schemas == [ReportMarkdown] and out[2].payload["text"] == GOOD
    assert agent.report["source"] == "llm"


# 2 ------------------------------------------------------------------------------------------------------------------

def test_a_paragraph_with_a_foreign_number_is_replaced_by_facts_and_a_wrong_bullet_is_dropped() -> None:
    text = GOOD.replace("Trước hết, ta xem doanh thu theo vùng.", "Doanh thu đạt 77.777 trong kỳ.") \
               .replace("- Tháng cao nhất có 7.777 đơn.", "- Doanh thu tăng 66.123 so với kỳ trước.")
    checked = check_markdown(text, [F1, F2], REQUEST)
    assert "77.777" not in checked.markdown and "66.123" not in checked.markdown
    assert "Doanh thu cao nhất ở SP với 41.746. Tổng doanh thu là 100.000." in checked.markdown  # the facts of F1
    assert "- Doanh thu cao nhất ở SP với 41.746." in checked.markdown  # the right bullet stays
    assert checked.checked["replaced"] == 1 and checked.checked["dropped"] == 1
    assert checked.checked["kept"] > 5
    clean = check_markdown(GOOD, [F1, F2], REQUEST)
    assert clean.checked["replaced"] == 0 and clean.checked["dropped"] == 0
    assert clean.markdown.count("## ") == 5 and "Giữ đà" in clean.markdown


# 3 ------------------------------------------------------------------------------------------------------------------

def test_the_number_of_another_finding_is_wrong_in_a_chart_section_but_right_in_the_summary() -> None:
    text = GOOD.replace("Doanh thu cao nhất ở SP với 41.746.\n\n## Số đơn",
                        "Có 7.777 đơn trong tháng cao nhất.\n\n## Số đơn")
    checked = check_markdown(text, [F1, F2], REQUEST)
    assert "Có 7.777 đơn trong tháng cao nhất." not in checked.markdown  # F2's number inside F1's section
    assert checked.checked["replaced"] == 1
    assert "- Tháng cao nhất có 7.777 đơn." in checked.markdown  # in the summary every finding is allowed


# 4 ------------------------------------------------------------------------------------------------------------------

def test_chart_lines_unknown_repeated_or_missing_are_fixed() -> None:
    text = ("# Báo cáo\n\n## Mục một\n\n![a](chart://F1)\n\n![b](chart://F9)\n\n![c](chart://F1)\n\n"
            "![d](chart://F3)\n\nDoanh thu cao nhất ở SP với 41.746.\n\n"
            "## Đề xuất quyết định\n\n1. **A** — Căn cứ: x.\n")
    checked = check_markdown(text, [F1, F2, BAD], REQUEST)
    lines = checked.markdown.splitlines()
    assert lines.count("![a](chart://F1)") == 1
    assert "chart://F9" not in checked.markdown and "chart://F3" not in checked.markdown
    assert "![c](chart://F1)" not in checked.markdown
    assert checked.charts == [1, 2]  # F2 was never told: added as a section of its own, before the decisions
    added = checked.markdown.index("## Số đơn theo tháng?")
    assert added < checked.markdown.index("## Đề xuất quyết định")
    assert "![Số đơn theo tháng?](chart://F2)" in checked.markdown
    assert "Tháng cao nhất có 7.777 đơn." in checked.markdown
    assert checked.checked["dropped"] == 3


def test_a_caption_with_a_foreign_number_becomes_the_question() -> None:
    checked = check_markdown("# T\n\n## Mục\n\n![Tăng 66.666](chart://F1)\n", [F1], REQUEST)
    assert "![Doanh thu theo vùng?](chart://F1)" in checked.markdown and checked.checked["replaced"] == 1


# 5 ------------------------------------------------------------------------------------------------------------------

def _decision(title="Giữ đà", basis="doanh thu SP là 41.746", priority="Cao") -> Decision:
    return Decision(title=title, basis=basis, action="giữ nguồn lực", kpi="doanh thu", priority=priority)


def test_a_missing_decisions_section_is_asked_for_and_each_decision_is_checked() -> None:
    without = GOOD.split("## Đề xuất quyết định")[0] + "## Lưu ý và giới hạn\n\n- Cần kiểm chứng.\n"
    checked = check_markdown(without, [F1, F2], REQUEST)
    llm = FakeLLM([DecisionsOutput(decisions=[_decision(), _decision("Sai số", "doanh thu tăng 31.313"),
                                              _decision("Theo dõi đơn", "tháng cao nhất có 7.777 đơn", "Thấp")])])
    text, count, usage, warning = ensure_decisions(llm, checked.markdown, [F1, F2], REQUEST)
    assert count == 2 and warning is None and usage.calls == 1
    assert "31.313" not in text and "Sai số" not in text
    assert ("1. **Giữ đà** — Căn cứ: doanh thu SP là 41.746. Hành động: giữ nguồn lực. "
            "Chỉ số theo dõi: doanh thu. Ưu tiên: Cao.") in text
    assert "2. **Theo dõi đơn**" in text and "Ưu tiên: Thấp." in text
    assert text.index("## Đề xuất quyết định") < text.index("## Lưu ý và giới hạn")
    assert "Doanh thu theo vùng" in llm.calls[0][0]["content"] and "doanh thu" in llm.calls[0][0]["content"]


def test_a_failed_decisions_call_leaves_one_line_and_a_warning() -> None:
    def boom(_messages):
        raise TimeoutError("timed out")

    text, count, _, warning = ensure_decisions(FakeLLM([boom]), "# T\n\nMở đầu.", [F1], REQUEST)
    assert count == 0 and NO_DECISIONS in text and text.count(NO_DECISIONS) == 1
    assert "## Đề xuất quyết định" in text and warning and "TimeoutError" in warning
    text, count, _, warning = ensure_decisions(FakeLLM([]), "# T\n\nMở đầu.", [F1], REQUEST)
    assert NO_DECISIONS in text and warning and "hết kịch bản" in warning
    # every decision wrong: the line stands in, the call itself did not fail
    text, count, _, warning = ensure_decisions(
        FakeLLM([DecisionsOutput(decisions=[_decision(basis="tăng 31.313")])]), "# T", [F1], REQUEST)
    assert count == 0 and NO_DECISIONS in text and warning is None


def test_an_existing_decisions_list_is_left_alone() -> None:
    llm = FakeLLM([])
    text, count, _, warning = ensure_decisions(llm, GOOD, [F1, F2], REQUEST)
    assert text == GOOD and count == 1 and warning is None and llm.calls == []


# 6 ------------------------------------------------------------------------------------------------------------------

def test_a_number_found_only_in_the_table_is_accepted() -> None:
    assert "RJ: 20.123" in finding_facts(F1).lines and "RJ: 20.123" not in F1.facts.lines
    text = "# T\n\n## Mục\n\n![x](chart://F1)\n\nVùng RJ đạt 20.123, SP đạt 41.746.\n"
    assert "Vùng RJ đạt 20.123" in check_markdown(text, [F1], REQUEST).markdown
    swapped = text.replace("Vùng RJ đạt 20.123, SP đạt 41.746.", "Vùng RJ: 41.746.")  # right number, wrong label
    assert "Vùng RJ: 41.746." not in check_markdown(swapped, [F1], REQUEST).markdown
    wide = table_markdown(["a", "b", "c", "d", "e"], [[1, 2.5, "x|y", None, 9]] * 20)
    assert wide.count("\n") == 13 and wide.splitlines()[0] == "| a | b | c | d |"  # 12 rows, 4 columns
    assert "| 1 | 2,5 | x\\|y |  |" in table_markdown(["a", "b", "c", "d", "e"], [[1, 2.5, "x|y", None, 9]])


# 7 ------------------------------------------------------------------------------------------------------------------

def test_page_context_reaches_both_prompts_but_gives_no_numbers() -> None:
    page = PageContext(title="Trang Quý ba", subtitle="Cho ban điều hành", notes=["Mục tiêu 55.555 đơn"])
    text = GOOD.replace("Báo cáo này nhìn lại doanh thu và đơn hàng.", "Mục tiêu là 55.555 đơn.")
    llm = FakeLLM([ReportPlanOutput(title="", questions=[]), text, DecisionsOutput(decisions=[])])
    agent = ReportAgent(llm, _Schema(), [], 3)
    out = list(agent.run(REQUEST, lambda question: F2, [F1], 1, page))
    plan_prompt, writer_prompt = llm.calls[0][0]["content"], llm.calls[1][0]["content"]
    assert "Trang Quý ba" in plan_prompt and "Trang Quý ba" in writer_prompt
    assert "Mục tiêu 55.555 đơn" in writer_prompt  # shown to the writer ...
    assert "55.555" not in agent.report["markdown"]  # ... but not an allowed number
    assert agent.report["page"] == {"title": "Trang Quý ba", "subtitle": "Cho ban điều hành"}
    assert out[-1].payload["checked"]["replaced"] + out[-1].payload["checked"]["dropped"] >= 1
    none = ReportAgent(FakeLLM([GOOD]), _Schema(), [], 3)
    list(none.run(REQUEST, lambda question: F1, [F1, F2], 0))
    assert none.report["page"] is None


def test_empty_page_context_is_ignored() -> None:
    from viqa.api.app import ReportRequest

    cards = [{"session_id": "s", "result_id": "kq_1"}]
    assert ReportRequest(cards=cards, page={"title": " ", "subtitle": "", "notes": ["", " "]}).page is None
    assert ReportRequest(cards=cards, page={"title": "T", "notes": ["", "n"]}).page.notes == ["n"]
    with pytest.raises(ValueError):
        ReportRequest(cards=cards, page={"title": "x" * 201})


# 8 ------------------------------------------------------------------------------------------------------------------

SETTINGS = dict(row_limit=100, max_repairs=0, planner=False, knowledge=False)
WRITTEN = ("# Tổng quan đơn hàng\n\nBáo cáo này nhìn lại hai kết quả đã chọn trên trang.\n\n## Tóm tắt điều hành\n\n"
           "- Sản phẩm và đơn hàng là hai góc nhìn bổ sung nhau.\n\n## Sản phẩm được đặt\n\n"
           "Trước hết là các sản phẩm.\n\n![Sản phẩm](chart://F1)\n\nBanana đứng đầu danh sách.\n\n"
           "## Đề xuất quyết định\n\n1. **Giữ hàng chủ lực** — Căn cứ: sản phẩm đứng đầu. Hành động: giữ tồn kho. "
           "Chỉ số theo dõi: số lần đặt. Ưu tiên: Cao.\n\n## Lưu ý và giới hạn\n\n- Dữ liệu thử nghiệm.\n")


def _client_with_two_results(catalog, monkeypatch, tmp_path, writer_script):
    scripts = [[SQLCandidate(sql=RANKING_SQL)], [SQLCandidate(sql=COUNT_SQL)], writer_script]

    def factory(_):
        return FakeLLM(scripts.pop(0) if scripts else [])

    client_context = make_client(catalog, monkeypatch, tmp_path, factory, settings=Settings(**SETTINGS))
    return client_context


def test_page_report_streams_writing_deltas_then_the_checked_report(catalog, monkeypatch, tmp_path) -> None:
    with _client_with_two_results(catalog, monkeypatch, tmp_path, [WRITTEN]) as client:
        sid = create_session(client)
        for question in ("Xếp hạng sản phẩm", "Đếm đơn"):
            events(client.post(f"/api/sessions/{sid}/ask", json={"question": question}))
        body = {"cards": [{"session_id": sid, "result_id": "kq_1"}, {"session_id": sid, "result_id": "kq_2"}],
                "focus": "Tổng quan", "page": {"title": "Trang một", "subtitle": "", "notes": []}}
        stream = events(client.post(f"/api/sessions/{sid}/report", json=body))
        names = [name for name, _ in stream]
        first = names.index("report_writing")
        assert names[:first] == ["report_plan"]
        assert names[first] == "report_writing" and names.count("report_delta") >= 2
        deltas = names.count("report_delta")
        assert names[first + 1:first + 1 + deltas] == ["report_delta"] * deltas
        assert names[-3:] == ["report", "answer", "end"]
        writing = dict(stream)["report_writing"]
        assert [chart["ref"] for chart in writing["charts"]] == ["F1", "F2"]
        draft = "".join(data["text"] for name, data in stream if name == "report_delta")
        assert draft == WRITTEN  # the draft is the raw text; the report event holds the checked one
        report_event = dict(stream)["report"]
        assert report_event["sections"] >= 2 and report_event["markdown"].startswith("# Tổng quan đơn hàng")
        record = stream[-2][1]
        report = record["report"]
        assert report["format"] == "markdown" and report["source"] == "llm" and report["edited"] is False
        assert report["charts"] == [
            {"ref": "F1", "session_id": sid, "result_id": "kq_1", "question": "Xếp hạng sản phẩm"},
            {"ref": "F2", "session_id": sid, "result_id": "kq_2", "question": "Đếm đơn"}]
        assert report["markdown"] == report_event["markdown"]
        assert report["page"] == {"title": "Trang một", "subtitle": ""}
        assert "chart://F2" in report["markdown"] and report["checked"]["decisions"] == 1
        stored = client.get(f"/api/sessions/{sid}/results/{record['id']}").json()
        assert stored["report"]["format"] == "markdown"


# 9 ------------------------------------------------------------------------------------------------------------------

def _assert_facts_report(agent: ReportAgent) -> None:
    report = agent.report
    assert report["source"] == "facts" and report["format"] == "markdown"
    assert "## Đề xuất quyết định" in report["markdown"] and NO_DECISIONS in report["markdown"]
    assert "![Doanh thu theo vùng?](chart://F1)" in report["markdown"]
    assert "Doanh thu cao nhất ở SP với 41.746." in report["markdown"]
    assert agent.warning and "Không viết được báo cáo" in agent.warning


def test_a_writer_failing_before_the_first_piece_gives_a_report_from_facts() -> None:
    def boom(_messages):
        raise TimeoutError("Request timed out")

    llm = FakeLLM([boom, boom])
    agent, out = run_agent(llm, [F1, F2])
    _assert_facts_report(agent)
    assert [event.type for event in out] == ["report_plan", "report_writing", "report_reset", "report"]
    assert "TimeoutError" in agent.warning and len(llm.calls) == 2  # no extra decisions call after a failed writer


def test_a_writer_failing_midway_gives_a_report_from_facts_and_keeps_the_usage() -> None:
    class Midway:
        def stream_text(self, messages):
            def pieces(usage):
                usage.calls = 1
                usage.output_tokens = 7
                yield "# Bài viết dở dang\n\n"
                yield "Một nửa đoạn"
                raise LLMError("đứt kết nối", usage=Usage(calls=1, output_tokens=7))

            return TextStream(pieces)

    agent, out = run_agent(FakeLLM([]), [F1, F2], writer=Midway())
    _assert_facts_report(agent)
    assert [event.type for event in out].count("report_reset") == 1 and "đứt kết nối" in agent.warning
    assert agent.usage.output_tokens == 14
    assert "Bài viết dở dang" not in agent.report["markdown"]


def test_an_empty_text_is_a_failed_writer_too() -> None:
    agent, _ = run_agent(FakeLLM(["  \n"]), [F1])
    assert agent.report["source"] == "facts" and "rỗng" in agent.warning


def test_no_usable_finding_gives_no_text() -> None:
    agent, out = run_agent(FakeLLM([]), [BAD])
    assert agent.report["markdown"] == "" and [event.type for event in out] == ["report_plan", "report"]
    assert agent.warning


# 10 -----------------------------------------------------------------------------------------------------------------

def test_edit_report_keeps_known_charts_and_drops_dead_ones(catalog, monkeypatch, tmp_path) -> None:
    with _client_with_two_results(catalog, monkeypatch, tmp_path, [WRITTEN]) as client:
        sid = create_session(client)
        for question in ("Xếp hạng sản phẩm", "Đếm đơn"):
            events(client.post(f"/api/sessions/{sid}/ask", json={"question": question}))
        body = {"cards": [{"session_id": sid, "result_id": "kq_1"}, {"session_id": sid, "result_id": "kq_2"}]}
        record = events(client.post(f"/api/sessions/{sid}/report", json=body))[-2][1]
        url = f"/api/sessions/{sid}/results/{record['id']}/report"
        text = "# Bài của tôi\n\nTự viết 123 dòng.\n\n![a](chart://F1)\n\n![b](chart://F7)\n\nHết."
        response = client.put(url, json={"title": "Tên mới", "markdown": text})
        assert response.status_code == 200
        saved = client.get(f"/api/sessions/{sid}/results/{record['id']}").json()["report"]
        assert saved["source"] == "user" and saved["edited"] is True and saved["title"] == "Tên mới"
        assert "chart://F1" in saved["markdown"] and "chart://F7" not in saved["markdown"]
        assert "Tự viết 123 dòng." in saved["markdown"]  # no number check on the user's own text
        assert saved["charts"] == record["report"]["charts"] and saved["format"] == "markdown"
        assert client.put(url, json={"title": "Thiếu"}).status_code == 400


def test_strip_unknown_charts_only_touches_chart_lines() -> None:
    text = "a\n![x](chart://F1)\n![y](chart://F2)\nb ![z](chart://F9) inline\n"
    assert strip_unknown_charts(text, ["F1"]) == "a\n![x](chart://F1)\nb ![z](chart://F9) inline\n"


# dev fake -------------------------------------------------------------------------------------------------------------

def test_dev_fake_streams_a_sample_report_that_passes_the_check(monkeypatch) -> None:
    monkeypatch.setattr(devfake, "STREAM_PAUSE_S", 0)
    agent = ReportAgent(ScriptedLLM(), _Schema(), [], 3)
    out = list(agent.run(REQUEST, lambda question: F1, [F1, F2], 0))
    report = agent.report
    assert report["source"] == "llm" and agent.warning is None
    assert report["checked"]["replaced"] == 0 and report["checked"]["dropped"] == 0
    assert report["checked"]["decisions"] == 2 and report["charts"][0]["ref"] == "F1"
    assert report["markdown"].count("chart://F") == 2 and "## Đề xuất quyết định" in report["markdown"]
    draft = "".join(event.payload["text"] for event in out if event.type == "report_delta")
    assert draft.startswith("# ") and len([e for e in out if e.type == "report_delta"]) > 3


# code fence around the whole answer -----------------------------------------------------------------------------------

def _draft(out) -> str:
    return "".join(event.payload["text"] for event in out if event.type == "report_delta")


def test_a_fence_around_the_whole_text_is_not_streamed_nor_kept() -> None:
    agent, out = run_agent(FakeLLM(["```markdown\n" + GOOD + "```"]), [F1, F2])
    assert "```" not in _draft(out) and _draft(out).strip() == GOOD.strip()
    assert agent.report["markdown"].startswith("# ") and "```" not in agent.report["markdown"]
    assert agent.report["checked"]["replaced"] == 0 and agent.report["source"] == "llm"
    assert check_markdown("\n ```md \n# T\n\nMở đầu.\n```\n", [F1], REQUEST).markdown.startswith("# T")


def test_a_text_without_a_fence_is_streamed_as_written() -> None:
    agent, out = run_agent(FakeLLM([GOOD]), [F1, F2])
    assert _draft(out) == GOOD
    block = "# T\n\nMở đầu.\n\n```\nmã giữa bài\n```\n\nHết."
    checked = check_markdown(block, [F1], REQUEST)
    assert "mã giữa bài" in checked.markdown


def test_a_fence_split_between_two_pieces_is_still_removed() -> None:
    class Split:
        def stream_text(self, messages):
            def pieces(usage):
                usage.calls = 1
                yield from ["\n``", "`markdown\n#", " Báo cáo\n\nMở đầu.\n\n## Đề xuất quyết định\n\n",
                            "1. **A** — x.\n``", "`"]

            return TextStream(pieces)

    agent, out = run_agent(FakeLLM([]), [F1], writer=Split())
    assert _draft(out).startswith("# Báo cáo") and "`" not in _draft(out)
    assert agent.report["markdown"].startswith("# Báo cáo") and "```" not in agent.report["markdown"]
