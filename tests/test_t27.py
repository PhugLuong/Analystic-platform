"""T27: SQL that sqlglot cannot even tokenize (e.g. an unterminated string) is a repairable SQL error, not a crash.

Found on BIRD superstore ss06 (11/11): Mistral produced `... = 'Xerox 195` without the closing quote; sqlglot raised
TokenError (not ParseError), nothing caught it and the question ended as an internal error.
"""
from __future__ import annotations

from tests.test_pipeline import GOOD_SQL, QUESTION, SETTINGS
from viqa.bench.linking import extract_schema_refs
from viqa.contracts import SQLCandidate
from viqa.followup import compose_followup
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.safety import check_read_only

UNTERMINATED = "SELECT * FROM products WHERE product_name = 'Banana"


def test_unterminated_string_is_rejected_as_repairable():
    verdict = check_read_only(UNTERMINATED, {"products"})
    assert not verdict.ok and verdict.repairable and "Không phân tích được SQL" in verdict.reason


def test_pipeline_repairs_an_untokenizable_query(catalog):
    llm = FakeLLM([SQLCandidate(sql=UNTERMINATED), SQLCandidate(sql=GOOD_SQL)])
    answer = Pipeline(catalog, llm, SETTINGS).run(QUESTION)
    assert answer.error is None and answer.sql == GOOD_SQL
    assert [a.stage for a in answer.attempts] == ["initial", "repair"]


def test_helpers_tolerate_untokenizable_sql():
    assert extract_schema_refs(UNTERMINATED) is None
    try:
        compose_followup(UNTERMINATED, "kq_1", "SELECT 1")
    except Exception as error:  # noqa: BLE001 - only the documented error type is allowed
        assert type(error).__name__ == "FollowUpCompositionError", type(error)
