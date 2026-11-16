from __future__ import annotations

import duckdb
import pytest

from viqa import prompts
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import ColumnInfo, SchemaContext, SQLCandidate, TableInfo
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.valuecheck import check_values


def _table(name: str, *cols: tuple[str, str]) -> TableInfo:
    return TableInfo(name=name, columns=[ColumnInfo(name=c, dtype=t) for c, t in cols])


SCHEMA = SchemaContext(tables=[
    _table("c", ("ten", "VARCHAR"), ("ten_pt", "VARCHAR"), ("ten_en", "VARCHAR"), ("n", "INTEGER"), ("d", "DATE")),
    _table("f", ("ten", "VARCHAR"), ("v", "INTEGER")),
])


@pytest.fixture()
def con(tmp_path):
    db = duckdb.connect(str(tmp_path / "v.duckdb"))
    db.execute("CREATE TABLE c (ten VARCHAR, ten_pt VARCHAR, ten_en VARCHAR, n INTEGER, d DATE)")
    db.execute("INSERT INTO c VALUES ('Toys', 'brinquedos', 'toys', 1, DATE '2024-01-01'),"
               " ('Đồ uống', 'bebidas', 'drinks', 2, DATE '2024-02-01')")
    db.execute("CREATE TABLE f (ten VARCHAR, v INTEGER)")
    db.execute("INSERT INTO f VALUES ('x', 1)")
    yield db
    db.close()


def _check(con, sql):
    return check_values(sql, SCHEMA, con)


def test_existing_value_passes(con):
    assert _check(con, "SELECT COUNT(*) FROM c WHERE c.ten = 'Toys'") is None
    assert _check(con, "SELECT COUNT(*) FROM c WHERE 'Toys' = ten") is None


def test_missing_value_suggests_near_value(con):
    finding = _check(con, "SELECT COUNT(*) FROM c WHERE ten_en = 'toy'")
    assert finding is not None
    assert "'toy' không có trong cột c.ten_en" in finding.message and "'toys'" in finding.message
    assert finding.user_message == "Đã sửa điều kiện lọc theo giá trị có trong dữ liệu."


def test_case_and_accent_variants_are_suggested(con):
    for wrong in ("Đồ Uống", "Do uong"):
        finding = _check(con, f"SELECT COUNT(*) FROM c WHERE ten = '{wrong}'")
        assert finding is not None and "'Đồ uống'" in finding.message
        assert "khác hoa thường hoặc dấu" in finding.message


def test_value_found_in_another_column(con):
    finding = _check(con, "SELECT COUNT(*) FROM c WHERE ten_pt = 'toys'")
    assert finding is not None and "c.ten_en" in finding.message and "có trong cột" in finding.message


def test_in_list_reports_the_wrong_value(con):
    finding = _check(con, "SELECT COUNT(*) FROM c WHERE ten_en IN ('toys', 'ghost', 'drinks')")
    assert finding is not None and "'ghost'" in finding.message
    assert _check(con, "SELECT COUNT(*) FROM c WHERE ten_en IN ('toys', 'drinks')") is None


def test_not_checked_cases(con):
    for sql in (
        "SELECT COUNT(*) FROM c WHERE ten LIKE '%zzz%'",
        "SELECT COUNT(*) FROM c WHERE ten ILIKE 'zzz'",
        "SELECT COUNT(*) FROM c WHERE ten <> 'zzz'",
        "SELECT COUNT(*) FROM c WHERE n = 99",
        "SELECT COUNT(*) FROM c WHERE d = DATE '2099-01-01'",
        "SELECT COUNT(*) FROM c WHERE d = '2099-01-01'",
        "WITH k AS (SELECT ten AS x FROM c) SELECT COUNT(*) FROM k WHERE x = 'zzz'",
        "SELECT COUNT(*) FROM c WHERE ten = ten_en",
        "SELECT COUNT(*) FROM c WHERE ten = ",
    ):
        assert _check(con, sql) is None, sql


def test_alias_resolution_and_ambiguity(con):
    assert _check(con, "SELECT 1 FROM c a JOIN f b ON a.ten = b.ten WHERE b.ten = 'x'") is None
    finding = _check(con, "SELECT 1 FROM c a JOIN f b ON a.ten = b.ten WHERE b.ten = 'zzz'")
    assert finding is not None and "f.ten" in finding.message
    assert _check(con, "SELECT 1 FROM c a JOIN f b ON a.ten = b.ten WHERE ten = 'zzz'") is None  # ambiguous


def test_database_error_returns_none(tmp_path):
    db = duckdb.connect(str(tmp_path / "empty.duckdb"))  # no tables: every query fails
    assert check_values("SELECT 1 FROM c WHERE ten = 'x'", SCHEMA, db) is None
    db.close()


# ---- pipeline ------------------------------------------------------------------------------------------------------

GOOD = "SELECT COUNT(*) AS n FROM c WHERE ten_en = 'toys'"
BAD = "SELECT COUNT(*) AS n FROM c WHERE ten_pt = 'toys'"
QUESTION = "Có bao nhiêu sản phẩm toys?"


@pytest.fixture()
def catalog(tmp_path):
    path = tmp_path / "p.duckdb"
    db = duckdb.connect(str(path))
    db.execute("CREATE TABLE c (ten VARCHAR, ten_pt VARCHAR, ten_en VARCHAR)")
    db.execute("INSERT INTO c VALUES ('Toys', 'brinquedos', 'toys'), ('Do', 'bebidas', 'drinks')")
    db.close()
    cat = Catalog(str(path))
    yield cat
    cat.close()


def _run(catalog, scripted, **settings):
    llm = FakeLLM([SQLCandidate(sql=s) for s in scripted])
    base = dict(max_repairs=2, row_limit=100, query_timeout_s=5, planner=False)
    base.update(settings)
    return Pipeline(catalog, llm, Settings(**base)).run(QUESTION), llm


def test_pipeline_repairs_once_for_a_wrong_value(catalog):
    answer, llm = _run(catalog, [BAD, GOOD])
    assert answer.sql == GOOD and answer.error is None
    assert answer.attempts[0].lint_rejected and answer.attempts[0].stage == "initial"
    assert not answer.attempts[1].lint_rejected
    assert len(llm.calls) == 2 and "c.ten_en" in llm.calls[1][0]["content"]
    assert answer.result is not None and answer.result.rows[0][0] == 1


def test_value_check_shares_the_single_repair_budget(catalog):
    other_bad = "SELECT COUNT(*) AS n FROM c WHERE ten_pt = 'drinks'"
    answer, llm = _run(catalog, [BAD, other_bad, GOOD])
    assert sum(a.lint_rejected for a in answer.attempts) == 1
    assert len(llm.calls) == 2 and answer.sql == other_bad
    assert answer.warnings == ["Đã sửa điều kiện lọc theo giá trị có trong dữ liệu."]


def test_value_check_switch_off(catalog, monkeypatch):
    monkeypatch.setenv("VIQA_SQL_VALUE_CHECK", "0")
    assert Settings().sql_value_check is False
    answer, llm = _run(catalog, [BAD, GOOD], sql_value_check=False)
    assert answer.sql == BAD and len(llm.calls) == 1
    assert not any(a.lint_rejected for a in answer.attempts)
    monkeypatch.delenv("VIQA_SQL_VALUE_CHECK")
    assert Settings().sql_value_check is True


def test_planner_prompt_forbids_substituting_concepts():
    text = prompts.load("planner")
    assert "không thay bằng một cột khác nghĩa" in text
