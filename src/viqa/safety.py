"""Read-only SQL guard (first safety layer; the executor's read-only DuckDB is the second)."""
from __future__ import annotations

import sqlglot
from sqlglot import exp

from viqa.contracts import SafetyVerdict

# Node classes that write, change state or run commands. Looked up by name so the list
# survives sqlglot renames; names missing in the installed version are skipped.
_FORBIDDEN_NODE_NAMES = (
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "TruncateTable",
    "Command", "Pragma", "Copy", "Attach", "Detach", "Set", "Use", "Transaction",
    "Commit", "Rollback", "Grant", "Revoke", "Into", "LoadData", "Install", "Export",
)
_FORBIDDEN_NODES = tuple(getattr(exp, n) for n in _FORBIDDEN_NODE_NAMES if hasattr(exp, n))

# Functions that read files, the network, the environment or run nested SQL.
_FORBIDDEN_FUNCS = {
    "read_csv", "read_csv_auto", "read_parquet", "parquet_scan", "read_json", "read_json_auto",
    "read_json_objects", "read_ndjson", "read_ndjson_auto", "read_text", "read_blob", "glob",
    "sniff_csv", "query", "query_table", "getenv", "iceberg_scan", "delta_scan", "sqlite_scan",
    "postgres_scan", "mysql_scan", "read_xlsx", "st_read", "parquet_metadata", "parquet_schema",
}
_FORBIDDEN_FUNC_PREFIXES = ("duckdb_", "pragma_")

_QUERY_ROOTS = tuple(getattr(exp, n) for n in ("Select", "Union", "Except", "Intersect", "Subquery")
                     if hasattr(exp, n))


def _func_name(node: exp.Expression) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name).lower()
    return (node.sql_name() if hasattr(node, "sql_name") else type(node).__name__).lower()


def check_read_only(sql: str, allowed_tables: set[str], dialect: str = "duckdb") -> SafetyVerdict:
    """Accept exactly one read-only query that only touches `allowed_tables` (case-insensitive)."""
    if not sql or not sql.strip():
        return SafetyVerdict(ok=False, reason="SQL rỗng", repairable=True)
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except sqlglot.errors.SqlglotError as err:  # ParseError and TokenError (unterminated string), T27
        return SafetyVerdict(ok=False, reason=f"Không phân tích được SQL: {str(err).splitlines()[0]}", repairable=True)
    if len(statements) != 1:
        return SafetyVerdict(ok=False, reason="Chỉ cho phép đúng một câu lệnh", repairable=True)
    tree = statements[0]
    if not isinstance(tree, _QUERY_ROOTS):
        return SafetyVerdict(ok=False, reason=f"Chỉ cho phép truy vấn đọc, nhận được {type(tree).__name__}")
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            return SafetyVerdict(ok=False, reason=f"Câu lệnh bị cấm: {type(node).__name__}")
        if isinstance(node, exp.Func):
            name = _func_name(node)
            if name in _FORBIDDEN_FUNCS or name.startswith(_FORBIDDEN_FUNC_PREFIXES):
                return SafetyVerdict(ok=False, reason=f"Hàm bị cấm: {name}")
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    allowed = {t.lower() for t in allowed_tables}
    for table in tree.find_all(exp.Table):
        name = (table.name or "").lower()
        if not name:
            return SafetyVerdict(ok=False, reason="Nguồn dữ liệu không phải bảng")
        if table.args.get("catalog") or (table.db and table.db.lower() != "main"):
            return SafetyVerdict(ok=False, reason=f"Không được truy cập schema khác: {table.sql()}")
        if name not in allowed and name not in cte_names:
            return SafetyVerdict(ok=False, reason=f"Bảng không có trong dữ liệu: {table.name}", repairable=True)
    return SafetyVerdict(ok=True)
