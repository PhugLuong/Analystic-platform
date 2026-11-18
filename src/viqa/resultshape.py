"""T55a: shape checks on a result: a label column for grouped questions, and the item count a question asks for."""
from __future__ import annotations

import re
import unicodedata

import sqlglot
from sqlglot import expressions as exp

_NUMERIC_PREFIXES = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER",
                     "UBIGINT", "UHUGEINT", "INT", "FLOAT", "DOUBLE", "REAL", "DECIMAL", "NUMERIC")
_INTEGER_PREFIXES = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER",
                     "UBIGINT", "UHUGEINT", "INT")

_WORDS = {
    "mười lăm": 15, "hai mươi": 20, "hai": 2, "ba": 3, "bốn": 4, "tư": 4, "năm": 5, "sáu": 6, "bảy": 7,
    "tám": 8, "chín": 9, "mười": 10,
}
_NUM = "|".join(sorted(map(re.escape, _WORDS), key=len, reverse=True))
_TIME_UNITS = {"ngày", "tuần", "tháng", "quý", "năm", "giờ", "phút", "giây", "kỳ"}
_FILTER_WORDS = {
    "trên", "dưới", "hơn", "từ", "đến", "khoảng", "tối", "thiểu", "đa", "quá", "ít", "nhiều", "bằng", "là", "tới",
    "gần", "xấp", "xỉ", "lớn", "nhỏ", "cao", "thấp",
}
# "năm" is also "year": it only counts as the number five at the start or after a request verb.
_NAM_LEADERS = {"liệt", "kê", "kể", "nêu", "hãy", "tìm", "lấy", "xếp", "hạng", "gồm", "cho", "biết", "chọn"}
_TAIL = r"(?:nào|đầu tiên|đầu|(?:\w+\s+){0,3}?nhất)"
_TOP = re.compile(r"\btop\s*(\d{1,3})\b", re.I)
_COUNT = re.compile(rf"(?<!\w)(\d{{1,3}}|{_NUM})\s+(\w+)((?:\s+\w+){{0,4}}?)\s+{_TAIL}(?!\w)", re.I)


def is_numeric_type(dtype: str) -> bool:
    return dtype.upper().startswith(_NUMERIC_PREFIXES)


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", " ", unicodedata.normalize("NFC", text).lower()).strip()


_WEAK = {"is", "has", "the", "of", "id", "num", "no", "theo", "từ", "và"}


def _tokens(text: str) -> set[str]:
    return {word for word in _norm(text).split() if len(word) >= 3 and word not in _WEAK}


def missing_label_column(columns: list[str], types: list[str], dimensions: list[str]) -> bool:
    """True when no column can name the compared items (a text/date column, or an integer named after a dimension)."""
    dims = [dim for dim in dimensions if _norm(dim)]
    for name, dtype in zip(columns, types, strict=False):
        if not is_numeric_type(dtype):
            return False
        if dtype.upper().startswith(_INTEGER_PREFIXES):
            if _tokens(name) & set().union(*map(_tokens, dims)) if dims else False:
                return False
    return True


def requested_count(question: str) -> int | None:
    """The number of items the question asks for ("top 5", "năm nhà hàng nào", "mười hãng ..."), else None."""
    text = unicodedata.normalize("NFC", question).lower()
    match = _TOP.search(text)
    if match:
        value = int(match.group(1))
        return value if 1 <= value <= 50 else None
    for found in _COUNT.finditer(text):
        token, first = found.group(1), found.group(2)
        if first in _TIME_UNITS or first in {"nào", "đầu"} or first.isdigit():
            continue
        before = text[:found.start()].split()
        if before and before[-1] in _FILTER_WORDS:
            continue
        if token == "năm" and before and before[-1] not in _NAM_LEADERS:
            continue
        value = int(token) if token.isdigit() else _WORDS[token]
        if 1 <= value <= 50 and not (token.isdigit() and token.startswith("0")):
            return value
    return None


def limit_value(sql: str) -> int | None:
    """The integer LIMIT of the outermost SELECT, or None when absent or not a plain integer."""
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return None
    limit = tree.args.get("limit") if tree is not None else None
    node = limit.args.get("expression") if isinstance(limit, exp.Limit) else None
    if isinstance(node, exp.Literal) and node.is_int:
        return int(node.this)
    return None
