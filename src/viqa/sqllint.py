"""T29b/T29c: post-generation SQL lint. Finds join conditions that match no known key, joins of same-structure
(partitioned) tables, and status filters the question never asked for. Every SELECT scope (CTE, derived table,
IN subquery, UNION branch) is checked with its own aliases. `lint` returns a `LintFinding` (a message for the repair
loop and one for the user), or None; it never raises."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import sqlglot
from sqlglot import expressions as exp

from viqa.contracts import ForeignKey, SchemaContext, partition_groups

_STATUS_WORDS = (
    "trang thai", "giao", "huy", "hoan tat", "thanh cong", "doanh thu", "doanh so", "chi tieu", "gia tri",
    "loi nhuan", "status", "delivered", "shipped", "cancel",
    # tuned on the gold set: delivery-time questions are implicitly about delivered orders
    "den tay", "den som", "du kien", "tre han",
)
_MAX_FKS_SHOWN = 6

_USER_JOIN = "Truy vấn nối hai bảng bằng cột không phải khóa nối đã biết; hãy kiểm lại kết quả."
_USER_COMPOSITE = "Truy vấn nối hai bảng chưa đủ các cột khóa; số liệu có thể bị nhân đôi."
_USER_STATUS = "Truy vấn có lọc theo trạng thái mà câu hỏi không nêu; hãy kiểm lại phạm vi số liệu."
_USER_PARTITION = "Truy vấn nối các bảng cùng cấu trúc với nhau thay vì gộp; kết quả có thể sai."
_USER_DATE_FORMAT = "Truy vấn dùng định dạng ngày không có mã %, nên phép lọc hay nhóm theo ngày có thể sai."
_USER_SEQUENCE = "Truy vấn nhân hoặc cộng một cột số thứ tự như số lượng; chỉ số có thể sai."


@dataclass(frozen=True)
class LintFinding:
    message: str  # for the repair prompt
    user_message: str  # for answer.warnings


def lint(sql: str, schema: SchemaContext, question: str) -> LintFinding | None:
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except Exception:  # noqa: BLE001 - unparseable SQL is the safety check's business
        return None
    if tree is None:
        return None
    try:
        bad_format = _bare_date_format(tree)  # T59a: first, before every other rule
        if bad_format:
            return LintFinding(
                f"Định dạng ngày '{bad_format}' không có mã %, nên strftime trả nguyên chuỗi đó và mọi phép so sánh "
                "hay nhóm theo nó đều sai. DuckDB viết `strftime(cột_ngày, '%Y-%m')`; "
                "lọc theo năm dùng `year(cột_ngày) = 2018`.",
                _USER_DATE_FORMAT,
            )
        message = _partition_message(tree, schema)
        if message:
            return LintFinding(message, _USER_PARTITION)
        message, user_message = _join_message(tree, schema)
        if message:
            return LintFinding(message, user_message)
        message = _status_message(tree, question)
        if message:
            return LintFinding(message, _USER_STATUS)
        message = _sequence_message(tree, schema, question)
        return LintFinding(message, _USER_SEQUENCE) if message else None
    except Exception:  # noqa: BLE001 - a lint bug must never block an answer
        return None


def _bare_date_format(tree: exp.Expression) -> str | None:
    """T59a: first non-empty string literal argument of strftime/strptime that holds no % code, else None."""
    for call in tree.find_all(exp.Func):
        name = str(call.name).lower() if isinstance(call, exp.Anonymous) else call.key.lower()
        if name not in ("strftime", "strptime", "timetostr", "strtotime", "strtodate"):
            continue
        args = [value for item in call.args.values() for value in (item if isinstance(item, list) else [item])]
        for literal in args:  # direct arguments only: a literal nested in another call is not the format
            if isinstance(literal, exp.Literal) and literal.is_string and literal.this and "%" not in literal.this:
                return literal.this
    return None


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


# ---- scopes ------------------------------------------------------------------------------------------------------

def _selects(tree: exp.Expression) -> list[exp.Select]:
    """Every SELECT scope of the statement: the outer query, CTEs, derived tables, subqueries, UNION branches."""
    return list(tree.find_all(exp.Select))


def _outer_scope(select: exp.Select) -> exp.Select | None:
    """The SELECT whose aliases `select` may see (correlated subquery); CTEs and derived tables see none."""
    node: exp.Expression | None = select.parent
    while node is not None:
        if isinstance(node, exp.CTE):
            return None
        if isinstance(node, exp.Subquery) and isinstance(node.parent, (exp.From, exp.Join)):
            return None
        if isinstance(node, exp.Select):
            return node
        node = node.parent
    return None


def _direct(select: exp.Select, node_type: type[exp.Expression]) -> list[exp.Expression]:
    """Nodes of `node_type` that belong to this scope, not to a nested one."""
    return [node for node in select.find_all(node_type) if node.find_ancestor(exp.Select) is select]


def _cte_names(tree: exp.Expression) -> set[str]:
    return {cte.alias.lower() for cte in tree.find_all(exp.CTE)}


# ---- same-structure (partitioned) tables ---------------------------------------------------------------------------

def _direct_links(select: exp.Select, schema: SchemaContext) -> list[tuple[str, str]]:
    """Table pairs this SELECT equates column-to-column in ON or WHERE."""
    known = {table.name.lower() for table in schema.tables}
    schema_cols = {table.name.lower(): {c.name.lower() for c in table.columns} for table in schema.tables}
    links: list[tuple[str, str]] = []
    for node in _direct(select, exp.EQ):
        if not (isinstance(node.left, exp.Column) and isinstance(node.right, exp.Column)):
            continue
        if node.find_ancestor(exp.Join, exp.Where) is None:
            continue
        left = _resolve(node.left, select, schema_cols, known)
        right = _resolve(node.right, select, schema_cols, known)
        if left and right and left[0] != right[0]:
            links.append((left[0], right[0]))
    return links


def _partition_message(tree: exp.Expression, schema: SchemaContext) -> str | None:
    group_of = {name.lower(): index for index, names in enumerate(partition_groups(schema.tables)) for name in names}
    if not group_of:
        return None
    ctes = _cte_names(tree)
    for select in _selects(tree):
        seen: dict[int, list[str]] = {}
        for table in _direct(select, exp.Table):
            name = table.name.lower()
            index = group_of.get(name)
            if index is None or name in ctes:
                continue
            names = seen.setdefault(index, [])
            if name not in names:
                names.append(name)
        for names in seen.values():
            if len(names) < 2:
                continue
            parent = {name: name for name in names}

            def find(name: str, parent: dict[str, str] = parent) -> str:
                while parent[name] != name:
                    name = parent[name]
                return name

            for left, right in _direct_links(select, schema):
                if left in parent and right in parent:
                    parent[find(left)] = find(right)
            first = names[0]
            second = next((name for name in names if find(name) != find(first)), None)
            if second is None:
                continue
            return (
                f"Các bảng {first}, {second} cùng cấu trúc (các phần của cùng một dữ liệu) nhưng đang được nối "
                f"qua bảng khác, nên số dòng bị nhân chéo. Câu hỏi về toàn bộ dữ liệu thì gộp bằng "
                f"(SELECT * FROM {first} UNION ALL SELECT * FROM {second} …) rồi mới nối với bảng khác."
            )
    return None


# ---- column resolution -------------------------------------------------------------------------------------------

def _scope_tables(select: exp.Select, known: set[str]) -> dict[str, str]:
    """alias (or table name) -> real table name for the tables this SELECT reads directly."""
    found: dict[str, str] = {}
    ctes = _cte_names(select.root())
    for table in _direct(select, exp.Table):
        name = table.name.lower()
        if name in known and name not in ctes:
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
        scope = _outer_scope(scope)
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
    for select in _selects(tree):
        for node in _direct(select, exp.EQ):
            if not (isinstance(node.left, exp.Column) and isinstance(node.right, exp.Column)):
                continue
            if node.find_ancestor(exp.Join, exp.Where) is None:
                continue
            left = _resolve(node.left, select, schema_cols, known)
            right = _resolve(node.right, select, schema_cols, known)
            if left and right and left[0] != right[0] and (_key_like(left, schema) or _key_like(right, schema)):
                pairs.append((id(select), left, right))
        for node in _direct(select, exp.In):
            query = node.args.get("query")
            if not isinstance(node.this, exp.Column) or not isinstance(query, exp.Subquery):
                continue
            inner = query.this
            if not isinstance(inner, exp.Select) or len(inner.expressions) != 1:
                continue
            item = inner.expressions[0]
            if not isinstance(item, exp.Column):
                continue
            outer = _resolve(node.this, select, schema_cols, known)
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


def _join_message(tree: exp.Expression, schema: SchemaContext) -> tuple[str | None, str]:
    if not schema.foreign_keys:
        return None, ""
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
        ), _USER_JOIN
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
                return f"Phép nối {fk.table} với {fk.ref_table} phải đủ: {full}.", _USER_COMPOSITE
    return None, ""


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


# ---- sequence columns used as quantities (T61b) ----------------------------------------------------------------------

_SEQ_NAME = re.compile(r"(^|_)(seq|sequence|sequential|position|rank|idx|index)$|^add_to_cart_order$|.+_item_id$")
_SEQ_WORDS = re.compile(r"số thứ tự|thứ tự .* trong")


def _is_sequence(ref: tuple[str, str], schema: SchemaContext) -> bool:
    """A column that numbers rows (position in a cart or an order), by its Vietnamese description or its name."""
    table_name, column_name = ref
    for table in schema.tables:
        if table.name.lower() != table_name:
            continue
        for column in table.columns:
            if column.name.lower() != column_name:
                continue
            text = unicodedata.normalize("NFC", column.description_vi or "").strip().lower()
            if text.startswith(("thứ tự", "số thứ tự")) or _SEQ_WORDS.search(text):
                return True
        if not _SEQ_NAME.search(column_name):
            return False
        if column_name.endswith("_item_id") and column_name != "add_to_cart_order":
            return [key.lower() for key in table.primary_key] != [column_name]
        return True
    return False


def _factors(node: exp.Expression) -> list[exp.Expression]:
    """The factors of a product (through parentheses and nested `*`); anything else is one factor."""
    while isinstance(node, exp.Paren):
        node = node.this
    if isinstance(node, exp.Mul):
        return [*_factors(node.left), *_factors(node.right)]
    return [node]


def _sequence_message(tree: exp.Expression, schema: SchemaContext, question: str) -> str | None:
    schema_cols = {t.name.lower(): {c.name.lower() for c in t.columns} for t in schema.tables}
    known = set(schema_cols)
    asked = unicodedata.normalize("NFC", question).lower()
    for select in _selects(tree):
        for node in [*_direct(select, exp.Sum), *_direct(select, exp.Avg)]:
            arg = node.this
            if arg is None:
                continue
            whole = arg
            while isinstance(whole, exp.Paren):
                whole = whole.this
            used = [whole] if isinstance(whole, exp.Column) else []
            for product in arg.find_all(exp.Mul):
                if product.find_ancestor(exp.Select) is select:
                    used += [f for f in _factors(product) if isinstance(f, exp.Column)]
            for column in used:
                ref = _resolve(column, select, schema_cols, known)
                if ref is None or not _is_sequence(ref, schema):
                    continue
                if re.search(r"(?<!\w)" + re.escape(ref[1]) + r"(?!\w)", asked):  # the question names the column
                    continue
                name = next((t.name for t in schema.tables if t.name.lower() == ref[0]), ref[0])
                shown = next((c.name for t in schema.tables if t.name.lower() == ref[0] for c in t.columns
                              if c.name.lower() == ref[1]), ref[1])
                return (f"Cột {name}.{shown} là số thứ tự (ví dụ thứ tự trong giỏ hàng hoặc trong đơn), không phải "
                        "số lượng; nhân hay cộng nó làm sai chỉ số. Nếu không có cột số lượng thì mỗi dòng là một "
                        "đơn vị: doanh thu là SUM(đơn giá) trên các dòng, số lượng là COUNT(*).")
    return None
