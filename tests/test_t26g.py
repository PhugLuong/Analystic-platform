"""T26g: the few most relevant knowledge cards and compact date labels in the facts."""
from __future__ import annotations

from datetime import date, datetime

from tests.test_api_app import create_session, events, make_client
from viqa.config import Settings
from viqa.contracts import ExecutionResult, SQLCandidate
from viqa.insight import compute_facts
from viqa.knowledge import BUILTIN_DIR, KnowledgeStore
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline

SQL = "SELECT COUNT(*) AS so_don FROM orders"


def run(catalog, tmp_path, question):
    store = KnowledgeStore(BUILTIN_DIR, tmp_path / "custom")
    settings = Settings(planner=False, knowledge=True, insight=False)
    events_ = list(Pipeline(catalog, FakeLLM([SQLCandidate(sql=SQL)] * 3), settings, store).stream(question))
    return store, events_[-1].payload["answer"]


def test_knowledge_top_is_short_relevant_and_never_always_apply(catalog, tmp_path):
    store, answer = run(catalog, tmp_path, "Doanh thu theo tháng năm 2017")
    top = answer["knowledge_top"]
    assert 0 < len(top) <= 3 and set(top) <= set(answer["knowledge_ids"])
    assert not any(store.get(item_id).always_apply for item_id in top)


def test_nonsense_question_has_no_top_cards(catalog, tmp_path):
    assert run(catalog, tmp_path, "zzzz")[1]["knowledge_top"] == []


def test_api_record_lists_top_refs_with_titles(catalog, monkeypatch, tmp_path):
    settings = Settings(row_limit=100, max_repairs=1, planner=False, knowledge=True)
    with make_client(catalog, monkeypatch, tmp_path, settings=settings) as client:
        sid = create_session(client)
        body = {"question": "Doanh thu theo tháng năm 2017"}
        answer = events(client.post(f"/api/sessions/{sid}/ask", json=body))[-2][1]
        refs = answer["knowledge_top_refs"]
        assert refs and len(refs) <= 3 and all(set(ref) == {"id", "title"} for ref in refs)
        titles = {ref["id"]: ref["title"] for ref in answer["knowledge_refs"]}
        assert all(titles[ref["id"]] == ref["title"] for ref in refs)


def facts(label_type, labels, dtype="TIMESTAMP"):
    rows = [[label, float(10 * (i + 1))] for i, label in enumerate(labels)]
    result = ExecutionResult(columns=["thang", "doanh_thu"], column_types=[dtype, "DOUBLE"], rows=rows,
                             row_count=len(rows))
    return "\n".join(compute_facts(result, None).lines)


def test_midnight_datetime_is_a_plain_day():
    text = facts(datetime, [datetime(2018, 3, 15), datetime(2018, 3, 17)])
    assert "2018-03-15" in text and "00:00" not in text


def test_first_of_month_labels_become_year_month_and_still_a_trend():
    text = facts(datetime, [datetime(2018, 1, 1), datetime(2018, 2, 1)])
    assert "2018-01" in text and "2018-02" in text and "2018-01-01" not in text
    assert "từ 10 (2018-01) đến 20 (2018-02)" in text


def test_hour_is_kept_without_seconds():
    text = facts(datetime, [datetime(2018, 3, 15, 14, 30, 59), datetime(2018, 3, 16, 9, 5)])
    assert "2018-03-15 14:30" in text and "14:30:59" not in text and "2018-03-16 09:05" in text


def test_date_values_and_strings_are_compacted():
    assert "2018-03-15" in facts(date, [date(2018, 3, 15), date(2018, 3, 16)], "DATE")
    text = facts(str, ["2018-01-01 00:00:00", "2018-02-01T00:00:00"], "VARCHAR")
    assert "2018-01" in text and "00:00" not in text
