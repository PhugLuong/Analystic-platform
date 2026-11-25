from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from tests.test_t05b import planner_output
from viqa.config import Settings
from viqa.contracts import SQLCandidate
from viqa.llm import FakeLLM
from viqa.pipeline import Pipeline
from viqa.resultshape import limit_value, missing_label_column, requested_count
from viqa.workspaces import ImportLimits, SourceFile, import_workspace


def test_missing_label_column_rules():
    dims = ["is_referral", "năm"]
    assert missing_label_column(["avg_value"], ["DOUBLE"], dims) is True
    assert missing_label_column(["n", "total"], ["BIGINT", "DECIMAL(18,2)"], dims) is True
    assert missing_label_column(["segment", "avg_value"], ["VARCHAR", "DOUBLE"], dims) is False
    assert missing_label_column(["day", "avg_value"], ["DATE", "DOUBLE"], dims) is False
    assert missing_label_column(["is_referral", "n"], ["INTEGER", "BIGINT"], dims) is False
    assert missing_label_column(["year", "n"], ["BIGINT", "BIGINT"], ["year"]) is False
    assert missing_label_column(["order_count", "n"], ["BIGINT", "BIGINT"], ["year"]) is True


@pytest.mark.parametrize(("question", "expected"), [
    ("Top 5 sản phẩm bán chạy", 5),
    ("Năm nhà hàng nào có doanh thu cao nhất?", 5),
    ("Liệt kê mười hãng nào có nhiều đơn nhất", 10),
    ("Cho biết mười lăm khách hàng nào chi nhiều nhất", 15),
    ("Hai mươi sản phẩm nào đắt nhất", 20),
    ("10 sản phẩm bán chạy nhất", 10),
    ("Khách hàng có giá trị trên 400 đô la cao nhất", None),
    ("Những khách hàng mua hơn 5 sản phẩm nào", None),
    ("Doanh thu năm 2020", None),
    ("Năm 2020 nào bán tốt", None),
    ("Doanh thu theo năm", None),
    ("Năm nào có doanh thu cao nhất?", None),
    ("Doanh thu 3 tháng gần nhất", None),
])
def test_requested_count(question, expected):
    assert requested_count(question) == expected


def test_limit_value():
    assert limit_value("SELECT a FROM t ORDER BY a LIMIT 7") == 7
    assert limit_value("SELECT a FROM t") is None
    assert limit_value("SELECT * FROM (SELECT a FROM t LIMIT 3)") is None


def _run(catalog, question, sql, plan_updates, *candidates, repairs=1):
    llm = FakeLLM([planner_output(**plan_updates), SQLCandidate(sql=sql), *candidates])
    settings = Settings(planner=True, shape_check=True, max_repairs=repairs)
    return Pipeline(catalog, llm, settings).run(question), llm


def test_limit_mismatch_is_rejected_and_matching_limit_is_not(catalog):
    plan = {"answer_shape": "ranking", "dimensions": []}
    q = "Top 2 sản phẩm theo mã"
    bad = "SELECT product_name FROM products ORDER BY product_id LIMIT 3"
    good = "SELECT product_name FROM products ORDER BY product_id LIMIT 2"
    answer, _ = _run(catalog, q, bad, plan, SQLCandidate(sql=good))
    assert answer.attempts[0].shape_rejected and "đúng 2 mục" in answer.attempts[0].error
    assert answer.result.row_count == 2
    answer, llm = _run(catalog, q, good, plan)
    assert not answer.attempts[0].shape_rejected and len(llm.calls) == 2
    two_rows = "SELECT product_name FROM products WHERE product_id < 200"  # T57b: as many rows as asked, no LIMIT: fine
    answer, _ = _run(catalog, q, two_rows, plan)
    assert not answer.attempts[0].shape_rejected


def test_label_column_repair_loop_records_reason(catalog):
    plan = {"answer_shape": "ranking", "dimensions": ["phòng ban"]}
    first = "SELECT COUNT(*) AS n FROM products"
    second = SQLCandidate(sql="SELECT product_name, COUNT(*) AS n FROM products GROUP BY 1 ORDER BY n DESC")
    answer, llm = _run(catalog, "Phòng ban nào có nhiều sản phẩm nhất", first, plan, second)
    assert answer.attempts[0].shape_rejected
    assert "không có cột tên mục" in answer.attempts[0].error and "phòng ban" in answer.attempts[0].error
    assert answer.attempts[1].stage == "repair" and not answer.attempts[1].shape_rejected
    assert answer.result.columns == ["product_name", "n"] and len(llm.calls) == 3


# --- C. numeric text columns on import ---------------------------------------------------------------------------

def _import(tmp_path: Path, csv_text: str):
    path = tmp_path / "in.csv"
    path.write_text(csv_text, encoding="utf-8")
    created = import_workspace([SourceFile(path, "data.csv")], tmp_path / "ws", "ws", ImportLimits())
    directory = tmp_path / "ws" / created["id"]
    con = duckdb.connect(str(directory / "data.duckdb"), read_only=True)
    table = created["tables"][0]
    types = {r[0]: r[1] for r in con.execute(f"DESCRIBE {table['name']}").fetchall()}
    rows = con.execute(f"SELECT * FROM {table['name']}").fetchall()
    con.close()
    manifest = (directory / "manifest.yaml").read_text(encoding="utf-8")
    return created, types, rows, manifest


def test_numeric_text_columns_are_converted_but_codes_and_words_are_not(tmp_path):
    lines = ["item,growth,price,zip,note"]
    for i in range(1, 51):
        lines.append(f"x{i},{100 + i}.5%,\"${i},234\",0{i:04d},word{i}")
    created, types, rows, manifest = _import(tmp_path, "\n".join(lines) + "\n")
    assert types["growth"] == "DOUBLE" and types["price"] == "DOUBLE"
    assert types["zip"] == "VARCHAR" and types["note"] == "VARCHAR" and types["item"] == "VARCHAR"
    assert rows[0][1] == 101.5 and rows[0][2] == 1234.0
    assert "(đơn vị %)" in manifest
    converted = {c["column"]: c["unit"] for c in created["tables"][0]["converted_columns"]}
    assert converted == {"growth": "%", "price": None}


def test_numeric_text_tolerates_two_percent_junk_and_nulls_it(tmp_path):
    lines = ["item,score"] + [f"a{i},{i}" for i in range(1, 100)] + ["a100,n/a"]
    lines[1] = "a1,\"1,000\""  # forces the column to text so the converter, not the CSV sniffer, handles it
    _, types, rows, _ = _import(tmp_path, "\n".join(lines) + "\n")
    assert types["score"] == "DOUBLE" and rows[-1][1] is None and rows[0][1] == 1000.0


def test_label_check_skips_one_row_comparison_and_empty_result(catalog):
    plan = {"answer_shape": "comparison", "dimensions": ["năm"]}
    one = "SELECT COUNT(*) AS doanh_thu_2017, COUNT(*) + 1 AS doanh_thu_2018 FROM products"
    answer, llm = _run(catalog, "So sánh doanh thu 2017 và 2018", one, plan)
    assert not answer.attempts[0].shape_rejected and len(llm.calls) == 2
    empty = "SELECT COUNT(*) AS n FROM products WHERE FALSE GROUP BY product_id"
    # T59a: an empty result now gets one repair of its own (no label message); the same SQL again is kept
    answer, llm = _run(catalog, "So sánh theo năm", empty, plan, SQLCandidate(sql=empty))
    assert answer.attempts[0].shape_rejected and "0 dòng" in answer.attempts[0].error
    assert "không có cột tên mục" not in answer.attempts[0].error
    assert not answer.attempts[1].shape_rejected and answer.result.row_count == 0 and len(llm.calls) == 3


def test_label_check_still_fires_for_three_row_numeric_ranking(catalog):
    plan = {"answer_shape": "ranking", "dimensions": ["sản phẩm"]}
    bad = "SELECT COUNT(*) AS n FROM products GROUP BY product_id"
    good = SQLCandidate(sql="SELECT product_name, COUNT(*) AS n FROM products GROUP BY 1")
    answer, _ = _run(catalog, "Sản phẩm nào nhiều nhất", bad, plan, good)
    assert answer.attempts[0].shape_rejected and "không có cột tên mục" in answer.attempts[0].error
