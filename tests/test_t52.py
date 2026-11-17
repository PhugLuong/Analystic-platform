"""T52: Catalog is safe under concurrent threads (one cursor per call, schema built once)."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from test_api_app import make_client

from viqa.catalog import Catalog


def test_concurrent_table_names_and_schema(catalog):
    barrier = threading.Barrier(8)

    def work(_):
        barrier.wait()
        out = []
        for _i in range(20):
            out.append((catalog.table_names(), catalog.schema_context()))
        return out

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(work, range(8)))
    first_names, first_schema = results[0][0]
    for res in results:
        for names, schema in res:
            assert names == first_names
            assert schema is first_schema


def test_schema_context_built_once(retail_db, monkeypatch):
    from conftest import MANIFEST
    cat = Catalog(retail_db, manifest=MANIFEST)
    calls = []
    real = cat._build_schema

    def slow_build():
        calls.append(1)
        threading.Event().wait(0.2)
        return real()

    monkeypatch.setattr(cat, "_build_schema", slow_build)
    barrier = threading.Barrier(8)

    def work(_):
        barrier.wait()
        return cat.schema_context()

    with ThreadPoolExecutor(max_workers=8) as pool:
        got = list(pool.map(work, range(8)))
    cat.close()
    assert len(calls) == 1
    assert all(g is got[0] for g in got)


def test_parallel_health_and_schema_requests(catalog, monkeypatch, tmp_path):
    client = make_client(catalog, monkeypatch, tmp_path)

    def hit(i):
        path = "/api/health" if i % 2 == 0 else "/api/workspaces/olist/schema"
        return client.get(path).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(hit, range(40)))
    assert codes == [200] * 40
