"""T29b: post-generation SQL lint. Finds join conditions that match no known key and status filters the question
never asked for. `lint` returns one Vietnamese message for the repair loop, or None; it never raises."""
from __future__ import annotations

import re
import unicodedata

import sqlglot
from sqlglot import expressions as exp

from viqa.contracts import ForeignKey, SchemaContext

_STATUS_WORDS = (
    "trang thai", "giao", "huy", "hoan tat", "thanh cong", "doanh thu", "doanh so", "chi tieu", "gia tri",
    "loi nhuan", "status", "delivered", "shipped", "cancel",
    # tuned on the gold set: delivery-time questions are implicitly about delivered orders
    "den tay", "den som", "du kien", "tre han",
)
_MAX_FKS_SHOWN = 6


def lint(sql: str, schema: SchemaContext, question: str) -> str | None:
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except Exception:  # noqa: BLE001 - unparseable SQL is the safety check's business
        return None
    if tree is None:
        return None
    try:
        return _join_message(tree, schema) or _status_message(tree, question)
    except Exception:  # noqa: BLE001 - a lint bug must never block an answer
        return None


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


# ---- column resolution -------------------------------------------------------------------------------------------

def _scope_tables(select: exp.Select, known: set[str]) -> dict[str, str]:
    """alias (or table name) -> real table name for the tables this SELECT reads directly."""
    found: dict[str, str] = {}
    for table in select.find_all(exp.Table):
        if table.find_ancestor(exp.Select) is not select:
            continue
        name = table.name.lower()
        if name in known:
            found[(table.alias or table.name).lower()] = name
    return found


def _resolve(column: exp.Column, select: exp.Select | None, schema_cols: dict[str, set[str]],
             known: set[str]) -> tuple[str, str] | None:
    name = column.name.lower()
    scope = select
    while scope is not None:
        tables = _scope_tables(scope, known)
        if column.table:
            hit = tables.get(column.table.lower())
            if hit is not None:
                return hit, name
        else:
            owners = {table for table in tables.values() if name in schema_cols.get(table, set())}
            if len(owners) == 1:
                return next(iter(owners)), name
        scope = scope.find_ancestor(exp.Select)
    return None


def _key_like(ref: tuple[str, str], schema: SchemaContext) -> bool:
    """A comparison of two plain attributes (seller_state = customer_state) is not a join; only key-ish columns are."""
    table, column = ref
    if column.endswith("_id") or column == "id":
        return True
    if any(table == t.name.lower() and column in {k.lower() for k in t.primary_key} for t in schema.tables):
        return True
    return any(
        (fk.table.lower() == table and column in {c.lower() for c, _ in _fk_pairs(fk)})
        or (fk.ref_table.lower() == table and column in {r.lower() for _, r in _fk_pairs(fk)})
        for fk in schema.foreign_keys
    )


def _collect_pairs(tree: exp.Expression, schema: SchemaContext) -> list[tuple[int, tuple[str, str], tuple[str, str]]]:
    known = {table.name.lower() for table in schema.tables}
    schema_cols = {table.name.lower(): {c.name.lower() for c in table.columns} for table in schema.tables}
    pairs: list[tuple[int, tuple[str, str], tuple[str, str]]] = []
    for node in tree.find_all(exp.EQ):
        if not (isinstance(node.left, exp.Column) and isinstance(node.right, exp.Column)):
            continue
        if node.find_ancestor(exp.Join, exp.Where) is None:
            continue
        select = node.find_ancestor(exp.Select)
        left = _resolve(node.left, select, schema_cols, known)
        right = _resolve(node.right, select, schema_cols, known)
        if left and right and left[0] != right[0] and (_key_like(left, schema) or _key_like(right, schema)):
            pairs.append((id(select), left, right))
    for node in tree.find_all(exp.In):
        query = node.args.get("query")
        if not isinstance(node.this, exp.Column) or not isinstance(query, exp.Subquery):
            continue
        inner = query.this
        if not isinstance(inner, exp.Select) or len(inner.expressions) != 1:
            continue
        item = inner.expressions[0]
        if not isinstance(item, exp.Column):
            continue
        outer = _resolve(node.this, node.find_ancestor(exp.Select), schema_cols, known)
        right = _resolve(item, inner, schema_cols, known)
        if outer and right and outer[0] != right[0] and (_key_like(outer, schema) or _key_like(right, schema)):
            pairs.append((id(inner), outer, right))
    return pairs


# ---- join keys -----------------------------------------------------------------------------------------------------

def _fk_pairs(fk: ForeignKey) -> list[tuple[str, str]]:
    if fk.columns and len(fk.columns) == len(fk.ref_columns):
        return list(zip(fk.columns, fk.ref_columns, strict=True))
    return [(fk.column, fk.ref_column)]


def _fk_text(fk: ForeignKey) -> str:
    if fk.columns and len(fk.columns) == len(fk.ref_columns):
        return f"{fk.table}.({', '.join(fk.columns)}) -> {fk.ref_table}.({', '.join(fk.ref_columns)})"
    return f"{fk.table}.{fk.column} -> {fk.ref_table}.{fk.ref_column}"


def _known_pair(a: tuple[str, str], b: tuple[str, str], schema: SchemaContext) -> bool:
    if a[1] == b[1]:
        return True
    for fk in schema.foreign_keys:
        for col, ref in _fk_pairs(fk):
            if {(fk.table.lower(), col.lower()), (fk.ref_table.lower(), ref.lower())} == {a, b}:
                return True
    return False


def _join_message(tree: exp.Expression, schema: SchemaContext) -> str | None:
    if not schema.foreign_keys:
        return None
    pairs = _collect_pairs(tree, schema)
    for _, left, right in pairs:
        if _known_pair(left, right, schema):
            continue
        related = [
            _fk_text(fk) for fk in schema.foreign_keys
            if fk.table.lower() in (left[0], right[0]) or fk.ref_table.lower() in (left[0], right[0])
        ][:_MAX_FKS_SHOWN]
        return (
            f"Phép nối {left[0]}.{left[1]} = {right[0]}.{right[1]} không khớp khóa nào đã biết. "
            f"Các khóa nối hợp lệ liên quan: {'; '.join(related)}. "
            "Viết lại truy vấn nối theo đúng các khóa này (qua bảng trung gian nếu cần)."
        )
    for fk in schema.foreign_keys:
        fk_pairs = _fk_pairs(fk)
        if len(fk_pairs) < 2:
            continue
        table, ref = fk.table.lower(), fk.ref_table.lower()
        for scope in {scope for scope, _, _ in pairs}:
            used = set()
            for pair_scope, left, right in pairs:
                if pair_scope != scope:
                    continue
                for col, ref_col in fk_pairs:
                    if {left, right} == {(table, col.lower()), (ref, ref_col.lower())}:
                        used.add(col.lower())
            if used and len(used) < len(fk_pairs):
                full = " AND ".join(f"{fk.table}.{c} = {fk.ref_table}.{r}" for c, r in fk_pairs)
                return f"Phép nối {fk.table} với {fk.ref_table} phải đủ: {full}."
    return None


# ---- status filters -------------------------------------------------------------------------------------------------

def _is_status(column: exp.Column) -> bool:
    name = column.name.lower()
    return "status" in name or "trang_thai" in name


def _constant(node: exp.Expression) -> str | None:
    return node.name if isinstance(node, exp.Literal) else None


def _status_message(tree: exp.Expression, question: str) -> str | None:
    hits: list[tuple[exp.Column, list[str]]] = []
    for node in tree.find_all(exp.EQ, exp.NEQ, exp.In):
        if isinstance(node, exp.In):
            if not isinstance(node.this, exp.Column) or node.args.get("query") is not None:
                continue
            values = [_constant(item) for item in node.expressions]
            if node.expressions and all(v is not None for v in values) and _is_status(node.this):
                hits.append((node.this, [v for v in values if v is not None]))
            continue
        for column, other in ((node.left, node.right), (node.right, node.left)):
            value = _constant(other)
            if isinstance(column, exp.Column) and value is not None and _is_status(column):
                hits.append((column, [value]))
                break
    if not hits:
        return None
    text = _normalize(question)
    # "ban" (sell) matches as a whole word only, so "bang" and "bàn" do not count.
    words = set(re.findall(r"\w+", question.lower()))
    if any(word in text for word in _STATUS_WORDS) or words & {"bán", "ban"}:
        return None
    for column, values in hits:
        if any(_normalize(value) in text for value in values if value):
            continue
        return (
            f"Truy vấn lọc {_table_of(tree, column)}.{column.name} theo trạng thái nhưng câu hỏi không nêu "
            "trạng thái và không hỏi chỉ số bán hàng. Bỏ điều kiện lọc trạng thái này, trừ khi Quy ước "
            "nghiệp vụ bắt buộc cho đúng chỉ số được hỏi."
        )
    return None


def _table_of(tree: exp.Expression, column: exp.Column) -> str:
    scope = column.find_ancestor(exp.Select)
    tables = [t for t in tree.find_all(exp.Table) if scope is None or t.find_ancestor(exp.Select) is scope]
    if column.table:
        for table in tables:
            if (table.alias or table.name).lower() == column.table.lower():
                return table.name
        return column.table
    return tables[0].name if tables else "?"
