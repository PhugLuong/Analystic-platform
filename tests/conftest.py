"""Tiny hand-written retail database for unit tests only (never for accuracy claims).
Not tied to the thesis dataset; replace or extend once the real dataset is chosen."""
from __future__ import annotations

import os

import duckdb
import pytest

from viqa.catalog import Catalog

# T17b: the insight adds an LLM call per answer. Set before any test module builds a module-level Settings();
# tests that need the insight pass insight=True.
os.environ["VIQA_INSIGHT"] = "0"
os.environ["VIQA_INSIGHT_STYLE"] = "0"  # T53b: old insight tests keep the old prompt
os.environ["VIQA_RETRIEVAL"] = "bm25"  # T26d: tests never load a local embedding model
os.environ["VIQA_AUTH"] = "0"  # T14b: login is on by default; tests that need it pass auth=True

_DDL = """
CREATE TABLE departments (department_id INTEGER PRIMARY KEY, department VARCHAR);
CREATE TABLE aisles (aisle_id INTEGER PRIMARY KEY, aisle VARCHAR);
CREATE TABLE products (product_id INTEGER PRIMARY KEY, product_name VARCHAR, aisle_id INTEGER, department_id INTEGER);
CREATE TABLE orders (order_id INTEGER PRIMARY KEY, user_id INTEGER, order_number INTEGER,
                     order_dow INTEGER, order_hour_of_day INTEGER, days_since_prior_order DOUBLE);
CREATE TABLE order_products (order_id INTEGER, product_id INTEGER, add_to_cart_order INTEGER, reordered INTEGER);
INSERT INTO departments VALUES (1, 'produce'), (2, 'dairy eggs');
INSERT INTO aisles VALUES (10, 'fresh fruits'), (20, 'milk');
INSERT INTO products VALUES (100, 'Banana', 10, 1), (101, 'Organic Strawberries', 10, 1), (200, 'Whole Milk', 20, 2);
INSERT INTO orders VALUES (1, 7, 1, 0, 9, NULL), (2, 7, 2, 3, 14, 8.0), (3, 8, 1, 6, 20, NULL);
INSERT INTO order_products VALUES (1, 100, 1, 0), (1, 200, 2, 0), (2, 100, 1, 1), (2, 101, 2, 0), (3, 100, 1, 0);
"""

MANIFEST = {
    "tables": {
        "products": {"primary_key": ["product_id"], "description_vi": "Sản phẩm",
                     "columns": {"product_name": "Tên sản phẩm"}},
        "order_products": {"description_vi": "Chi tiết đơn hàng", "columns": {"reordered": "1 nếu là lần mua lại"}},
    },
    "foreign_keys": [
        {"table": "products", "column": "aisle_id", "ref_table": "aisles", "ref_column": "aisle_id"},
        {"table": "products", "column": "department_id", "ref_table": "departments", "ref_column": "department_id"},
        {"table": "order_products", "column": "order_id", "ref_table": "orders", "ref_column": "order_id"},
        {"table": "order_products", "column": "product_id", "ref_table": "products", "ref_column": "product_id"},
    ],
}


@pytest.fixture(scope="session")
def retail_db(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("viqa") / "retail.duckdb"
    con = duckdb.connect(str(path))
    con.execute(_DDL)
    con.close()
    return str(path)


@pytest.fixture()
def catalog(retail_db):
    cat = Catalog(retail_db, manifest=MANIFEST)
    yield cat
    cat.close()


@pytest.fixture(autouse=True)
def _isolated_sessions_db(tmp_path, monkeypatch):
    """Review T16: apps built without `sessions_db` must not write ./workspaces/sessions.sqlite in the repo."""
    monkeypatch.setenv("VIQA_SESSIONS_DB", str(tmp_path / "sessions.sqlite"))
