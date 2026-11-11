"""T03b: BIRD databases are rebuilt through the upload path; committed BIRD cases are well formed."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import yaml

from viqa.datasets import bird

BENCH = Path(__file__).resolve().parents[1] / "bench" / "bird"


def test_build_exports_sqlite_and_imports_with_inferred_keys(tmp_path):
    source = tmp_path / "shop.sqlite"
    con = sqlite3.connect(source)
    con.executescript("""
        CREATE TABLE Customers (CustomerNumber INTEGER, CustomerName TEXT);
        CREATE TABLE Orders (OrderNumber INTEGER, CustomerNumber INTEGER, Amount REAL);
        INSERT INTO Customers VALUES (1, 'A'), (2, 'B');
        INSERT INTO Orders VALUES (10, 1, 5.5), (11, 2, 7.0), (12, 2, 1.0);
    """)
    con.close()
    target, manifest = bird.build("shop", source, tmp_path / "out", check_hash=False)
    assert target == tmp_path / "out" / "shop.duckdb" and target.is_file()
    assert manifest["tables"]["customers"]["primary_key"] == ["customer_number"]
    assert manifest["foreign_keys"] == [{"table": "orders", "column": "customer_number",
                                         "ref_table": "customers", "ref_column": "customer_number"}]
    assert manifest["conventions_vi"] == []


def test_build_rejects_unexpected_source(tmp_path):
    source = tmp_path / "superstore.sqlite"
    sqlite3.connect(source).close()
    with pytest.raises(ValueError, match="SHA-256"):
        bird.build("superstore", source, tmp_path / "out")


@pytest.mark.parametrize(("db", "prefix", "count"), [("superstore", "ss", 30), ("car_retails", "cr", 31)])
def test_committed_bird_cases_are_test_only_and_sourced(db, prefix, count):
    cases = yaml.safe_load((BENCH / db / "cases.yaml").read_text(encoding="utf-8"))["cases"]
    manifest = yaml.safe_load((BENCH / db / "manifest.yaml").read_text(encoding="utf-8"))
    assert len(cases) == count and len({case["id"] for case in cases}) == count
    assert all(case["id"].startswith(prefix) and case["split"] == "test" for case in cases)
    assert all(case["source"] == "bird-pattern" or case["source"].startswith(f"bird-train/{db}/") for case in cases)
    assert manifest["conventions_vi"] == []  # measured without hand-written conventions
