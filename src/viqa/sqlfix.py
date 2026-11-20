"""Deterministic SQL fixes applied before the safety check (T58b)."""
from __future__ import annotations

import re

_WORD = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_BY = re.compile(r"\s+BY\b", re.IGNORECASE)
_SET_OPS = {"UNION", "INTERSECT", "EXCEPT"}


def _top_level_tokens(sql: str) -> list[tuple[str, int, int]]:
    """Words found at parenthesis depth 0, outside strings, quoted names and comments: (UPPER, start, end)."""
    tokens: list[tuple[str, int, int]] = []
    depth, i, n = 0, 0, len(sql)
    while i < n:
        ch = sql[i]
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end < 0 else end + 1
        elif sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            i = n if end < 0 else end + 2
        elif ch in "'\"":
            i += 1
            while i < n:
                if sql[i] == ch:
                    if sql.startswith(ch, i + 1):
                        i += 2
                        continue
                    break
                i += 1
            i += 1
        elif ch == "(":
            depth += 1
            i += 1
        elif ch == ")":
            depth -= 1
            i += 1
        elif ch.isalpha() or ch == "_":
            match = _WORD.match(sql, i)
            assert match is not None
            if depth == 0:
                tokens.append((match.group().upper(), match.start(), match.end()))
            i = match.end()
        elif ch.isdigit():
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
        else:
            i += 1
    return tokens


def parenthesize_union_branches(sql: str) -> str | None:
    """Wrap UNION/INTERSECT/EXCEPT branches that carry ORDER BY or LIMIT in parentheses.

    DuckDB rejects `SELECT … ORDER BY … LIMIT 1 UNION ALL SELECT …` (a non-final branch with ORDER BY or
    LIMIT outside parentheses). Returns the fixed SQL, or None when nothing needs fixing.
    """
    text = sql.rstrip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    tokens = _top_level_tokens(text)
    # Branch boundaries: (start, end) of each branch and the operator span between them.
    branches: list[list[int]] = []
    start = 0
    ops: list[tuple[int, int]] = []
    index = 0
    while index < len(tokens):
        word, tok_start, tok_end = tokens[index]
        if word in _SET_OPS:
            op_end = tok_end
            if index + 1 < len(tokens) and tokens[index + 1][0] in {"ALL", "DISTINCT"}:
                index += 1
                op_end = tokens[index][2]
            branches.append([start, tok_start])
            ops.append((tok_start, op_end))
            start = op_end
        index += 1
    if not ops:
        return None
    branches.append([start, len(text)])

    def body_start(first: int, last: int, is_first: bool) -> int | None:
        """Offset where the wrappable query begins (after whitespace and a leading WITH clause)."""
        pos = first
        while pos < last and text[pos].isspace():
            pos += 1
        if pos >= last or text[pos] == "(":
            return None
        if is_first and _WORD.match(text, pos) and _WORD.match(text, pos).group().upper() == "WITH":  # type: ignore[union-attr]
            for word, tok_start, _ in tokens:
                if word in {"SELECT", "VALUES"} and pos < tok_start < last:
                    return tok_start
            return None
        return pos

    def has_order_or_limit(first: int, last: int) -> bool:
        for word, tok_start, tok_end in tokens:
            if not first <= tok_start < last:
                continue
            if word == "LIMIT" or (word == "ORDER" and _BY.match(text, tok_end)):
                return True
        return False

    plans: list[tuple[int, int] | None] = []
    for n, (first, last) in enumerate(branches):
        begin = body_start(first, last, n == 0)
        if begin is not None and has_order_or_limit(begin, last):
            plans.append((begin, last))
        else:
            plans.append(None)
    if not any(plan is not None for plan in plans[:-1]):
        return None
    out = text
    for plan in reversed(plans):
        if plan is None:
            continue
        begin, last = plan
        end = last
        while end > begin and out[end - 1].isspace():
            end -= 1
        out = out[:begin] + "(" + out[begin:end] + ")" + out[end:]
    return out
