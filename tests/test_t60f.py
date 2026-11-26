"""T60f: retry of a transient mid-stream failure, report_reset, page report question, duplicate findings."""
from __future__ import annotations

from types import SimpleNamespace

from tests.test_t60b import F1, F2, GOOD, REQUEST, _Schema, run_agent
from viqa.config import Settings
from viqa.contracts import Usage
from viqa.insight import Facts
from viqa.llm import FakeLLM, LiteLLMClient, LLMError, TextStream
from viqa.report import Finding, ReportAgent


def _chunk(text: str):
    return SimpleNamespace(usage=None, choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])


def _stream_with(monkeypatch, scripts: list[list]) -> tuple[list[str], int]:
    import litellm

    calls = {"n": 0}

    def completion(**_request):
        steps = scripts[calls["n"]]
        calls["n"] += 1

        def gen():
            for step in steps:
                if isinstance(step, Exception):
                    raise step
                yield _chunk(step)

        return gen()

    monkeypatch.setattr(litellm, "completion", completion)
    client = LiteLLMClient(Settings(), max_attempts=2)
    pieces = list(client._stream([{"role": "user", "content": "x"}], None, Usage()))
    return pieces, calls["n"]


def test_a_failure_after_only_blank_text_is_retried_like_one_before_the_first_piece(monkeypatch) -> None:
    pieces, calls = _stream_with(monkeypatch, [["  \n", RuntimeError("503 high demand")], ["Bài ", "viết."]])
    assert calls == 2 and "".join(pieces).endswith("Bài viết.")


def test_a_failure_after_real_text_stops_the_stream(monkeypatch) -> None:
    try:
        _stream_with(monkeypatch, [["Có chữ", RuntimeError("đứt")], ["x"]])
    except LLMError as error:
        assert "giữa chừng" in str(error)
    else:
        raise AssertionError("expected LLMError")


class _Scripted:
    """Writer serving one stream per call; a stream ends with an LLMError when it is a (text, True) pair."""

    def __init__(self, plan: list[tuple[str, bool]]):
        self.plan = list(plan)
        self.calls = 0

    def stream_text(self, messages):
        text, fails = self.plan[self.calls]
        self.calls += 1

        def pieces(usage):
            usage.calls = 1
            for start in range(0, len(text), 20):
                yield text[start:start + 20]
            if fails:
                raise LLMError("503 high demand", usage=Usage(calls=1))

        return TextStream(pieces)


def test_a_short_draft_that_breaks_is_reset_and_written_once_more() -> None:
    writer = _Scripted([("# Bài dở " + "x" * 90, True), (GOOD, False)])
    agent, out = run_agent(FakeLLM([]), [F1, F2], writer=writer)
    types = [event.type for event in out]
    assert types.count("report_reset") == 1 and writer.calls == 2
    assert types.index("report_reset") < max(i for i, t in enumerate(types) if t == "report_delta")
    assert out[types.index("report_reset")].payload == {}
    assert agent.report["source"] == "llm" and agent.report["markdown"].startswith("# Báo cáo doanh thu")
    assert "Bài dở" not in agent.report["markdown"]


def test_the_second_failure_ends_in_a_report_from_facts_without_a_third_try() -> None:
    writer = _Scripted([("# Dở " + "x" * 50, True), ("# Lại dở", True)])
    agent, out = run_agent(FakeLLM([]), [F1, F2], writer=writer)
    assert writer.calls == 2 and [e.type for e in out].count("report_reset") == 1
    assert agent.report["source"] == "facts"


def test_a_long_draft_that_breaks_is_not_reset() -> None:
    writer = _Scripted([("# Dài " + "chữ " * 150, True), (GOOD, False)])
    agent, out = run_agent(FakeLLM([]), [F1, F2], writer=writer)
    assert writer.calls == 1 and "report_reset" not in [e.type for e in out]
    assert agent.report["source"] == "facts"


def test_two_cards_with_the_same_question_and_facts_make_one_finding_and_one_chart() -> None:
    twin = Finding(F1.question.upper(), "ok", Facts(list(F1.facts.lines), values=dict(F1.facts.values)),
                   "s1", "kq_9", table=F1.table)
    agent = ReportAgent(FakeLLM([GOOD]), _Schema(), [], 3)
    out = list(agent.run(REQUEST, lambda question: F2, [F1, twin, F2], 0))
    assert [chart["result_id"] for chart in agent.report["charts"]] == ["kq_1", "kq_2"]
    assert [e.payload["chosen"] for e in out if e.type == "report_plan"] == [2]
    assert len([c for c in agent.report["charts"]]) == 2


def test_page_report_question_names_the_page_title(catalog, monkeypatch, tmp_path) -> None:
    from tests.test_api_app import create_session, events
    from tests.test_t60b import WRITTEN, _client_with_two_results

    with _client_with_two_results(catalog, monkeypatch, tmp_path, [WRITTEN]) as client:
        sid = create_session(client)
        for question in ("Xếp hạng sản phẩm", "Đếm đơn"):
            events(client.post(f"/api/sessions/{sid}/ask", json={"question": question}))
        body = {"cards": [{"session_id": sid, "result_id": "kq_1"}, {"session_id": sid, "result_id": "kq_2"}],
                "page": {"title": "Trang một", "subtitle": "", "notes": []}}
        stream = events(client.post(f"/api/sessions/{sid}/report", json=body))
        assert stream[-2][1]["question"] == "Báo cáo phân tích trang «Trang một»"
