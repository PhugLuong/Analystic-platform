"""T59b: JOIN fan-out check. SUM/AVG over a column of table T while the SELECT joins a table B that has several rows
per join-key value repeats every T row, so the sum is multiplied and the average is skewed. Uniqueness of B's join
column is probed in the data (`count(*) = count(DISTINCT col)`), once per (table, column) per call. `check_fanout`
never raises; any parse or database error means "no finding"."""
from __future__ import annotations

import sqlglot
from sqlglot import expressions as exp

from viqa.contracts import SchemaContext
from viqa.sqllint import LintFinding, _direct, _resolve, _scope_tables, _selects

Ref = tuple[str, str]  # (lower-case table, lower-case column)


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def check_fanout(sql: str, schema: SchemaContext, cursor) -> LintFinding | None:
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except Exception:  # noqa: BLE001 - unparseable SQL is the safety check's business
        return None
    if tree is None:
        return None
    try:
        return _check(tree, schema, cursor)
    except Exception:  # noqa: BLE001 - a fan-out check bug must never block an answer
        return None


def _check(tree: exp.Expression, schema: SchemaContext, cursor) -> LintFinding | None:
    names = {table.name.lower(): table.name for table in schema.tables}
    cols = {(table.name.lower(), c.name.lower()): c.name for table in schema.tables for c in table.columns}
    schema_cols = {table.name.lower(): {c.name.lower() for c in table.columns} for table in schema.tables}
    keys = {table.name.lower(): {k.lower() for k in table.primary_key} for table in schema.tables}
    known = set(names)
    fk_cols = {(fk.table.lower(), c.lower()) for fk in schema.foreign_keys
               for c in (fk.columns or [fk.column])}
    unique_cache: dict[Ref, bool] = {}

    def is_unique(ref: Ref) -> bool:
        if ref not in unique_cache:
            try:
                row = cursor.execute(
                    f"SELECT count(*) = count(DISTINCT {_q(cols[ref])}) FROM {_q(names[ref[0]])}").fetchone()
                unique_cache[ref] = bool(row[0]) if row else True
            except Exception:  # noqa: BLE001 - a probe error counts as unique
                unique_cache[ref] = True
        return unique_cache[ref]

    for select in _selects(tree):
        scope = _scope_tables(select, known)
        if len(set(scope.values())) < 2:
            continue
        aggs = _aggregates(select, schema_cols, known, scope)
        if not aggs:
            continue
        edges = _edges(select, schema_cols, known, scope)
        group_refs = _group_refs(select, schema_cols, known)
        for table_t, column_t, agg_name in aggs:
            dist = _distances(table_t, edges)
            for left, right in edges:
                for side, other in ((right, left), (left, right)):
                    # B must lie farther from T than the other end: only then does the edge repeat T rows
                    if side[0] == table_t or dist.get(side[0], -1) < 0 or dist.get(other[0], -1) < 0:
                        continue
                    if dist[side[0]] < dist[other[0]]:
                        continue
                    if side in group_refs or other in group_refs or any(
                            (side[0], key) in group_refs for key in keys.get(side[0], ())):
                        continue
                    if is_unique(side):
                        continue
                    if agg_name == "SUM" and any(
                            _lookup_times_events(side, t_ref, keys, fk_cols, is_unique)
                            for t_ref in _class_of(side, edges) if t_ref[0] == table_t):
                        continue
                    b, t = names[side[0]], names[table_t]
                    return LintFinding(
                        f"Bảng {b} có nhiều dòng cho mỗi giá trị {b}.{cols[side]}, nên khi JOIN, mỗi dòng của {t} "
                        f"bị lặp và {agg_name} trên {t}.{cols.get((table_t, column_t), column_t)} bị tính lặp. "
                        f"Chỉ dùng {b} để lọc bằng EXISTS hoặc IN, hoặc gộp {b} theo {cols[side]} trong truy vấn "
                        "con trước rồi mới JOIN; giữ nguyên chỉ số và điều kiện lọc. "
                        f"Nếu mỗi dòng của {b} là một lần bán và {t}.{cols.get((table_t, column_t), column_t)} là "
                        "đơn giá thì phép nhân là đúng ý: giữ nguyên truy vấn.",
                        f"Truy vấn có thể tính lặp {t}.{cols.get((table_t, column_t), column_t)} do JOIN với {b}.",
                    )
    return None


def _class_of(start: Ref, edges: list[tuple[Ref, Ref]]) -> set[Ref]:
    """Columns equal to `start` through the join conditions of one SELECT (transitive: a = b and b = c)."""
    found = {start}
    queue = [start]
    while queue:
        current = queue.pop()
        for left, right in edges:
            for a, c in ((left, right), (right, left)):
                if a == current and c not in found:
                    found.add(c)
                    queue.append(c)
    return found


def _lookup_times_events(side: Ref, other: Ref, keys: dict[str, set[str]], fk_cols: set[Ref], is_unique) -> bool:
    """T61: SUM of an attribute of a lookup table T (its key is the join column) over the rows of B is meant to
    multiply, unless B is a detail table of T: `side` is part of B's key and every other key column of B is not a
    foreign key (a running number). A B without a key is not a detail table."""
    t_key = keys.get(other[0], set())
    if not (t_key == {other[1]} if t_key else is_unique(other)):
        return False
    b_key = keys.get(side[0], set())
    detail = side[1] in b_key and all((side[0], key) not in fk_cols for key in b_key - {side[1]})
    return not detail


def _aggregates(select: exp.Select, schema_cols, known, scope) -> list[tuple[str, str, str]]:
    """(table, column, 'SUM'|'AVG') for each non-DISTINCT SUM/AVG whose columns all belong to one scope table."""
    found: list[tuple[str, str, str]] = []
    for node in _direct(select, exp.Sum) + _direct(select, exp.Avg):
        arg = node.this
        if arg is None or isinstance(arg, exp.Distinct) or arg.find(exp.Distinct) is not None:
            continue
        if arg.find(exp.Select) is not None:
            continue
        refs = set()
        ok = True
        for column in arg.find_all(exp.Column):
            ref = _resolve(column, select, schema_cols, known)
            if ref is None or ref[0] not in scope.values():
                ok = False
                break
            refs.add(ref)
        if ok and refs and len({table for table, _ in refs}) == 1:
            table, column = sorted(refs)[0]
            found.append((table, column, "SUM" if isinstance(node, exp.Sum) else "AVG"))
    return found


def _edges(select: exp.Select, schema_cols, known, scope) -> list[tuple[Ref, Ref]]:
    """Join conditions `X.a = Y.b` in ON and `USING (c)` between two different base tables of this SELECT."""
    edges: list[tuple[Ref, Ref]] = []
    for join in select.args.get("joins") or []:
        on = join.args.get("on")
        if on is not None:
            for node in on.find_all(exp.EQ):
                if node.find_ancestor(exp.Select) is not select:
                    continue
                if not (isinstance(node.left, exp.Column) and isinstance(node.right, exp.Column)):
                    continue
                left = _resolve(node.left, select, schema_cols, known)
                right = _resolve(node.right, select, schema_cols, known)
                if left and right and left[0] != right[0] and left[0] in scope.values() and right[0] in scope.values():
                    edges.append((left, right))
        using = join.args.get("using")
        table = join.this
        if using and isinstance(table, exp.Table) and (table.alias or table.name).lower() in scope:
            joined = scope[(table.alias or table.name).lower()]
            for ident in using:
                column = ident.name.lower()
                for other in dict.fromkeys(scope.values()):
                    if other != joined and column in schema_cols.get(other, set()) and column in schema_cols[joined]:
                        edges.append(((other, column), (joined, column)))
    return edges


def _distances(start: str, edges: list[tuple[Ref, Ref]]) -> dict[str, int]:
    """Join-graph distance (in edges) of every table reachable from `start`."""
    dist = {start: 0}
    queue = [start]
    while queue:
        current = queue.pop(0)
        for left, right in edges:
            for a, c in ((left[0], right[0]), (right[0], left[0])):
                if a == current and c not in dist:
                    dist[c] = dist[current] + 1
                    queue.append(c)
    return dist


def _group_refs(select: exp.Select, schema_cols, known) -> set[Ref]:
    group = select.args.get("group")
    refs: set[Ref] = set()
    if group is None:
        return refs
    for column in group.find_all(exp.Column):
        ref = _resolve(column, select, schema_cols, known)
        if ref:
            refs.add(ref)
    return refs
