"""Data description document (T21a, D10): profile the workspace tables with DuckDB, no LLM involved.

Every number in the document is computed here, so a "describe" answer cannot invent figures.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from viqa.catalog import Catalog
from viqa.contracts import ColumnProfile, DataDocument, ExecutionResult, SchemaContext, TableInfo, TableProfile
from viqa.kinds import column_kind
from viqa.knowledge.fields import GENERAL_MARK, has_meaning

MAX_ISSUES = 12
MAX_NULL_ISSUES = 5
MAX_OUTLIER_ISSUES = 4
MAX_UNDESCRIBED_NAMES = 5
TOP_VALUES = 3
# A numeric column with this few distinct values is a scale or a code (ratings 1-5, flags), not a measure:
# Tukey's rule would call its rare levels outliers.
MIN_DISTINCT_FOR_OUTLIERS = 11
VALUE_CHARS = 60
_KEY_NAME = re.compile(r"(^|_)id$", re.IGNORECASE)
# Types whose min/max/distinct are cheap and meaningful; nested and binary types are counted only.
_NESTED = ("STRUCT", "MAP", "UNION", "BLOB", "BIT", "[")


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _num(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _pct(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _value(value: float) -> str:
    """Vietnamese number style: dot groups thousands, comma marks decimals."""
    if abs(value) >= 1000:
        return _num(round(value))
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def _sentence(text: str) -> str:
    return text.rstrip().rstrip(".")


def _short(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text if len(text) <= VALUE_CHARS else text[: VALUE_CHARS - 1] + "…"


def _meaning(description: str) -> tuple[str, str]:
    text = description.strip()
    if text.endswith(GENERAL_MARK):
        return text[: -len(GENERAL_MARK)].strip(), "general"
    if has_meaning(text):
        return text, "workspace"
    return "", "none"


def _key_columns(schema: SchemaContext, table: TableInfo) -> set[str]:
    keys = set(table.primary_key)
    for fk in schema.foreign_keys:
        if fk.table == table.name:
            keys.add(fk.column)
        if fk.ref_table == table.name:
            keys.add(fk.ref_column)
    keys.update(column.name for column in table.columns if _KEY_NAME.search(column.name))
    return keys


def _profile_table(catalog: Catalog, schema: SchemaContext, table: TableInfo) -> TableProfile:
    con = catalog.cursor()
    source = _quote(table.name)
    keys = _key_columns(schema, table)
    row_count = int(con.execute(f"SELECT COUNT(*) FROM {source}").fetchone()[0])
    columns: list[ColumnProfile] = []
    for info in table.columns:
        kind = column_kind(info.dtype)
        scalar = not any(marker in info.dtype.upper() for marker in _NESTED)
        name = _quote(info.name)
        meaning, meaning_source = _meaning(info.description_vi)
        profile = ColumnProfile(
            name=info.name, duckdb_type=info.dtype, kind=kind, meaning=meaning, meaning_source=meaning_source,
            is_key=info.name in keys,
        )
        if scalar:
            mean_sql = f"AVG({name})::DOUBLE" if kind == "num" else "NULL"
            nulls, distinct, low, high, mean = con.execute(
                f"SELECT COUNT(*) - COUNT({name}), COUNT(DISTINCT {name}), MIN({name})::VARCHAR, "
                f"MAX({name})::VARCHAR, {mean_sql} FROM {source}"
            ).fetchone()
            profile.distinct_count, profile.min, profile.max = int(distinct), _short(low), _short(high)
            profile.mean = None if mean is None else float(mean)
        else:
            nulls = con.execute(f"SELECT COUNT(*) - COUNT({name}) FROM {source}").fetchone()[0]
        profile.null_count = int(nulls)
        profile.null_pct = 100.0 * profile.null_count / row_count if row_count else 0.0
        if scalar and kind == "num" and not profile.is_key and profile.distinct_count >= MIN_DISTINCT_FOR_OUTLIERS:
            _outliers(con, source, name, profile)
        if scalar and kind == "str" and not profile.is_key and 0 < profile.distinct_count < row_count:
            rows = con.execute(
                f"SELECT {name}::VARCHAR, COUNT(*) FROM {source} WHERE {name} IS NOT NULL "
                f"GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {TOP_VALUES}"
            ).fetchall()
            profile.top_values = [_short(value) or "" for value, _ in rows]
        columns.append(profile)
    duplicate_rows = row_count - int(
        con.execute(f"SELECT COUNT(*) FROM (SELECT DISTINCT * FROM {source})").fetchone()[0]
    )
    duplicate_keys = 0
    if table.primary_key:
        key_list = ", ".join(_quote(column) for column in table.primary_key)
        duplicate_keys = row_count - int(
            con.execute(f"SELECT COUNT(*) FROM (SELECT DISTINCT {key_list} FROM {source})").fetchone()[0]
        )
    return TableProfile(
        name=table.name, description=_meaning(table.description_vi)[0], row_count=row_count,
        primary_key=list(table.primary_key), duplicate_rows=duplicate_rows, duplicate_keys=duplicate_keys,
        columns=columns,
    )


def _outliers(con: Any, source: str, name: str, profile: ColumnProfile) -> None:
    """Tukey's rule: values outside [Q1 - 1.5·IQR, Q3 + 1.5·IQR]. Skipped when IQR is 0 (mostly one value)."""
    q1, q3 = con.execute(
        f"SELECT quantile_cont({name}, 0.25)::DOUBLE, quantile_cont({name}, 0.75)::DOUBLE FROM {source}"
    ).fetchone()
    if q1 is None or q3 is None or q3 == q1:
        return
    spread = 1.5 * (q3 - q1)
    low, high = q1 - spread, q3 + spread
    below, above = con.execute(
        f"SELECT COUNT(*) FILTER (WHERE {name} < ?), COUNT(*) FILTER (WHERE {name} > ?) FROM {source}", [low, high]
    ).fetchone()
    profile.outliers_below, profile.outliers_above = int(below), int(above)
    profile.outlier_count = profile.outliers_below + profile.outliers_above
    profile.outlier_bounds = [low, high]


def _issues(tables: list[TableProfile]) -> list[str]:
    severe: list[str] = []
    for table in tables:
        if table.duplicate_keys:
            severe.append(
                f"Khóa chính của bảng {table.name} ({', '.join(table.primary_key)}) bị lặp ở "
                f"{_num(table.duplicate_keys)} dòng."
            )
        if table.duplicate_rows:
            severe.append(f"Bảng {table.name} có {_num(table.duplicate_rows)} dòng trùng lặp hoàn toàn.")
    pairs = [(table, column) for table in tables for column in table.columns]
    missing = sorted((pair for pair in pairs if pair[1].null_count), key=lambda pair: -pair[1].null_pct)
    nulls = [
        f"Cột {table.name}.{column.name} thiếu {_pct(column.null_pct)}% giá trị ({_num(column.null_count)} dòng)."
        for table, column in missing[:MAX_NULL_ISSUES]
    ]
    unusual = sorted(
        (pair for pair in pairs if pair[1].outlier_count),
        key=lambda pair: -(pair[1].outlier_count or 0) / max(pair[0].row_count, 1),
    )
    outliers = []
    for table, column in unusual[:MAX_OUTLIER_ISSUES]:
        low, high = column.outlier_bounds or [0.0, 0.0]
        sides = []
        if column.outliers_below:
            sides.append(f"{_num(column.outliers_below)} giá trị nhỏ hơn {_value(low)}")
        if column.outliers_above:
            sides.append(f"{_num(column.outliers_above)} giá trị lớn hơn {_value(high)}")
        target = f"Cột {table.name}.{column.name} có"
        if len(sides) == 1:
            outliers.append(f"{target} {sides[0]} (ngoại lai theo quy tắc IQR).")
        else:
            outliers.append(
                f"{target} {_num(column.outlier_count or 0)} giá trị ngoại lai theo quy tắc IQR ({', '.join(sides)})."
            )
    undescribed = [f"{table.name}.{column.name}" for table, column in pairs if column.meaning_source == "none"]
    meaning: list[str] = []
    if undescribed:
        more = ", …" if len(undescribed) > MAX_UNDESCRIBED_NAMES else ""
        shown = ", ".join(undescribed[:MAX_UNDESCRIBED_NAMES]) + more
        meaning.append(f"{len(undescribed)} cột chưa có ý nghĩa ({shown}); có thể bổ sung ở trang Tri thức.")
    head = (severe + nulls + outliers)[: MAX_ISSUES - len(meaning)]
    return head + meaning


def _summary(tables: list[TableProfile], subset: bool, relations: int) -> list[str]:
    rows = sum(table.row_count for table in tables)
    columns = [column for table in tables for column in table.columns]
    scope = "Phần dữ liệu được hỏi" if subset else "Dữ liệu"
    lines = [f"{scope} gồm {len(tables)} bảng, tổng {_num(rows)} dòng và {len(columns)} cột."]
    if relations:
        lines.append(f"Các bảng nối với nhau qua {relations} quan hệ khóa ngoại.")
    for table in tables:
        text = f"Bảng {table.name}: {_num(table.row_count)} dòng, {len(table.columns)} cột"
        lines.append(text + (f"; {_sentence(table.description)}." if table.description else "."))
    described = [column for column in columns if column.meaning_source != "none"]
    general = sum(column.meaning_source == "general" for column in columns)
    if columns:
        lines.append(
            f"{len(described)}/{len(columns)} cột đã có ý nghĩa "
            f"({len(described) - general} từ dữ liệu của workspace, {general} từ tri thức chung)."
        )
    return lines


def describe_data(catalog: Catalog, schema: SchemaContext, tables: Iterable[str] = ()) -> DataDocument:
    """Profile the asked tables, or every table when none is named (or none of the names exist)."""
    wanted = [name for name in tables if name in schema.table_names()]
    chosen = [table for table in schema.tables if table.name in wanted] if wanted else list(schema.tables)
    names = {table.name for table in chosen}
    profiles = [_profile_table(catalog, schema, table) for table in chosen]
    links = [fk for fk in schema.foreign_keys if fk.table in names or fk.ref_table in names]
    return DataDocument(
        summary=_summary(profiles, bool(wanted) and len(chosen) < len(schema.tables), len(links)),
        tables=profiles,
        relations=[f"{fk.table}.{fk.column} → {fk.ref_table}.{fk.ref_column}" for fk in links],
        issues=_issues(profiles),
        conventions=list(schema.conventions),
    )


DOCUMENT_COLUMNS = [
    ("bang", "VARCHAR"), ("cot", "VARCHAR"), ("kieu", "VARCHAR"), ("y_nghia", "VARCHAR"),
    ("ty_le_thieu_pct", "DOUBLE"), ("so_gia_tri_khac", "BIGINT"), ("nho_nhat", "VARCHAR"),
    ("lon_nhat", "VARCHAR"), ("ngoai_lai", "BIGINT"),
]


def document_result(document: DataDocument) -> ExecutionResult:
    """The column profile as a plain result table, so clients without a document view still show it."""
    rows = [
        [table.name, column.name, column.duckdb_type, column.meaning, round(column.null_pct, 2),
         column.distinct_count, column.min, column.max, column.outlier_count]
        for table in document.tables
        for column in table.columns
    ]
    return ExecutionResult(
        columns=[name for name, _ in DOCUMENT_COLUMNS], column_types=[dtype for _, dtype in DOCUMENT_COLUMNS],
        rows=rows, row_count=len(rows),
    )
