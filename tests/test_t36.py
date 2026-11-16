"""T36: the Vietnamese-store test set (synthetic grocery chain) is well formed, deterministic, no repeated question."""
from __future__ import annotations

import importlib.util
import os
from collections import Counter
from pathlib import Path

import duckdb
import pytest
import yaml

from viqa.bench.cases import load_cases
from viqa.datasets import vnstore

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "bench" / "vnstore"
CASES = BENCH / "cases.yaml"
DB = Path(os.environ.get("VIQA_VNSTORE_DB", ROOT.parent / "data" / "vnstore.duckdb"))
RAW = Path(os.environ.get("VIQA_VNSTORE_RAW", ROOT.parent / "data" / "vnstore" / "raw"))


def _load_build_data():
    spec = importlib.util.spec_from_file_location("vnstore_build_data", BENCH / "build_data.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _questions(path: Path) -> list[str]:
    """Only the `question` field of a case file (the frozen sets are never read any other way)."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [str(item["question"]).strip().lower() for item in document["cases"]]


def test_cases_shape():
    raw = CASES.read_text(encoding="utf-8")
    assert "CHỈ xem số tổng" in raw.splitlines()[0]
    cases = load_cases(CASES)
    assert len(cases) == 30
    assert [case.id for case in cases] == [f"vs{n:02d}" for n in range(1, 31)]
    assert dict(Counter(case.group for case in cases)) == {
        "single_table": 7, "multi_table": 9, "time_window": 7, "aggregate_rank": 5, "out_of_scope": 2}
    assert all(case.split == "test" and case.source.startswith("vnstore-1611:") for case in cases)
    for case in cases:
        assert (case.gold_sql is None) == (case.group == "out_of_scope"), case.id
    assert len({case.question.strip().lower() for case in cases}) == 30


def test_questions_do_not_repeat_other_sets():
    own = _questions(CASES)
    others: set[str] = set()
    for path in sorted((ROOT / "bench").glob("*/cases*.yaml")):
        if path != CASES:
            others |= set(_questions(path))
    for path in sorted((ROOT / "bench" / "bird").glob("*/cases.yaml")):
        others |= set(_questions(path))
    assert not [question for question in own if question in others]


def test_manifest_is_unedited_inference():
    manifest = yaml.safe_load((BENCH / "manifest.yaml").read_text(encoding="utf-8"))
    assert manifest["conventions_vi"] == []
    assert set(manifest["tables"]) == {"chi_tiet_hoa_don", "hang_hoa", "hoa_don", "khach_hang"}
    links = {(item["table"], item["column"], item["ref_table"]) for item in manifest["foreign_keys"]}
    assert links == {("chi_tiet_hoa_don", "ma_hd", "hoa_don"), ("chi_tiet_hoa_don", "ma_hang", "hang_hoa"),
                     ("hoa_don", "ma_kh", "khach_hang")}
    assert manifest["tables"]["hoa_don"]["primary_key"] == ["ma_hd"]
    assert set(vnstore.RAW_SHA256) == {"chi_tiet_hoa_don.csv", "hang_hoa.xlsx", "hoa_don.csv", "khach_hang.csv"}


def test_build_data_is_deterministic():
    build_data = _load_build_data()
    first = build_data.build_files(invoices=300, customers=40)
    second = build_data.build_files(invoices=300, customers=40)
    assert first == second
    assert build_data.build_files(invoices=300, customers=40, seed=1) != first
    assert set(first) == set(vnstore.RAW_SHA256)
    lines = first["hoa_don.csv"].decode("utf-8").splitlines()
    assert lines[0].startswith("BÁO CÁO HÓA ĐƠN") and lines[2].strip(",") == ""
    assert lines[3].startswith("Mã HĐ,Thời gian") and lines[-1].startswith("Tổng cộng")
    assert len(lines) == 4 + 300 + 1


@pytest.mark.skipif(not RAW.is_dir() or not all((RAW / name).is_file() for name in vnstore.RAW_SHA256),
                    reason="chưa sinh tệp thô vnstore")
def test_raw_files_match_recorded_sha256():
    for name, digest in vnstore.RAW_SHA256.items():
        assert vnstore._sha256(RAW / name) == digest, name


@pytest.mark.skipif(not DB.is_file(), reason="chưa dựng vnstore.duckdb")
def test_database_and_gold_sql():
    con = duckdb.connect(str(DB), read_only=True)
    try:
        assert con.execute(
            "SELECT COUNT(*) FROM hoa_don WHERE ma_hd IS NULL OR ma_hd NOT LIKE 'HD%'").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM hoa_don").fetchone()[0] == 12000
        for table, columns in {"hoa_don": ("giam_gia", "khach_can_tra"), "chi_tiet_hoa_don": ("don_gia", "thanh_tien"),
                               "hang_hoa": ("gia_von", "gia_ban")}.items():
            types = {row[0]: row[1] for row in con.execute(f"DESCRIBE {table}").fetchall()}
            for column in columns:
                assert types[column] in {"BIGINT", "DOUBLE"}, (table, column, types[column])
        assert con.execute(
            "SELECT COUNT(*) FROM chi_tiet_hoa_don WHERE thanh_tien <> so_luong * don_gia").fetchone()[0] == 0
        assert con.execute(
            "SELECT COUNT(*) FROM hoa_don o "
            "JOIN (SELECT ma_hd, SUM(thanh_tien) s FROM chi_tiet_hoa_don GROUP BY ma_hd) d "
            "ON d.ma_hd = o.ma_hd WHERE o.khach_can_tra <> d.s - o.giam_gia").fetchone()[0] == 0
        for case in load_cases(CASES):
            if case.gold_sql is None:
                continue
            rows = con.execute(case.gold_sql).fetchall()
            assert rows, case.id
            assert all(value is not None for row in rows for value in row), case.id
    finally:
        con.close()
