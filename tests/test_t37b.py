"""T37b: date/time columns show their (min, max) range in the schema instead of samples; average-per-day rule."""
from __future__ import annotations

import os
from pathlib import Path

import duckdb
import pytest

from viqa.catalog import Catalog
from viqa.knowledge import BUILTIN_DIR, KnowledgeStore


def _catalog(tmp_path: Path, statements: list[str]) -> Catalog:
    path = tmp_path / "t.duckdb"
    con = duckdb.connect(str(path))
    for statement in statements:
        con.execute(statement)
    con.close()
    return Catalog(path)


def _lines(catalog: Catalog) -> list[str]:
    return catalog.schema_context().to_prompt().splitlines()


def test_date_and_timestamp_columns_show_range_without_samples(tmp_path):
    catalog = _catalog(tmp_path, [
        "CREATE TABLE t (d DATE, ts TIMESTAMP, tz TIMESTAMP WITH TIME ZONE)",
        "INSERT INTO t VALUES ('2025-10-31', '2024-01-01 07:36:00', '2024-03-01 00:00:00+00'),"
        " ('2024-01-01', '2025-10-31 20:23:00', '2025-05-05 10:00:00+00'),"
        " (NULL, NULL, NULL)",
    ])
    columns = {c.name: c for c in catalog.schema_context().tables[0].columns}
    assert columns["d"].value_range == ("2024-01-01", "2025-10-31")
    assert columns["ts"].value_range == ("2024-01-01 07:36:00", "2025-10-31 20:23:00")
    assert columns["tz"].value_range is not None and len(columns["tz"].value_range) == 2
    assert all(c.samples == [] for c in columns.values())
    text = "\n".join(_lines(catalog))
    assert "  - d DATE | từ 2024-01-01 đến 2025-10-31" in text
    assert "  - ts TIMESTAMP | từ 2024-01-01 07:36:00 đến 2025-10-31 20:23:00" in text
    assert "datetime." not in text and "ví dụ" not in text


def test_other_columns_keep_old_format(tmp_path):
    catalog = _catalog(tmp_path, [
        "CREATE TABLE t (name VARCHAR, qty BIGINT)",
        "INSERT INTO t VALUES ('b', 5), ('a', 7), ('c', 1), ('d', 9)",
    ])
    columns = {c.name: c for c in catalog.schema_context().tables[0].columns}
    assert all(c.value_range is None for c in columns.values())
    assert columns["name"].samples == ["a", "b", "c"]
    assert _lines(catalog) == [
        "Bảng t (4 dòng)",
        "  - name VARCHAR | ví dụ: 'a', 'b', 'c'",
        "  - qty BIGINT | ví dụ: 1, 5, 7",
    ]


def test_all_null_date_column(tmp_path):
    catalog = _catalog(tmp_path, [
        "CREATE TABLE t (d DATE)",
        "INSERT INTO t VALUES (NULL), (NULL)",
    ])
    column = catalog.schema_context().tables[0].columns[0]
    assert column.value_range is None and column.samples == []
    assert _lines(catalog)[1] == "  - d DATE"


@pytest.mark.skipif(not os.environ.get("VIQA_OLIST_DB"), reason="VIQA_OLIST_DB not set")
def test_olist_purchase_timestamp_shows_years():
    catalog = Catalog(os.environ["VIQA_OLIST_DB"])
    orders = [line for line in _lines(catalog) if "order_purchase_timestamp" in line]
    assert orders, "no purchase timestamp column"
    assert "2016" in orders[0] and "2018" in orders[0] and "từ " in orders[0]


def test_average_per_day_rule_loads():
    store = KnowledgeStore(BUILTIN_DIR)
    items = [i for i in store.items() if i.title.startswith("Trung bình")]
    assert items
    item = items[0]
    assert "không chia cho số đơn" in item.body
    assert {"mỗi ngày", "mỗi tháng", "bình quân ngày"} <= set(item.tags)
