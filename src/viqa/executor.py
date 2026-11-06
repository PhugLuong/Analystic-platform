"""Execute an already-checked SELECT with a time limit and a row cap."""
from __future__ import annotations

import threading
import time

from viqa.catalog import Catalog
from viqa.contracts import ExecutionResult


def execute(catalog: Catalog, sql: str, row_limit: int, timeout_s: float) -> ExecutionResult:
    """Run `sql`; fetch at most `row_limit` rows. Errors are returned, never raised."""
    cur = catalog.cursor()
    timer = threading.Timer(timeout_s, cur.interrupt)
    started = time.perf_counter()
    timer.start()
    try:
        cur.execute(sql)
        description = cur.description or []
        columns = [d[0] for d in description]
        column_types = [str(d[1]) for d in description]
        rows = cur.fetchmany(row_limit + 1)
    except Exception as err:  # noqa: BLE001 - every DuckDB error becomes feedback for repair
        elapsed = (time.perf_counter() - started) * 1000
        message = str(err)
        if elapsed >= timeout_s * 1000 * 0.95 and "interrupt" in message.lower():
            message = f"Truy vấn vượt quá {timeout_s:g} giây"
        return ExecutionResult(error=message, elapsed_ms=elapsed)
    finally:
        timer.cancel()
        cur.close()
    truncated = len(rows) > row_limit
    rows = [list(r) for r in rows[:row_limit]]
    return ExecutionResult(
        columns=columns,
        column_types=column_types,
        rows=rows,
        row_count=len(rows),
        truncated=truncated,
        elapsed_ms=(time.perf_counter() - started) * 1000,
    )
