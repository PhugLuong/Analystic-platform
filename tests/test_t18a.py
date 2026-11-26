"""T18a: storytelling report agent (plan → up to N analyses → checked report), page report and edits."""
from __future__ import annotations

from tests.test_api_app import create_session, events, make_client
from viqa.api.devfake import REPORT_QUESTIONS, REPORT_REQUEST, ScriptedLLM
from viqa.config import Settings
from viqa.contracts import (
    Answer,
    ClarifyPlannerOutput,
    PlannerOutput,
    ReportOutput,
    ReportPlanOutput,
    ReportSectionOutput,
    SQLCandidate,
)
from viqa.insight import Facts
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.report import Finding, compose_report

RANKING_SQL = ("SELECT p.product_name, COUNT(*) AS so_lan FROM order_products op "
               "JOIN products p ON p.product_id = op.product_id GROUP BY 1 ORDER BY 2 DESC")
COUNT_SQL = "SELECT COUNT(*) AS so_don FROM orders"
REQUEST = "Viết báo cáo về sản phẩm và đơn hàng"
Q1, Q2, Q3 = "Số lần đặt của từng sản phẩm", "Tổng số đơn hàng", "Chính sách đổi trả thế nào"


def planner(kind: str = "analyze") -> PlannerOutput:
    return ClarifyPlannerOutput(question_type=kind, scope_reason="" if kind != "out_of_scope" else "Không có dữ liệu",
                         intent="i", tables=[], metrics=[], dimensions=[], filters=[], answer_shape="other",
                         suggestions=[])


def report_output(sections: list[ReportSectionOutput] | None = None, summary: list[str] | None = None) -> ReportOutput:
    return ReportOutput(
        title="Báo cáo sản phẩm", context="Dữ liệu đơn hàng thử nghiệm.",
        summary=summary if summary is not None else ["Banana dẫn đầu với 3 lần đặt.", "Có 99 đơn hàng."],
        sections=sections if sections is not None else [
            ReportSectionOutput(finding=2, heading="Tổng đơn", text="Có 3 đơn hàng."),
            ReportSectionOutput(finding=1, heading="Banana dẫn đầu", text="Banana chiếm 75% tổng."),
            ReportSectionOutput(finding=7, heading="Lạc đề", text="Không có."),
        ],
        checks=[], recommendations=["Ưu tiên nhập Banana.", "Tăng 40% tồn kho."], limitations=[],
    )


def report_markdown() -> str:
    """T60b: what the streaming writer returns (a text) in the place of the v1 `report_output()`."""
    return ("# Báo cáo sản phẩm\n\nDữ liệu đơn hàng thử nghiệm.\n\n## Tóm tắt điều hành\n\n"
            "- Banana dẫn đầu với 3 lần đặt.\n- Có 99 đơn hàng.\n\n"
            "## Tổng đơn\n\n![Tổng đơn](chart://F2)\n\nCó 3 đơn hàng.\n\n"
            "## Banana dẫn đầu\n\n![Banana](chart://F1)\n\nBanana chiếm 75% tổng.\n\n"
            "## Đề xuất quyết định\n\n1. **Ưu tiên nhập Banana** — Căn cứ: Banana dẫn đầu với 3 lần đặt. "
            "Hành động: nhập thêm. Chỉ số theo dõi: số lần đặt. Ưu tiên: Cao.\n")


def chat_script(writer: ReportOutput | str | None = None) -> list:
    script = [planner("report"), ReportPlanOutput(title="Sản phẩm", questions=[Q1, Q2, " tổng số  đơn hàng? ", Q3]),
              planner(), SQLCandidate(sql=RANKING_SQL), planner(), SQLCandidate(sql=COUNT_SQL),
              planner("out_of_scope")]
    return script + ([writer] if writer is not None else [])


SETTINGS = dict(row_limit=100, max_repairs=1, planner=True, knowledge=False)


def _ask(client, sid, question=REQUEST):
    return events(client.post(f"/api/sessions/{sid}/ask", json={"question": question}))


def test_chat_report_runs_planned_steps_stores_them_and_checks_numbers(catalog, monkeypatch, tmp_path) -> None:
    llms = []

    def factory(_):
        llms.append(FakeLLM(chat_script(report_markdown())))
        return llms[-1]

    with make_client(catalog, monkeypatch, tmp_path, factory, settings=Settings(**SETTINGS)) as client:
        sid = create_session(client)
        stream = _ask(client, sid)
        names = [name for name, _ in stream]
        deltas = names.count("report_delta")
        assert deltas >= 2
        assert names == ["schema", "plan", "report_plan"] + ["report_step"] * 6 + ["report_writing"] \
            + ["report_delta"] * deltas + ["report", "answer", "end"]  # T60b: the text is written before the report
        assert stream[2][1]["questions"] == [Q1, Q2, Q3]  # the duplicate (case, spaces, "?") is dropped
        record = stream[-2][1]
        assert record["id"] == "kq_4" and record["status"] == "ok" and record["question_type"] == "report"
        assert [step["status"] for step in record["report_steps"]] == ["ok", "ok", "out_of_scope"]
        report = record["report"]
        markdown = report["markdown"]
        assert report["format"] == "markdown" and report["source"] == "llm"
        assert [(chart["ref"], chart["result_id"]) for chart in report["charts"]] == [("F2", "kq_2"), ("F1", "kq_1")]
        assert "Có 3 đơn hàng." in markdown and "75%" not in markdown and "Banana = 3" in markdown  # told by facts
        assert "- Banana dẫn đầu với 3 lần đặt." in markdown and "99 đơn" not in markdown
        assert "Ưu tiên nhập Banana" in markdown
        assert report["checked"]["replaced"] == 1 and report["checked"]["dropped"] == 1
        assert report["checked"]["decisions"] == 1
        steps = client.get(f"/api/sessions/{sid}/results").json()
        assert [item.get("origin") for item in steps[:3]] == ["report"] * 3
        assert steps[0]["facts"] and steps[0]["insight"] == ""
    assert not llms[0].script  # every scripted call was made, none more


def test_report_steps_are_capped_by_settings(catalog, monkeypatch, tmp_path) -> None:
    def factory(_):
        return FakeLLM([planner("report"), ReportPlanOutput(title="t", questions=[Q1, Q2, "Câu ba", "Câu bốn"]),
                        planner(), SQLCandidate(sql=RANKING_SQL), planner(), SQLCandidate(sql=COUNT_SQL),
                        "# T\n\nMở đầu."])  # no decisions call is scripted: the section then says so

    with make_client(catalog, monkeypatch, tmp_path, factory,
                     settings=Settings(**SETTINGS, report_steps=2)) as client:
        sid = create_session(client)
        record = _ask(client, sid)[-2][1]
    assert len(record["report_steps"]) == 2 and record["status"] == "ok"
    assert [chart["result_id"] for chart in record["report"]["charts"]] == ["kq_1", "kq_2"]  # told by facts
    assert record["report"]["markdown"].count("chart://F") == 2


def test_writer_failure_falls_back_to_facts_and_no_findings_is_an_error(catalog, monkeypatch, tmp_path) -> None:
    def factory(_):
        return FakeLLM(chat_script())  # the writer call runs out of script → LLMError

    with make_client(catalog, monkeypatch, tmp_path, factory, settings=Settings(**SETTINGS)) as client:
        record = _ask(client, create_session(client))[-2][1]
    assert record["status"] == "ok" and record["report"]["source"] == "facts"
    assert len(record["report"]["charts"]) == 2 and any("Không viết được báo cáo" in w for w in record["warnings"])

    def nothing(_):
        return FakeLLM([planner("report"), ReportPlanOutput(title="t", questions=[Q3]), planner("out_of_scope")])

    with make_client(catalog, monkeypatch, tmp_path / "b", nothing, settings=Settings(**SETTINGS)) as client:
        record = _ask(client, create_session(client))[-2][1]
    assert record["status"] == "error" and record["report"]["markdown"] == ""


def test_pipeline_stops_at_report_only_when_asked(catalog) -> None:
    llm = FakeLLM([planner("report")])
    answer = Answer(question=REQUEST)
    list(Pipeline(catalog, llm, Settings(planner=True, knowledge=False)).stream_into(answer, stop_on_report=True))
    assert answer.sql is None and len(llm.calls) == 1
    llm = FakeLLM([planner("report"), SQLCandidate(sql=COUNT_SQL)])
    answer = Pipeline(catalog, llm, Settings(planner=True, knowledge=False)).run(REQUEST)
    assert answer.sql == COUNT_SQL  # without the flag (benchmark, report steps) a report request is one analysis


def test_page_report_uses_chosen_results_and_rejects_bad_cards(catalog, monkeypatch, tmp_path) -> None:
    scripts = [[SQLCandidate(sql=RANKING_SQL)], [SQLCandidate(sql=COUNT_SQL)], [SQLCandidate(sql="SELECT nope")],
               [report_markdown()]]
    calls = []

    def factory(_):
        calls.append(FakeLLM(scripts.pop(0) if scripts else []))
        return calls[-1]

    settings = Settings(row_limit=100, max_repairs=0, planner=False, knowledge=False)
    with make_client(catalog, monkeypatch, tmp_path, factory, settings=settings) as client:
        sid = create_session(client)
        for question in ("Xếp hạng sản phẩm", "Đếm đơn", "Lỗi"):
            _ask(client, sid, question)
        url = f"/api/sessions/{sid}/report"
        cards = [{"session_id": sid, "result_id": "kq_2"}, {"session_id": sid, "result_id": "kq_1"}]
        for bad in ("kq_3", "kq_99"):
            response = client.post(url, json={"cards": [{"session_id": sid, "result_id": bad}]})
            assert response.status_code == 400, bad
        assert client.post(url, json={"cards": cards + cards[:1]}).status_code == 422
        stream = events(client.post(url, json={"cards": cards, "focus": "Tổng quan đơn hàng"}))
        names = [name for name, _ in stream]
        assert names == ["report_plan", "report_writing"] + ["report_delta"] * (len(names) - 5) \
            + ["report", "answer", "end"]
        assert stream[0][1] == {"title": "", "questions": [], "chosen": 2}  # extra = 0: no planning call
        record = stream[-2][1]
        assert record["question"] == "Tổng quan đơn hàng" and record["question_type"] == "report"
        assert [chart["result_id"] for chart in record["report"]["charts"]] == ["kq_1", "kq_2"]  # text order
        assert record["report"]["source"] == "llm" and record["report"]["format"] == "markdown"
        report_card = [{"session_id": sid, "result_id": record["id"]}]
        assert client.post(url, json={"cards": report_card}).status_code == 400  # a report is not a finding


def test_report_edit_keeps_references_and_marks_user_text(catalog, monkeypatch, tmp_path) -> None:
    def factory(_):
        return FakeLLM(chat_script(report_markdown()))

    def v1_record(checked, findings, source, page):  # T60b: an old (section) record, as T18a stored it
        return compose_report(report_output(), findings, REQUEST)

    monkeypatch.setattr("viqa.report.markdown_record", v1_record)

    with make_client(catalog, monkeypatch, tmp_path, factory, settings=Settings(**SETTINGS)) as client:
        sid = create_session(client)
        record = _ask(client, sid)[-2][1]
        url = f"/api/sessions/{sid}/results/{record['id']}/report"
        second = record["report"]["sections"][1]
        body = {"title": "Báo cáo đã sửa", "summary": ["Tóm tắt của tôi"], "recommendations": ["Làm A"],
                "sections": [{"heading": "Mục mới", "text": "Tự viết 123.", "session_id": sid,
                              "result_id": second["result_id"]}]}
        response = client.put(url, json=body)
        assert response.status_code == 200
        saved = client.get(f"/api/sessions/{sid}/results/{record['id']}").json()["report"]
        assert saved["edited"] is True and saved["title"] == "Báo cáo đã sửa"
        assert saved["sections"] == [{**second, "heading": "Mục mới", "text": "Tự viết 123.", "source": "user"}]
        stray = {**body, "sections": [{**body["sections"][0], "result_id": "kq_99"}]}
        assert client.put(url, json=stray).status_code == 400
        assert client.put(f"/api/sessions/{sid}/results/kq_1/report", json=body).status_code == 400
        assert client.put(f"/api/sessions/{sid}/results/kq_77/report", json=body).status_code == 404


def test_compose_report_tells_every_usable_finding_once() -> None:
    a = Finding("A?", "ok", Facts(["so: 5."]), "s", "kq_1")
    b = Finding("B?", "ok", Facts(["tong: 7."]), "s", "kq_2")
    empty = Finding("C?", "empty", Facts(), "s", "kq_3")
    output = report_output(sections=[ReportSectionOutput(finding=1, heading="A có 5", text="Có 7."),
                                     ReportSectionOutput(finding=1, heading="Lặp", text="Có 5.")], summary=[])
    report = compose_report(output, [a, empty, b], "Báo cáo")
    assert [part["result_id"] for part in report["sections"]] == ["kq_1", "kq_2"]
    assert report["sections"][0]["heading"] == "A có 5" and report["sections"][0]["source"] == "facts"
    assert "Không có dữ liệu cho câu: C?" in report["limitations"]


def test_dev_fake_answers_the_sample_report_request() -> None:
    llm = ScriptedLLM()
    messages = [{"role": "user", "content": REPORT_REQUEST}]
    assert llm.complete(messages, PlannerOutput)[0].question_type == "report"
    assert llm.complete(messages, ReportPlanOutput)[0].questions == REPORT_QUESTIONS
    assert llm.complete(messages, ReportOutput)[0].sections == []
    other = [{"role": "user", "content": REPORT_QUESTIONS[0]}]
    assert llm.complete(other, PlannerOutput)[0].question_type == "analyze"


def test_a_step_the_planner_calls_a_report_still_runs_as_an_analysis(catalog, monkeypatch, tmp_path) -> None:
    def factory(_):
        return FakeLLM([planner("report"), ReportPlanOutput(title="t", questions=[Q2]),
                        planner("report"), SQLCandidate(sql=COUNT_SQL),
                        "# T\n\n## Đơn\n\n![Đơn](chart://F1)\n\nCó 3 đơn."])

    with make_client(catalog, monkeypatch, tmp_path, factory, settings=Settings(**SETTINGS)) as client:
        record = _ask(client, create_session(client))[-2][1]
    assert record["report_steps"][0]["status"] == "ok" and record["report"]["source"] == "llm"
    assert "Có 3 đơn." in record["report"]["markdown"]


def test_a_provider_timeout_in_the_writer_still_gives_a_report_from_facts(catalog, monkeypatch, tmp_path) -> None:
    def timeout(_messages):
        raise TimeoutError("Request timed out")

    def factory(_):
        return FakeLLM(chat_script() + [timeout, timeout])  # T60f: a failed short draft is written once more

    with make_client(catalog, monkeypatch, tmp_path, factory, settings=Settings(**SETTINGS)) as client:
        record = _ask(client, create_session(client))[-2][1]
    assert record["status"] == "ok" and record["report"]["source"] == "facts"
    assert len(record["report_steps"]) == 3 and any("TimeoutError" in w for w in record["warnings"])


def _result(columns, types, rows):
    from viqa.contracts import ExecutionResult
    return ExecutionResult(columns=columns, column_types=types, rows=rows, row_count=len(rows))


def test_facts_for_two_dimensions_never_read_a_trend_along_the_first_one() -> None:
    from viqa.insight import compute_facts
    rows = [["2018-01-01", "AC", 2], ["2018-01-01", "SP", 3253], ["2018-02-01", "TO", 13]]
    facts = compute_facts(_result(["thang", "bang", "so_don"], ["DATE", "VARCHAR", "BIGINT"], rows), None)
    text = " ".join(facts.lines)
    assert "tăng" not in text and "Cao nhất: 2018-01, SP với so_don = 3.253." in facts.lines


def test_facts_treat_a_few_distinct_whole_numbers_as_categories() -> None:
    from viqa.insight import compute_facts
    rows = [[1, 10], [2, 4], [3, 6], [4, 20], [5, 60]]
    facts = compute_facts(_result(["review_score", "so_luong"], ["BIGINT", "BIGINT"], rows), None)
    assert "Cao nhất: 5 với so_luong = 60." in facts.lines and "5 chiếm 60,0% tổng." in facts.lines
    measures = compute_facts(_result(["gia", "phi"], ["DOUBLE", "DOUBLE"], [[1.5, 2.0], [2.5, 3.0]]), None)
    assert measures.lines == ["Kết quả có 2 dòng."]
