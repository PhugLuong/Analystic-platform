"""T37: the Vietnamese-store development set is well formed and shares no question with another set; the importer
note about dropped rows names only the non-zero parts."""
from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

import duckdb
import pytest
import yaml

from viqa.bench.cases import load_cases
from viqa.workspaces import SourceFile, import_workspace

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "bench" / "vnstore" / "cases_dev.yaml"
DB = Path(os.environ.get("VIQA_VNSTORE_DB", ROOT.parent / "data" / "vnstore.duckdb"))
TIME_FORMS = set(range(1, 14))


def _questions(path: Path) -> list[str]:
    """Only the `question` field of a case file (the frozen sets are never read any other way)."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [str(item["question"]).strip().lower() for item in document["cases"]]


def test_cases_shape():
    first_line = CASES.read_text(encoding="utf-8").splitlines()[0]
    assert "Bộ phát triển cửa hàng Việt T37" in first_line and "không dùng làm số liệu báo cáo" in first_line
    cases = load_cases(CASES)
    assert len(cases) == 25
    assert [case.id for case in cases] == [f"vd{n:02d}" for n in range(1, 26)]
    assert len({case.id for case in cases}) == 25
    assert dict(Counter(case.group for case in cases)) == {
        "time_window": 13, "single_table": 3, "multi_table": 4, "aggregate_rank": 3, "out_of_scope": 2}
    assert all(case.split == "dev" and case.source.startswith("vnstore-dev-1611:") for case in cases)
    for case in cases:
        assert (case.gold_sql is None) == (case.group == "out_of_scope"), case.id
    assert len({case.question.strip().lower() for case in cases}) == 25


def test_time_forms_are_all_covered():
    forms = {int(case.notes.split(":")[0].split()[1]) for case in load_cases(CASES) if case.notes.startswith("dạng ")}
    assert forms == TIME_FORMS


def test_questions_do_not_repeat_other_sets():
    own = _questions(CASES)
    assert len(own) == 25
    others: set[str] = set()
    for path in sorted((ROOT / "bench").rglob("cases*.yaml")):
        if path != CASES:
            others |= set(_questions(path))
    assert len(others) > 100
    assert not [question for question in own if question in others]


def test_questions_state_the_year():
    for case in load_cases(CASES):
        if case.group == "time_window":
            assert any(str(year) in case.question for year in (2024, 2025)), case.id
        assert "tháng trước" not in case.question and "năm nay" not in case.question, case.id


def _import_note(tmp_path: Path, content: str) -> str:
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "src.csv"
    path.write_text(content, encoding="utf-8")
    root = tmp_path / "ws"
    workspace = import_workspace([SourceFile(path, "bc.csv")], root, "t37")
    manifest = yaml.safe_load((root / workspace["id"] / "manifest.yaml").read_text(encoding="utf-8"))
    return manifest["tables"][workspace["tables"][0]["name"]]["description_vi"]


BASE = 'Dữ liệu tải lên từ file "bc.csv"'


@pytest.mark.parametrize(("content", "suffix"), [
    ("BÁO CÁO\nSản phẩm,Số lượng,Giá\nÁo,2,10\nQuần,3,20\nTổng cộng,5,\n",
     "; bỏ 1 dòng tiêu đề phía trên và 1 dòng tổng ở cuối"),
    ("BÁO CÁO\nSản phẩm,Số lượng,Giá\nÁo,2,10\nQuần,3,20\n", "; bỏ 1 dòng tiêu đề phía trên"),
    ("Sản phẩm,Số lượng,Giá\nÁo,2,10\nQuần,3,20\nTổng cộng,5,\n", "; bỏ 1 dòng tổng ở cuối"),
    ("Sản phẩm,Số lượng,Giá\nÁo,2,10\nQuần,3,20\n", ""),
])
def test_dropped_rows_note_names_only_nonzero_parts(tmp_path, content, suffix):
    note = _import_note(tmp_path, content)
    assert note == BASE + suffix
    if "dòng tổng" not in suffix:
        assert "0 dòng" not in note and "dòng tổng" not in note


@pytest.mark.skipif(not DB.is_file(), reason="chưa dựng vnstore.duckdb")
def test_gold_sql_runs_and_is_not_empty():
    con = duckdb.connect(str(DB), read_only=True)
    try:
        for case in load_cases(CASES):
            if case.gold_sql is None:
                continue
            rows = con.execute(case.gold_sql).fetchall()
            assert rows, case.id
            assert all(value is not None for row in rows for value in row), case.id
    finally:
        con.close()
