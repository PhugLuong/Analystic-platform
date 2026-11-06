from __future__ import annotations

from viqa.bench.cases import BenchCase
from viqa.bench.compare import compare_results
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.executor import execute
from viqa.safety import check_read_only


def check_gold(cases: list[BenchCase], catalog: Catalog, settings: Settings) -> list[str]:
    issues: list[str] = []
    tables = catalog.schema_context().table_names()
    for case in cases:
        if not case.gold_sql:
            continue
        verdict = check_read_only(case.gold_sql, tables)
        if not verdict.ok:
            issues.append(f"{case.id}: safety từ chối: {verdict.reason}")
            continue
        first = execute(catalog, case.gold_sql, settings.row_limit, settings.query_timeout_s)
        if first.error:
            issues.append(f"{case.id}: lỗi thực thi: {first.error}")
            continue
        if first.row_count == 0:
            issues.append(f"{case.id}: kết quả rỗng")
            continue
        if first.truncated:
            issues.append(f"{case.id}: kết quả bị cắt ở {settings.row_limit} dòng")
            continue
        second = execute(catalog, case.gold_sql, settings.row_limit, settings.query_timeout_s)
        comparison = compare_results(first, second, case.ordered)
        if not comparison.strict_match:
            issues.append(f"{case.id}: kết quả không tất định: {comparison.reason}")
    return issues
