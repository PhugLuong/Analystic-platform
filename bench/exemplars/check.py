"""Check the exemplar bank against the exemplar database (T23b).

For every exemplar: the SQL passes the read-only safety check on the three tables, runs, returns rows, and every
number in the insight appears in the result table or the question (the app's insight rule, D12).

    python bench/exemplars/check.py D:/DoAnTotNghiep/data/online_retail_ii/online_retail.duckdb
"""
from __future__ import annotations

import sys
from datetime import date, datetime
from decimal import Decimal

import duckdb

from viqa.insight import _close, parse_numbers
from viqa.knowledge.exemplars import ExemplarBank
from viqa.safety import check_read_only

TABLES = {"invoices", "invoice_lines", "products"}


def _cell_numbers(value: object) -> list[float]:
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, (int, float, Decimal)):
        return [float(value)]
    if isinstance(value, (datetime, date)):
        return [float(value.year), float(value.month), float(value.day)]
    return parse_numbers(str(value))


def main(db_path: str) -> int:
    con = duckdb.connect(db_path, read_only=True)
    problems = 0
    for ex in ExemplarBank().items:
        verdict = check_read_only(ex.sql, TABLES)
        if not verdict.ok:
            print(f"{ex.id}: SQL không an toàn: {verdict.reason}")
            problems += 1
            continue
        rows = con.execute(ex.sql).fetchall()
        if not rows:
            print(f"{ex.id}: SQL không trả dòng nào")
            problems += 1
            continue
        # A change is written as "giảm 25,32%" for -25.32, as the app's facts do, so signs are ignored.
        allowed = [abs(number) for row in rows for cell in row for number in _cell_numbers(cell)]
        allowed += parse_numbers(ex.question)
        unsupported = [n for n in parse_numbers(ex.insight) if not any(_close(n, other) for other in allowed)]
        if unsupported:
            print(f"{ex.id}: số không có trong kết quả hay câu hỏi: {unsupported}")
            problems += 1
    print(f"{len(ExemplarBank().items)} ví dụ, {problems} lỗi")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
