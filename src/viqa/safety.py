"""Read-only SQL guard (first safety layer; the executor's read-only DuckDB is the second)."""
from __future__ import annotations

import re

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

# Words that cannot be a bare table alias; sqlglot fails to parse `JOIN orders or ON ...` (T32).
RESERVED_ALIASES = frozenset(
    "or and not on in is as by to do if end all any asc desc set top use case when then else null "
    "true false between like having with distinct union order group limit offset select from where "
    "join left right inner outer full cross natural using".split()
)
# Words that legitimately start the next clause right after a table name (no alias there).
_CLAUSE_STARTERS = frozenset(
    "on using where group order limit offset having union join left right inner outer full cross "
    "natural with".split()
)
_NAME = r'(?:"[^"]+"|\w+)'
_ALIAS_RE = re.compile(
    rf"\b(?:from|join)\s+{_NAME}(?:\.{_NAME})*\s+(?P<as>as\s+)?(?P<word>\w+)"
    r"(?=\s+(?:on|join|where|group|order|limit)\b|\s*,|\s*\)|\s*$)",
    re.IGNORECASE,
)


def parse_hint(sql: str) -> str | None:
    """Vietnamese repair hint for the two parse failures seen in the old runs, else None."""
    if not sql:
        return None
    text = sql.replace("''", "")  # drop escaped quote pairs inside strings
    # Alias check on text with complete '...' strings blanked out.
    blanked = re.sub(r"'[^']*'", " ", text)
    for m in _ALIAS_RE.finditer(blanked):
        word = m.group("word").lower()
        if word not in RESERVED_ALIASES:
            continue
        if not m.group("as") and word in _CLAUSE_STARTERS and word != "on":
            continue  # `... orders WHERE x`, `... a LEFT JOIN b`: a clause, not an alias
        if not m.group("as") and word == "on":
            continue  # `FROM orders ON` has no valid meaning
        return f'Bí danh "{word}" trùng từ khóa SQL; đặt bí danh khác (ví dụ "{word}_1") rồi viết lại câu lệnh.'
    if text.count("'") % 2 == 1 or blanked.count("(") > blanked.count(")"):
        return "Câu lệnh SQL bị cắt ngang (thiếu dấu nháy hoặc ngoặc đóng ở cuối); viết lại đầy đủ và ngắn gọn hơn."
    return None


def check_read_only(sql: str, allowed_tables: set[str], dialect: str = "duckdb") -> SafetyVerdict:
    """Accept exactly one read-only query that only touches `allowed_tables` (case-insensitive)."""
    if not sql or not sql.strip():
        return SafetyVerdict(ok=False, reason="SQL rỗng", repairable=True)
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except sqlglot.errors.SqlglotError as err:  # ParseError and TokenError (unterminated string), T27
        reason = f"Không phân tích được SQL: {str(err).splitlines()[0]}"
        hint = parse_hint(sql)
        if hint:
            reason = f"{reason.rstrip('.')}. {hint}"
        return SafetyVerdict(ok=False, reason=reason, repairable=True)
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
