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


# --- T57b: grouping cue, ranking metric column, count without LIMIT, time labels -------------------------------

_TIME_WORDS = {"thời", "ngày", "tuần", "tháng", "quý", "năm", "giờ", "phút", "giây", "kỳ", "thứ", "mùa", "mốc"}
_CUE_STOP = {
    "là", "có", "của", "chiếm", "thế", "nào", "bao", "như", "thì", "hãy", "và", "để", "ra", "khác", "so", "chỉ",
    "trong", "với", "cho", "mà", "được", "bằng", "ở", "từ", "đến", "tại", "khi", "nếu", "sao", "gì",
}
_PER_UNIT_TAIL = re.compile(r"^\W*(?:\w+\s+){0,5}?(?:chỉ tính|chỉ đếm|tính một lần|đếm một lần|có bao nhiêu)(?!\w)")
_CUE = re.compile(
    r"(?<!\w)(theo từng|cho từng|của từng|ở từng|tại từng|với từng|trong từng|giữa từng|từng|giữa các|với mỗi|ở mỗi"
    r"|theo mỗi|mỗi|theo)\s+", re.I)
_SENTENCE_START = re.compile(r"(?:^|[.?!;:\n])\s*$")
# T57b: forms that name the grouping item without doubt; "của từng" is left out ("danh mục của từng sản phẩm"
# only decorates a list) and so is a bare "theo X" ("theo giá niêm yết") or "trên từng".
_STRONG = {"theo từng", "cho từng", "ở từng", "tại từng", "với mỗi", "ở mỗi", "giữa các", "mỗi"}


def _cue_phrase(rest: str) -> str:
    words: list[str] = []
    for word in re.findall(r"[\w]+", rest):
        if word in _CUE_STOP or len(words) >= 3:
            break
        words.append(word)
    return " ".join(words)


def grouping_cue(question: str, strong: bool = False) -> str | None:
    """T57b: the item a question asks to be grouped by ("từng X" after a preposition, at the start or after a
    comma; "với mỗi X", "giữa các X", a leading "Mỗi X", "theo X" for a non-time X), else None.
    Per-unit phrasing ("trung bình mỗi X", "mỗi X chỉ tính/đếm", "mỗi X có bao nhiêu") is a division by a unit;
    "đã/chưa/từng + verb" is "ever". With `strong`, only the unambiguous forms count (used for single_value)."""
    text = unicodedata.normalize("NFC", question).lower()
    for found in _CUE.finditer(text):
        word, rest = re.sub(r"\s+", " ", found.group(1)), text[found.end():]
        phrase = _cue_phrase(rest)
        if not phrase:
            continue
        before = text[:found.start()]
        starts = bool(_SENTENCE_START.search(before))
        if word == "từng" and not (starts or before.rstrip().endswith(",")):
            continue  # "đã từng mua", "chưa từng đặt": "ever", not a grouping
        if word == "mỗi" and not starts:
            continue  # "trung bình mỗi X", "tính cho mỗi X": a unit, not a grouping
        if word in {"mỗi", "với mỗi", "ở mỗi", "theo mỗi"} and _PER_UNIT_TAIL.match(rest):
            continue
        if word == "theo":
            if phrase.split()[0] in _TIME_WORDS or text[found.end():].startswith(("dõi", "đó", "quy")):
                continue
            if before.rstrip().endswith("so với cùng kỳ"):
                continue
        if strong and word not in _STRONG:
            continue
        return phrase
    return None


def _outer_select(sql: str) -> exp.Expression | None:
    try:
        return sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return None


def _is_star(select: exp.Expression) -> bool:
    return any(isinstance(item, exp.Star) or (isinstance(item, exp.Column) and isinstance(item.this, exp.Star))
               for item in select.selects)


_CODE_NAME = re.compile(r"(^id$|_id$|id$|_code$|code$|_ma$|^ma_|^mã)", re.I)


def ranking_metric_missing(sql: str, types: list[str], table_columns: dict[str, str] | None = None,
                           shape: str = "ranking") -> str | None:
    """T57b: the ORDER BY key a ranking hides, when the result has no numeric column to show it.
    Hidden: an expression or a name that is not a table column (a subquery alias); or a real numeric, non-code
    column when the shape is a ranking, or a list sorted DESC. Date, text and code columns are plain sort keys.
    `table_columns` maps lower-case column name to its type."""
    if any(is_numeric_type(dtype) for dtype in types):
        return None
    tree = _outer_select(sql)
    order = tree.args.get("order") if tree is not None else None
    if tree is None or not isinstance(order, exp.Order) or not hasattr(tree, "selects") or _is_star(tree):
        return None
    names = {item.alias_or_name.lower() for item in tree.selects}
    bodies = {(item.this if isinstance(item, exp.Alias) else item).sql("duckdb").lower() for item in tree.selects}
    for ordered in order.expressions:
        key = ordered.this
        if isinstance(key, exp.Column) and table_columns is not None and key.name.lower() in table_columns:
            name = key.name.lower()
            numeric = is_numeric_type(table_columns[name]) and not _CODE_NAME.search(name)
            if numeric and (shape == "ranking" or (shape == "list" and ordered.args.get("desc"))):
                return key.sql("duckdb")
            continue
        if isinstance(key, exp.Literal) and key.is_int:
            continue  # ORDER BY 2: refers to a selected column
        if isinstance(key, exp.Column) and key.name.lower() in names:
            continue
        if key.sql("duckdb").lower() in bodies:
            continue
        return key.sql("duckdb")
    return None


_DOW_NUMERIC = re.compile(
    r"\b(dayofweek|isodow|weekday|dow|dayofweekiso)\s*\(|extract\s*\(\s*(dow|isodow|dayofweek|weekday)\b"
    r"|date_part\s*\(\s*'(dow|isodow|dayofweek|weekday)'|strftime\s*\([^)]*'%[wu]'", re.I)
_DAY_NAME = re.compile(r"\bdayname\s*\(|strftime\s*\([^)]*'%a'", re.I)
_MONTH_NUMERIC = re.compile(
    r"\bmonth\s*\(|extract\s*\(\s*month\b|date_part\s*\(\s*'month'|strftime\s*\([^)]*'%-?m'", re.I)
_YEAR_LIKE = re.compile(r"\byear\s*\(|extract\s*\(\s*year\b|date_part\s*\(\s*'year'|date_trunc|%y", re.I)
_MONTH_OF_YEAR = re.compile(
    r"tháng trong năm|tháng nào trong năm|mùa|chu kỳ"  # month-of-year wording
    r"|gộp\s+(?:tất cả\s+|mọi\s+)?(?:các\s+)?năm|gộp\s+mọi\s+năm"  # explicit "merge the years"
    r"|bất kể\s+(?:các\s+)?năm|không\s+(?:phân biệt|kể)\s+(?:các\s+)?năm"
    r"|tháng\s*0?1\b\D{0,15}?tháng\s*12\b"  # "tháng 1 đến/tới tháng 12", "từ tháng 1 … tháng 12"
    r"|month of year|across (?:all )?years|regardless of (?:the )?year", re.I)
_YEAR_FILTER = re.compile(r"\byear\b|%y|\b\d{4}-\d{2}|'\d{4}'", re.I)
_QUARTER_NUMERIC = re.compile(r"\bquarter\s*\(|extract\s*\(\s*quarter\b|date_part\s*\(\s*'quarter'", re.I)
_QUARTER_OF_YEAR = re.compile(
    r"quý trong năm|quý nào trong năm|mùa|chu kỳ"
    r"|gộp\s+(?:tất cả\s+|mọi\s+)?(?:các\s+)?năm|gộp\s+mọi\s+năm"
    r"|bất kể\s+(?:các\s+)?năm|không\s+(?:phân biệt|kể)\s+(?:các\s+)?năm"
    r"|quý\s*0?1\b\D{0,15}?quý\s*0?4\b"
    r"|quarter of year|across (?:all )?years|regardless of (?:the )?year", re.I)


def _group_bodies(select: exp.Select) -> list[exp.Expression]:
    group = select.args.get("group")
    if not isinstance(group, exp.Group):
        return []
    by_alias = {item.alias.lower(): item.this for item in select.selects if isinstance(item, exp.Alias)}
    bodies: list[exp.Expression] = []
    for key in group.expressions:
        if isinstance(key, exp.Literal) and key.is_int and 1 <= int(key.this) <= len(select.selects):
            item = select.selects[int(key.this) - 1]
            bodies.append(item.this if isinstance(item, exp.Alias) else item)
        elif isinstance(key, exp.Column) and not key.table and key.name.lower() in by_alias:
            bodies.append(by_alias[key.name.lower()])
        else:
            bodies.append(key)
    return bodies


def weekday_number_group(sql: str) -> bool:
    """T57b: GROUP BY a numeric weekday with no weekday name anywhere in the query."""
    tree = _outer_select(sql)
    if tree is None or _DAY_NAME.search(sql):
        return False
    selects = list(tree.find_all(exp.Select))
    aliases = {
        item.alias.lower() for select in selects for item in select.selects
        if isinstance(item, exp.Alias) and _DOW_NUMERIC.search(item.this.sql("duckdb"))
    }  # a subquery may name the numeric weekday that an outer GROUP BY then uses
    for select in selects:
        for body in _group_bodies(select):
            if _DOW_NUMERIC.search(body.sql("duckdb")):
                return True
            if aliases and any(column.name.lower() in aliases for column in body.find_all(exp.Column)):
                return True
    return False


def _unit_number_dates(sql: str, question: str, numeric: re.Pattern[str],
                      exempt: re.Pattern[str]) -> list[tuple[str, str]]:
    if exempt.search(unicodedata.normalize("NFC", question).lower()):
        return []
    tree = _outer_select(sql)
    if tree is None:
        return []
    found: list[tuple[str, str]] = []
    for select in tree.find_all(exp.Select):
        bodies = _group_bodies(select)
        if not any(numeric.search(body.sql("duckdb")) for body in bodies):
            continue
        if any(_YEAR_LIKE.search(body.sql("duckdb")) for body in bodies):
            continue
        where = select.args.get("where")
        if where is not None and _YEAR_FILTER.search(where.sql("duckdb")):
            continue
        for body in bodies:
            if numeric.search(body.sql("duckdb")):
                for column in body.find_all(exp.Column):
                    found.append((column.table.lower(), column.name))
    return found


def month_number_dates(sql: str, question: str) -> list[tuple[str, str]]:
    """T57b: (table alias, date column) pairs of a numeric month grouped without the year; [] if not applicable."""
    return _unit_number_dates(sql, question, _MONTH_NUMERIC, _MONTH_OF_YEAR)


def quarter_number_dates(sql: str, question: str) -> list[tuple[str, str]]:
    """T59a: like month_number_dates, for a numeric quarter grouped without the year."""
    return _unit_number_dates(sql, question, _QUARTER_NUMERIC, _QUARTER_OF_YEAR)


def spans_over_a_year(cursor: object, tables: list[str], column: str) -> bool:
    """True when the date column of one of the tables covers 12 or more month steps. Any error means False."""
    for table in tables:
        try:
            low, high = cursor.execute(  # type: ignore[attr-defined]
                f'SELECT min(CAST("{column}" AS DATE)), max(CAST("{column}" AS DATE)) FROM "{table}"'
            ).fetchone()
        except Exception:  # noqa: BLE001 - a missing column or a non-date column just ends this rule
            continue
        if low is not None and high is not None and (high.year * 12 + high.month) - (low.year * 12 + low.month) >= 12:
            return True
    return False
