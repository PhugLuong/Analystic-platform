"""T59b: JOIN fan-out check, the SQL conventions in sql.md, and the pipeline repair."""
from __future__ import annotations

import os
from pathlib import Path

import duckdb
import pytest

from viqa import prompts
from viqa.bench.cases import load_cases
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import ColumnInfo, ForeignKey, SchemaContext, SQLCandidate, TableInfo
from viqa.fanout import check_fanout
from viqa.llm import FakeLLM
from viqa.manifest import load_manifest
from viqa.pipeline import Pipeline

ROOT = Path(__file__).resolve().parents[1]


def _table(name: str, cols: list[str], pk: list[str] | None = None) -> TableInfo:
    return TableInfo(name=name, columns=[ColumnInfo(name=c, dtype="INTEGER") for c in cols], primary_key=pk or [])


SCHEMA = SchemaContext(
    tables=[
        _table("don", ["ma_don", "ma_khach"], ["ma_don"]),
        _table("chi_tiet", ["ma_don", "ma_hang", "gia"]),
        _table("danh_gia", ["ma_don", "diem"]),
        _table("thanh_toan", ["ma_don", "so_tien"]),
        _table("hang", ["ma_hang", "nhom", "ma_nhom_hang"], ["ma_hang"]),
        _table("nhom", ["ma_nhom_hang", "ten_nhom"], ["ma_nhom_hang"]),
    ],
    foreign_keys=[ForeignKey(table="chi_tiet", column="ma_don", ref_table="don", ref_column="ma_don")],
)


def _load(db) -> None:
    db.execute("CREATE TABLE don (ma_don INTEGER, ma_khach INTEGER)")
    db.execute("INSERT INTO don VALUES (1, 10), (2, 11)")
    db.execute("CREATE TABLE chi_tiet (ma_don INTEGER, ma_hang INTEGER, gia INTEGER)")
    db.execute("INSERT INTO chi_tiet VALUES (1, 1, 5), (1, 2, 7), (2, 1, 9)")
    db.execute("CREATE TABLE danh_gia (ma_don INTEGER, diem INTEGER)")
    db.execute("INSERT INTO danh_gia VALUES (1, 4), (2, 5)")
    db.execute("CREATE TABLE thanh_toan (ma_don INTEGER, so_tien INTEGER)")
    db.execute("INSERT INTO thanh_toan VALUES (1, 6), (1, 6), (2, 9)")
    db.execute("CREATE TABLE hang (ma_hang INTEGER, nhom INTEGER, ma_nhom_hang INTEGER)")
    db.execute("INSERT INTO hang VALUES (1, 1, 1), (2, 2, 1)")
    db.execute("CREATE TABLE nhom (ma_nhom_hang INTEGER, ten_nhom INTEGER)")
    db.execute("INSERT INTO nhom VALUES (1, 7)")


@pytest.fixture()
def con():
    db = duckdb.connect()
    _load(db)
    yield db
    db.close()


def _check(con, sql):
    return check_fanout(sql, SCHEMA, con)


def test_aggregate_over_a_repeated_row_is_flagged(con):
    finding = _check(con, "SELECT AVG(dg.diem) FROM danh_gia dg JOIN chi_tiet ct ON ct.ma_don = dg.ma_don")
    assert finding is not None
    assert "Bảng chi_tiet có nhiều dòng cho mỗi giá trị chi_tiet.ma_don" in finding.message
    assert "mỗi dòng của danh_gia bị lặp và AVG trên danh_gia.diem" in finding.message
    assert "EXISTS hoặc IN" in finding.message
    assert finding.user_message == "Truy vấn có thể tính lặp danh_gia.diem do JOIN với chi_tiet."
    finding = _check(con, "SELECT SUM(ct.gia) FROM chi_tiet ct JOIN thanh_toan tt ON tt.ma_don = ct.ma_don")
    assert finding is not None
    assert "Bảng thanh_toan" in finding.message and "SUM trên chi_tiet.gia" in finding.message
    assert finding.user_message == "Truy vấn có thể tính lặp chi_tiet.gia do JOIN với thanh_toan."


def test_flagged_inside_a_cte_and_with_using_and_bare_columns(con):
    cte = ("WITH x AS (SELECT AVG(dg.diem) AS d FROM danh_gia dg JOIN chi_tiet ct ON ct.ma_don = dg.ma_don) "
           "SELECT d FROM x")
    assert _check(con, cte) is not None
    finding = _check(con, "SELECT SUM(so_tien) FROM thanh_toan JOIN chi_tiet USING (ma_don)")
    assert finding is not None and "Bảng chi_tiet" in finding.message and "thanh_toan.so_tien" in finding.message
    assert _check(con, "SELECT AVG(diem) FROM danh_gia dg JOIN chi_tiet ct ON ct.ma_don = dg.ma_don") is not None


def test_indirect_edge_is_flagged(con):
    finding = _check(con, "SELECT AVG(dg.diem) FROM danh_gia dg JOIN don d ON d.ma_don = dg.ma_don "
                          "JOIN chi_tiet ct ON ct.ma_don = d.ma_don")
    assert finding is not None and "Bảng chi_tiet có nhiều dòng" in finding.message
    assert "danh_gia.diem" in finding.message


def test_not_flagged(con):
    for sql in (
        "SELECT SUM(ct.gia) FROM chi_tiet ct JOIN don d ON d.ma_don = ct.ma_don JOIN hang h ON h.ma_hang = ct.ma_hang",
        "SELECT AVG(dg.diem) FROM danh_gia dg WHERE EXISTS (SELECT 1 FROM chi_tiet ct WHERE ct.ma_don = dg.ma_don)",
        "SELECT AVG(dg.diem) FROM danh_gia dg WHERE dg.ma_don IN (SELECT ma_don FROM chi_tiet)",
        "SELECT COUNT(DISTINCT d.ma_don) FROM don d JOIN chi_tiet ct ON ct.ma_don = d.ma_don",
        "SELECT COUNT(*), MIN(dg.diem), MAX(dg.diem) FROM danh_gia dg JOIN chi_tiet ct ON ct.ma_don = dg.ma_don",
        "SELECT SUM(DISTINCT dg.diem) FROM danh_gia dg JOIN chi_tiet ct ON ct.ma_don = dg.ma_don",
        "SELECT SUM(ct.gia) FROM chi_tiet ct JOIN (SELECT ma_don, SUM(so_tien) g FROM thanh_toan GROUP BY ma_don) x "
        "ON x.ma_don = ct.ma_don",
        "SELECT ct.ma_don, AVG(dg.diem) FROM danh_gia dg JOIN chi_tiet ct ON ct.ma_don = dg.ma_don "
        "GROUP BY ct.ma_don",
        # chain T -> h -> n: h.ma_nhom_hang repeats but sits nearer to T than the unique n.ma_nhom_hang
        "SELECT n.ten_nhom, SUM(ct.gia) FROM chi_tiet ct JOIN hang h ON h.ma_hang = ct.ma_hang "
        "JOIN nhom n ON n.ma_nhom_hang = h.ma_nhom_hang GROUP BY n.ten_nhom",
        "SELECT SUM(ct.gia) FROM chi_tiet ct WHERE ct.",
        "",
    ):
        assert _check(con, sql) is None, sql


def test_cursor_error_returns_none():
    empty = duckdb.connect()  # no tables: every probe fails
    sql = "SELECT AVG(dg.diem) FROM danh_gia dg JOIN chi_tiet ct ON ct.ma_don = dg.ma_don"
    assert check_fanout(sql, SCHEMA, empty) is None
    empty.close()


def test_uniqueness_is_probed_once_per_column(con):
    class Spy:
        def __init__(self):
            self.queries = []

        def execute(self, query):
            self.queries.append(query)
            return con.execute(query)

    spy = Spy()
    sql = ("SELECT SUM(ct.gia), AVG(ct.gia) FROM chi_tiet ct JOIN danh_gia dg ON dg.ma_don = ct.ma_don "
           "JOIN don d ON d.ma_don = ct.ma_don")
    assert check_fanout(sql, SCHEMA, spy) is None
    assert len(spy.queries) == len(set(spy.queries)) == 2


# ---- pipeline ------------------------------------------------------------------------------------------------------

BAD = "SELECT AVG(dg.diem) AS d FROM danh_gia dg JOIN chi_tiet ct ON ct.ma_don = dg.ma_don"
GOOD = "SELECT AVG(dg.diem) AS d FROM danh_gia dg WHERE EXISTS (SELECT 1 FROM chi_tiet ct WHERE ct.ma_don = dg.ma_don)"
QUESTION = "Điểm đánh giá trung bình của các đơn có chi tiết là bao nhiêu?"


@pytest.fixture()
def catalog(tmp_path):
    path = tmp_path / "f.duckdb"
    db = duckdb.connect(str(path))
    _load(db)
    db.close()
    cat = Catalog(str(path))
    yield cat
    cat.close()


def _run(catalog, scripted, **settings):
    llm = FakeLLM([SQLCandidate(sql=s) for s in scripted])
    base = dict(max_repairs=2, row_limit=100, query_timeout_s=5, planner=False)
    base.update(settings)
    return Pipeline(catalog, llm, Settings(**base)).run(QUESTION), llm


def test_pipeline_repairs_a_fan_out(catalog):
    answer, llm = _run(catalog, [BAD, GOOD])
    assert answer.sql == GOOD and answer.error is None
    assert answer.attempts[0].lint_rejected and not answer.attempts[1].lint_rejected
    assert len(llm.calls) == 2 and "Bảng chi_tiet có nhiều dòng" in llm.calls[1][0]["content"]


def test_pipeline_switch_off(catalog, monkeypatch):
    monkeypatch.setenv("VIQA_SQL_FANOUT_CHECK", "0")
    assert Settings().sql_fanout_check is False
    answer, llm = _run(catalog, [BAD, GOOD], sql_fanout_check=False)
    assert answer.sql == BAD and len(llm.calls) == 1
    assert not any(a.lint_rejected for a in answer.attempts)
    monkeypatch.delenv("VIQA_SQL_FANOUT_CHECK")
    assert Settings().sql_fanout_check is True


# ---- sql.md --------------------------------------------------------------------------------------------------------

def test_sql_prompt_does_not_have_the_two_removed_conventions():
    # T59e: the "Không để JOIN làm lặp dòng" and "Đếm lượt" lines made Mistral regress, so removed.
    raw = (ROOT / "src" / "viqa" / "prompts" / "sql.md").read_text(encoding="utf-8")
    assert "Không để JOIN làm lặp dòng" not in raw
    assert 'Đếm "lượt"' not in raw
    rendered = prompts.render("sql", schema="S", examples="")
    assert "Không để JOIN làm lặp dòng" not in rendered and 'Đếm "lượt"' not in rendered


# ---- bench gold ----------------------------------------------------------------------------------------------------

DATA = Path(os.environ.get("VIQA_EXT_DATA", ROOT.parent / "data"))
OLIST_DB = Path(os.environ.get("VIQA_OLIST_DB", DATA / "olist.duckdb"))
VNSTORE_DB = Path(os.environ.get("VIQA_VNSTORE_DB", DATA / "vnstore.duckdb"))


def _flagged(db: Path, manifest: Path, files: list[Path]) -> list[str]:
    catalog = Catalog(db, manifest=load_manifest(manifest))
    try:
        schema = catalog.schema_context()
        out = []
        for path in files:
            for case in load_cases(path):
                if case.split == "dev" and case.gold_sql:
                    finding = check_fanout(case.gold_sql, schema, catalog.cursor())
                    if finding:
                        text = f"{path.name}:{case.id}: {finding.user_message}"
                        out.append(text.encode("ascii", "backslashreplace").decode())
        return out
    finally:
        catalog.close()


def test_gold_dev_sets_flagged_list_is_informational(capsys):
    retail = ROOT / "bench" / "retail"
    runs = []
    if OLIST_DB.is_file():
        runs.append((OLIST_DB, retail / "manifest.yaml", [retail / "cases.yaml", retail / "cases_dev2.yaml"]))
    if VNSTORE_DB.is_file():
        vn = ROOT / "bench" / "vnstore"
        runs.append((VNSTORE_DB, vn / "manifest.yaml", [vn / "cases_dev.yaml"]))
    if not runs:
        pytest.skip("không có file CSDL")
    for run in runs:
        flagged = _flagged(*run)
        with capsys.disabled():
            print(f"\n[T59b gold flagged {run[0].name}] {len(flagged)}", *flagged, sep="\n  ")
