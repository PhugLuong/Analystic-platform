from __future__ import annotations

import codecs
import csv
import hashlib
import json
import os
import re
import shutil
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import duckdb
import yaml
from openpyxl import load_workbook

from viqa.catalog import Catalog
from viqa.manifest import load_manifest
from viqa.workspaces import vnformat

FK_MIN_COVERAGE = 0.95
FK_SUFFIX_MIN_KEY = 6  # T29c: a key name shorter than this is too generic for the "<prefix>_<key>" rule
_SUPPORTED = {".csv", ".tsv", ".json", ".xlsx"}
_COMPLEX_TYPES = ("STRUCT", "LIST", "MAP", "UNION")


class WorkspaceImportError(ValueError):
    """A safe Vietnamese import error that can be displayed to users."""


@dataclass(frozen=True)
class SourceFile:
    path: Path
    original_name: str


@dataclass(frozen=True)
class ImportLimits:
    max_files: int = 10
    max_file_bytes: int = 50 * 1024 * 1024
    max_rows_per_table: int = 2_000_000
    max_columns_per_table: int = 200
    max_tables_per_workspace: int = 30


_DEFAULT_LIMITS = ImportLimits()


def _basename(name: str) -> str:
    return name.replace("\\", "/").rsplit("/", 1)[-1]


def _quote(value: str) -> str:
    return f'"{value.replace(chr(34), chr(34) * 2)}"'


def _sql_path(path: Path) -> str:
    return "'" + str(path.resolve()).replace("'", "''") + "'"


_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def safe_identifier(raw: str, taken: set[str], reserved: set[str], fallback: str) -> str:
    normalized = unicodedata.normalize("NFKD", raw.replace("đ", "d").replace("Đ", "D"))
    normalized = "".join(character for character in normalized if not unicodedata.combining(character))
    # CamelCase headers (CustomerID, OrderDetailID, PostalCode) become snake_case so key inference
    # (`_id` suffix, `ma_` prefix) works on them: found with the BIRD retail_world import (T03b).
    normalized = _CAMEL_BOUNDARY.sub("_", normalized).lower()
    value = re.sub(r"[^a-z0-9]+", "_", normalized).strip("_") or fallback
    if value[0].isdigit():
        value = ("t_" if fallback.startswith("bang_") else "c_") + value
    value = value[:63]
    if value in reserved:
        value = value[:62] + "_"
    base = value
    suffix = 2
    while value in taken:
        marker = f"_{suffix}"
        value = base[: 63 - len(marker)] + marker
        suffix += 1
    return value


def paste_to_source(text: str, table_name: str, dest_dir: Path, index: int) -> SourceFile:
    stripped = text.strip()
    if not stripped:
        raise WorkspaceImportError("Chưa có dữ liệu để dán")
    first_line = stripped.splitlines()[0]
    suffix = ".json" if stripped.startswith("[") else ".tsv" if "\t" in first_line else ".csv"
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"src_{index}{suffix}"
    path.write_text(text, encoding="utf-8")
    return SourceFile(path, f"{table_name.strip() or 'du_lieu_dan'}{suffix}")


def _validate_name(name: str) -> str:
    value = name.strip()
    if not 1 <= len(value) <= 80:
        raise WorkspaceImportError("Tên không gian làm việc phải từ 1 đến 80 ký tự")
    return value


def _validate_utf8(source: SourceFile) -> None:
    decoder = codecs.getincrementaldecoder("utf-8-sig")(errors="strict")
    try:
        with source.path.open("rb") as stream:
            while block := stream.read(1024 * 1024):
                decoder.decode(block)
            decoder.decode(b"", final=True)
    except UnicodeDecodeError as exc:
        raise WorkspaceImportError(
            f"File \"{_basename(source.original_name)}\" không phải UTF-8. Hãy lưu lại dạng UTF-8"
        ) from exc


def _validate_json(source: SourceFile) -> None:
    try:
        value = json.loads(source.path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError) as exc:
        message = str(exc).splitlines()[0][:200]
        raise WorkspaceImportError(
            f"Không đọc được file \"{_basename(source.original_name)}\": {message}"
        ) from exc
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise WorkspaceImportError(f"File \"{_basename(source.original_name)}\": JSON phải là mảng các đối tượng")


def validate_sources(sources: list[SourceFile], name: str, limits: ImportLimits) -> str:
    clean_name = _validate_name(name)
    if not 1 <= len(sources) <= limits.max_files:
        raise WorkspaceImportError(f"Cần từ 1 đến {limits.max_files} file")
    for source in sources:
        original = _basename(source.original_name)
        suffix = Path(original).suffix.lower()
        if suffix not in _SUPPORTED:
            raise WorkspaceImportError(f"File \"{original}\": chỉ nhận CSV, TSV, JSON hoặc XLSX")
        try:
            size = source.path.stat().st_size
        except OSError as exc:
            message = str(exc).splitlines()[0][:200]
            raise WorkspaceImportError(f"Không đọc được file \"{original}\": {message}") from exc
        if size > limits.max_file_bytes:
            mb = limits.max_file_bytes / (1024 * 1024)
            label = str(int(mb)) if mb.is_integer() else f"{mb:g}"
            raise WorkspaceImportError(f"File \"{original}\" vượt quá {label} MB")
        if suffix in {".csv", ".tsv", ".json"}:
            _validate_utf8(source)
        if suffix == ".json":
            _validate_json(source)
    return clean_name


def _reader(
    path: Path, suffix: str, skip: int = 0, all_varchar: bool = False, as_varchar: tuple[str, ...] = ()
) -> str:
    quoted = _sql_path(path)
    if suffix == ".json":
        return f"read_json({quoted}, format='array')"
    delimiter = ", delim='\\t'" if suffix == ".tsv" else ""
    extra = f", skip={skip}" if skip else ""
    if all_varchar:
        extra += ", all_varchar=true"
    if as_varchar:
        pairs = ", ".join(f"'{name.replace(chr(39), chr(39) * 2)}': 'VARCHAR'" for name in as_varchar)
        extra += f", types={{{pairs}}}"
    return f"read_csv({quoted}, header=true, auto_detect=true, sample_size=-1{delimiter}{extra})"


def _reserved(con: duckdb.DuckDBPyConnection) -> set[str]:
    return {row[0].lower() for row in con.execute(
        "SELECT keyword_name FROM duckdb_keywords() WHERE keyword_category = 'reserved'"
    ).fetchall()}


def _import_tabular(
    con: duckdb.DuckDBPyConnection,
    path: Path,
    suffix: str,
    table_raw: str,
    source_name: str,
    taken_tables: set[str],
    reserved: set[str],
    limits: ImportLimits,
    table_index: int,
    sheet: str | None = None,
    trimmed: tuple[int, int] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    plan = vnformat.plan_csv(path, suffix) if suffix in {".csv", ".tsv"} and trimmed is None else None
    try:
        if plan is not None:
            trimmed = (plan.top, plan.bottom)
            path = plan.path
        return _import_prepared(
            con, path, suffix, table_raw, source_name, taken_tables, reserved, limits, table_index, sheet,
            trimmed or (0, 0), plan.skip if plan is not None else 0,
        )
    finally:
        if plan is not None:
            plan.close()


def _import_prepared(
    con: duckdb.DuckDBPyConnection,
    path: Path,
    suffix: str,
    table_raw: str,
    source_name: str,
    taken_tables: set[str],
    reserved: set[str],
    limits: ImportLimits,
    table_index: int,
    sheet: str | None,
    trimmed: tuple[int, int],
    skip: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    original = _basename(source_name)
    reader = _reader(path, suffix, skip)
    try:
        described = con.execute(f"DESCRIBE SELECT * FROM {reader}").fetchall()
        row_count = int(con.execute(f"SELECT COUNT(*) FROM {reader}").fetchone()[0])
    except duckdb.Error as exc:
        raise WorkspaceImportError(f"Không đọc được file \"{original}\": {str(exc).splitlines()[0][:200]}") from exc
    if row_count == 0:
        raise WorkspaceImportError(f"File \"{original}\" không có dòng dữ liệu")
    if row_count > limits.max_rows_per_table or len(described) > limits.max_columns_per_table:
        raise WorkspaceImportError(f"File \"{original}\" vượt giới hạn dòng hoặc cột")
    fixes: dict[str, vnformat.ColumnFix] = {}
    if suffix != ".json":
        try:
            fixes = vnformat.plan_columns(con, _reader(path, suffix, skip, all_varchar=True), described)
        except duckdb.Error:
            fixes = {}
        if fixes:
            reader = _reader(path, suffix, skip, as_varchar=tuple(fixes))
    table_name = safe_identifier(table_raw, taken_tables, reserved, f"bang_{table_index}")
    taken_tables.add(table_name)
    taken_columns: set[str] = set()
    columns: dict[str, str] = {}
    expressions: list[str] = []
    for index, row in enumerate(described, 1):
        raw_name, dtype = str(row[0]), str(row[1])
        column = safe_identifier(raw_name.lstrip("\ufeff"), taken_columns, reserved, f"cot_{index}")
        taken_columns.add(column)
        expression = _quote(raw_name)
        fix = fixes.get(raw_name)
        if fix is not None:
            expression = fix.parsed_sql
        elif dtype.upper().startswith(_COMPLEX_TYPES) or dtype.endswith("[]"):
            expression = f"CAST(to_json({expression}) AS VARCHAR)"
        expressions.append(f"{expression} AS {_quote(column)}")
        columns[column] = f'Cột "{raw_name.lstrip(chr(0xfeff))}"' + (
            vnformat.VN_NOTE if fix is not None and fix.vietnamese_number else ""
        )
    con.execute(f"CREATE TABLE {_quote(table_name)} AS SELECT {', '.join(expressions)} FROM {reader}")
    converted = _convert_numeric_text(con, table_name) if suffix != ".json" else []
    for item in converted:  # T55a: a percent column keeps its scale; the unit goes into the column's meaning
        if item["unit"] == "%":
            columns[item["column"]] += PERCENT_NOTE
    description = f'Dữ liệu tải lên từ file "{original}"'
    if sheet is not None:
        description += f' (trang "{sheet}")'
    if trimmed[0] and trimmed[1]:
        description += f"; bỏ {trimmed[0]} dòng tiêu đề phía trên và {trimmed[1]} dòng tổng ở cuối"
    elif trimmed[0]:
        description += f"; bỏ {trimmed[0]} dòng tiêu đề phía trên"
    elif trimmed[1]:
        description += f"; bỏ {trimmed[1]} dòng tổng ở cuối"
    manifest_table = {"description_vi": description, "primary_key": [], "columns": columns}
    workspace_table: dict[str, Any] = {"name": table_name, "row_count": row_count, "source_file": original}
    if converted:
        workspace_table["converted_columns"] = converted
    return manifest_table, workspace_table


# T55a: text columns that really hold numbers ("$1,234", "130.5%", "1 234") become DOUBLE on import.
NUMERIC_TEXT_MIN_SHARE = 0.98
PERCENT_NOTE = " (đơn vị %)"
_NUMERIC_TEXT_SQL = r"[-+]?[$€£]?\s*[-+]?(\d{1,3}([, ]\d{3})+|\d+)?(\.\d+)?\s*%?"
_ZERO_LEAD_SQL = r"[-+]?[$€£]?\s*[-+]?0\d.*"


def _convert_numeric_text(con: duckdb.DuckDBPyConnection, table: str) -> list[dict[str, Any]]:
    """Turns VARCHAR columns that are >= 98% numbers (with $ € £, a trailing %, thousands separators) into DOUBLE.
    Unconvertible values become NULL. Key-like columns and codes with a leading zero ("01234") stay text."""
    candidates = [
        name for name, dtype in _column_types(con, table).items()
        if dtype.upper() == "VARCHAR" and not _is_key_like(name)
    ]
    if not candidates:
        return []
    parts = []
    for name in candidates:
        text = f"NULLIF(trim({_quote(name)}), '')"
        full = f"regexp_full_match({text}, '{_NUMERIC_TEXT_SQL}') AND {text} ~ '[0-9]'"
        parts.append(
            f"count({text}), count(*) FILTER (WHERE {full}), "
            f"count(*) FILTER (WHERE {full} AND regexp_full_match({text}, '{_ZERO_LEAD_SQL}')), "
            f"count(*) FILTER (WHERE {full} AND contains({text}, '%'))"
        )
    stats = con.execute(f"SELECT {', '.join(parts)} FROM {_quote(table)}").fetchone()
    converted: list[dict[str, Any]] = []
    for index, name in enumerate(candidates):
        filled, matched, zero_led, percent = stats[index * 4:index * 4 + 4]
        if not filled or matched < NUMERIC_TEXT_MIN_SHARE * filled or zero_led:
            continue
        text = f"NULLIF(trim({_quote(name)}), '')"
        full = f"regexp_full_match({text}, '{_NUMERIC_TEXT_SQL}') AND {text} ~ '[0-9]'"
        con.execute(
            f"ALTER TABLE {_quote(table)} ALTER COLUMN {_quote(name)} SET DATA TYPE DOUBLE USING "
            f"CASE WHEN {full} THEN TRY_CAST(regexp_replace({text}, '[\\s,$€£%+]', '', 'g') AS DOUBLE) END"
        )
        converted.append({"column": name, "unit": "%" if percent else None, "nulled": int(filled - matched)})
    return converted


def _sheet_rows(sheet: Any, source_name: str, limits: ImportLimits) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for row in sheet.iter_rows(values_only=True):
        if any(value is not None for value in row):
            rows.append(list(row))
            if len(rows) - 1 > limits.max_rows_per_table:
                raise WorkspaceImportError(f"File \"{source_name}\" vượt giới hạn dòng hoặc cột")
    return rows


def _write_sheet_csv(rows: list[list[Any]], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        for row in rows:
            writer.writerow([
                value.isoformat() if isinstance(value, (datetime, date)) else "" if value is None else value
                for value in row
            ])


def _import_source(
    con: duckdb.DuckDBPyConnection,
    source: SourceFile,
    directory: Path,
    taken_tables: set[str],
    reserved: set[str],
    limits: ImportLimits,
    next_index: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    original = _basename(source.original_name)
    suffix = Path(original).suffix.lower()
    stem = Path(original).stem
    if suffix != ".xlsx":
        manifest_table, workspace_table = _import_tabular(
            con, source.path, suffix, stem, original, taken_tables, reserved, limits, next_index
        )
        return [{workspace_table["name"]: manifest_table}], [workspace_table]
    try:
        book = load_workbook(source.path, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - convert parser errors to a user-safe import error
        raise WorkspaceImportError(f"Không đọc được file \"{original}\": {str(exc).splitlines()[0][:200]}") from exc
    try:
        populated = [(sheet.title, _sheet_rows(sheet, original, limits)) for sheet in book.worksheets]
    finally:
        book.close()
    populated = [(title, rows) for title, rows in populated if len(rows) >= 2]
    trimmed = [vnformat.trim_rows(rows) for _, rows in populated]
    keep = [index for index, (rows, _, _) in enumerate(trimmed) if len(rows) >= 2]
    populated = [(populated[index][0], trimmed[index]) for index in keep]
    if not populated:
        raise WorkspaceImportError(f"File \"{original}\" không có dòng dữ liệu")
    results: list[dict[str, Any]] = []
    workspace_tables: list[dict[str, Any]] = []
    for offset, (title, (rows, top, bottom)) in enumerate(populated):
        temp_csv = directory / f".sheet-{uuid4().hex[:8]}.csv"
        try:
            _write_sheet_csv(rows, temp_csv)
            raw_name = stem if len(populated) == 1 else title
            manifest_table, workspace_table = _import_tabular(
                con, temp_csv, ".csv", raw_name, original, taken_tables, reserved, limits, next_index + offset,
                title, (top, bottom),
            )
            results.append({workspace_table["name"]: manifest_table})
            workspace_tables.append(workspace_table)
        finally:
            temp_csv.unlink(missing_ok=True)
    return results, workspace_tables


def _column_types(con: duckdb.DuckDBPyConnection, table: str) -> dict[str, str]:
    return {str(row[0]): str(row[1]) for row in con.execute(f"DESCRIBE {_quote(table)}").fetchall()}


# First-column key names: `_id`, `_ma`, `_code`, and since T15d also `_number`/`_no`/`_num`/`_key`
# (order_number, customer_no…: found with the BIRD car_retails import, T03b).
_KEY_SUFFIX = re.compile(r"(_id|_ma|_code|_number|_no|_num|_key)$")
_PAIR_MAX_DISTINCT = 50  # T29a: second column of a composite key may be categorical up to this many values
_PAIR_MAX_TRIES = 20


def _primary_keys(con: duckdb.DuckDBPyConnection, tables: dict[str, Any], only: set[str] | None = None) -> None:
    for table, metadata in tables.items():
        if only is not None and table not in only:
            continue
        columns = list(metadata["columns"])
        candidates = [
            column for index, column in enumerate(columns)
            if (
                column in {"id", "ma"}
                or column in {f"{table}_id", f"ma_{table}"}
                or (
                    index == 0
                    and (column.startswith("ma_") or _KEY_SUFFIX.search(column) is not None)
                )
            )
        ]
        metadata["primary_key"] = []
        row_count = con.execute(f"SELECT COUNT(*) FROM {_quote(table)}").fetchone()[0]
        for column in candidates:
            total, distinct_count = con.execute(
                f"SELECT COUNT(*), COUNT(DISTINCT {_quote(column)}) FROM {_quote(table)} "
                f"WHERE {_quote(column)} IS NOT NULL"
            ).fetchone()
            if total == row_count and distinct_count == row_count:
                metadata["primary_key"] = [column]
                break
        if not metadata["primary_key"] and row_count:
            metadata["primary_key"] = _composite_key(con, table, columns, row_count, _other_tables(con, tables, table))


def _other_tables(con: duckdb.DuckDBPyConnection, tables: dict[str, Any], table: str) -> dict[str, dict[str, str]]:
    """Column -> type family of every other table (used to prefer pairs that recur elsewhere, T29a round 2)."""
    return {
        other: {name: _type_family(dtype) for name, dtype in _column_types(con, other).items()}
        for other in tables if other != table
    }


def _is_key_like(column: str) -> bool:
    return column in {"id", "ma"} or column.startswith("ma_") or _KEY_SUFFIX.search(column) is not None


def _composite_key(
    con: duckdb.DuckDBPyConnection, table: str, columns: list[str], row_count: int,
    others: dict[str, dict[str, str]],
) -> list[str]:
    """Valid (key-like column, key-like or low-cardinality column) pair, T29a; [] when none.

    Prefers the first valid pair whose two columns also appear together (same type family) in another table,
    since that is what foreign keys can use; otherwise the first valid pair.
    """
    categorical: dict[str, bool] = {}

    def second_ok(column: str) -> bool:
        if _is_key_like(column):
            return True
        if column not in categorical:
            nulls, distinct_count = con.execute(
                f"SELECT COUNT(*) FILTER (WHERE {_quote(column)} IS NULL), COUNT(DISTINCT {_quote(column)}) "
                f"FROM {_quote(table)}"
            ).fetchone()
            categorical[column] = nulls == 0 and distinct_count <= _PAIR_MAX_DISTINCT
        return categorical[column]

    seen: set[frozenset[str]] = set()
    tried = 0
    valid: list[list[str]] = []
    own_types = {name: _type_family(dtype) for name, dtype in _column_types(con, table).items()}
    for first in columns:
        if not _is_key_like(first):
            continue
        for second in columns:
            if second == first or frozenset((first, second)) in seen or not second_ok(second):
                continue
            seen.add(frozenset((first, second)))
            if tried >= _PAIR_MAX_TRIES:
                break
            tried += 1
            a, b = _quote(first), _quote(second)
            complete, distinct_count = con.execute(
                f"SELECT COUNT(*) FILTER (WHERE {a} IS NOT NULL AND {b} IS NOT NULL), COUNT(DISTINCT ({a}, {b})) "
                f"FROM {_quote(table)}"
            ).fetchone()
            if complete == row_count and distinct_count == row_count:
                valid.append([first, second] if columns.index(first) < columns.index(second) else [second, first])
        if tried >= _PAIR_MAX_TRIES:
            break
    for pair in valid:
        if any(all(other.get(name, "") == own_types[name] for name in pair) for other in others.values()):
            return pair
    return valid[0] if valid else []


def _type_family(dtype: str) -> str:
    upper = dtype.upper()
    if any(token in upper for token in ("INT", "DECIMAL", "DOUBLE", "FLOAT", "REAL", "HUGEINT")):
        return "number"
    if any(token in upper for token in ("VARCHAR", "CHAR", "TEXT")):
        return "string"
    return upper


def _composite_foreign_keys(
    con: duckdb.DuckDBPyConnection, tables: dict[str, Any], types: dict[str, dict[str, str]], parent: str,
    primary: list[str],
) -> list[dict[str, Any]]:
    first, second = primary
    found: list[dict[str, Any]] = []
    for child, child_meta in tables.items():
        if child == parent or first not in child_meta["columns"] or second not in child_meta["columns"]:
            continue
        if any(_type_family(types[child][name]) != _type_family(types[parent][name]) for name in primary):
            continue
        a, b = _quote(first), _quote(second)
        total, matched = con.execute(
            f"SELECT COUNT(*), COUNT(*) FILTER (WHERE p.{a} IS NOT NULL) "
            f"FROM {_quote(child)} c LEFT JOIN {_quote(parent)} p ON c.{a} = p.{a} AND c.{b} = p.{b} "
            f"WHERE c.{a} IS NOT NULL AND c.{b} IS NOT NULL"
        ).fetchone()
        if total and matched == total:
            found.append({
                "table": child, "column": first, "ref_table": parent, "ref_column": first,
                "columns": list(primary), "ref_columns": list(primary),
            })
    return found


def infer_foreign_keys(con: duckdb.DuckDBPyConnection, tables: dict[str, Any]) -> list[dict[str, Any]]:
    types = {table: _column_types(con, table) for table in tables}
    foreign_keys: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    for parent, parent_meta in tables.items():
        primary = parent_meta.get("primary_key", [])
        if len(primary) == 2:
            foreign_keys.extend(_composite_foreign_keys(con, tables, types, parent, primary))
        if len(primary) != 1:
            continue
        key = primary[0]
        suffix = f"_{key}" if key not in ("id", "ma") and len(key) >= FK_SUFFIX_MIN_KEY else None
        for child, child_meta in tables.items():
            if child == parent:
                continue
            expected = {key}
            if key == "id":
                expected.update({f"{parent}_id", f"{parent.removesuffix('s')}_id"})
            elif key == "ma":
                expected.update({f"ma_{parent}", f"ma_{parent.removesuffix('s')}"})
            for column in child_meta["columns"]:
                if column not in expected and not (suffix and column.endswith(suffix)):
                    continue
                if _type_family(types[child][column]) != _type_family(types[parent][key]):
                    continue
                total, matched = con.execute(
                    f"SELECT COUNT(*), COUNT(*) FILTER (WHERE p.{_quote(key)} IS NOT NULL) "
                    f"FROM {_quote(child)} c LEFT JOIN {_quote(parent)} p ON c.{_quote(column)} = p.{_quote(key)} "
                    f"WHERE c.{_quote(column)} IS NOT NULL"
                ).fetchone()
                if total and matched / total >= FK_MIN_COVERAGE:
                    candidates.append({
                        "table": child, "column": column, "ref_table": parent, "ref_column": key,
                        "_coverage": matched / total,
                    })
    # A child column that fits several parents keeps one: best coverage, then longest key name, then table name.
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for item in candidates:
        slot = (item["table"], item["column"])
        rank = (-item["_coverage"], -len(item["ref_column"]), item["ref_table"])
        held = best.get(slot)
        if held is None or rank < (-held["_coverage"], -len(held["ref_column"]), held["ref_table"]):
            best[slot] = item
    foreign_keys.extend({k: v for k, v in item.items() if k != "_coverage"} for item in best.values())
    return sorted(foreign_keys, key=lambda item: (item["table"], item["column"], item["ref_table"]))


def _dataset(name: str, table_names: list[str]) -> dict[str, str]:
    return {
        "name": name,
        "source": "Người dùng tải lên",
        "license": "Không rõ (dữ liệu của người dùng)",
        "period_vi": "Không rõ",
        "description_vi": f'Không gian làm việc "{name}" gồm {len(table_names)} bảng: {", ".join(table_names)}',
    }


def _source_record(source: SourceFile, table_names: list[str]) -> dict[str, Any]:
    return {
        "name": _basename(source.original_name),
        "size": source.path.stat().st_size,
        "sha256": hashlib.sha256(source.path.read_bytes()).hexdigest(),
        "tables": table_names,
    }


def _write_yaml(path: Path, value: dict[str, Any]) -> None:
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _key_summary(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        "primary_keys": {name: list(meta.get("primary_key", [])) for name, meta in manifest["tables"].items()},
        "foreign_keys": [
            f"{fk['table']}.({', '.join(fk.get('columns') or [fk['column']])}) -> "
            f"{fk['ref_table']}.({', '.join(fk.get('ref_columns') or [fk['ref_column']])})"
            for fk in manifest["foreign_keys"]
        ],
    }


def refresh_keys(directory: Path) -> dict[str, Any]:
    """Recompute primary and foreign keys of an existing workspace (T29a); descriptions stay untouched.

    Only upload workspaces (a workspace.json of origin "upload") are written; samples are read-only.
    """
    manifest = load_manifest(directory / "manifest.yaml")
    before = _key_summary(manifest)
    metadata_path = directory / "workspace.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.is_file() else None
    con = duckdb.connect(str(directory / "data.duckdb"), read_only=True)
    try:
        _primary_keys(con, manifest["tables"])
        manifest["foreign_keys"] = infer_foreign_keys(con, manifest["tables"])
    finally:
        con.close()
    after = _key_summary(manifest)
    changed = {
        "primary_keys": {
            name: {"before": before["primary_keys"].get(name), "after": keys}
            for name, keys in after["primary_keys"].items() if before["primary_keys"].get(name) != keys
        },
        "foreign_keys_added": [fk for fk in after["foreign_keys"] if fk not in before["foreign_keys"]],
        "foreign_keys_removed": [fk for fk in before["foreign_keys"] if fk not in after["foreign_keys"]],
    }
    written = metadata is not None and metadata.get("origin") == "upload"
    if written:
        _write_yaml(directory / "manifest.yaml", manifest)
        metadata["foreign_keys"] = manifest["foreign_keys"]
        _write_json(metadata_path, metadata)
        validate_workspace(directory)
    return {"written": written, "before": before, "after": after, "changed": changed}


def validate_workspace(directory: Path) -> None:
    catalog = Catalog(directory / "data.duckdb", manifest=load_manifest(directory / "manifest.yaml"))
    try:
        catalog.schema_context()
    finally:
        catalog.close()


def _build_workspace(
    sources: list[SourceFile], directory: Path, workspace_id: str, name: str, limits: ImportLimits
) -> dict[str, Any]:
    directory.mkdir(parents=True, exist_ok=False)
    con = duckdb.connect(str(directory / "data.duckdb"))
    manifest_tables: dict[str, Any] = {}
    workspace_tables: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    try:
        reserved = _reserved(con)
        taken: set[str] = set()
        for index, source in enumerate(sources, 1):
            groups, imported = _import_source(con, source, directory, taken, reserved, limits, index)
            if len(workspace_tables) + len(imported) > limits.max_tables_per_workspace:
                raise WorkspaceImportError(f"Không gian tối đa {limits.max_tables_per_workspace} bảng")
            for group in groups:
                manifest_tables.update(group)
            workspace_tables.extend(imported)
            files.append(_source_record(source, [table["name"] for table in imported]))
        _primary_keys(con, manifest_tables)
        foreign_keys = infer_foreign_keys(con, manifest_tables)
    finally:
        con.close()
    now = datetime.now(UTC).isoformat()
    table_names = [table["name"] for table in workspace_tables]
    manifest = {
        "dataset": _dataset(name, table_names),
        "conventions_vi": [],
        "tables": manifest_tables,
        "foreign_keys": foreign_keys,
    }
    workspace = {
        "id": workspace_id,
        "name": name,
        "origin": "upload",
        "created_at": now,
        "updated_at": now,
        "files": files,
        "tables": workspace_tables,
        "foreign_keys": foreign_keys,
        "edited": {"tables": [], "columns": []},
    }
    _write_yaml(directory / "manifest.yaml", manifest)
    _write_json(directory / "workspace.json", workspace)
    validate_workspace(directory)
    return workspace


def import_workspace(
    sources: list[SourceFile], root: Path, name: str, limits: ImportLimits = _DEFAULT_LIMITS
) -> dict[str, Any]:
    clean_name = validate_sources(sources, name, limits)
    root.mkdir(parents=True, exist_ok=True)
    workspace_id = "ws_" + uuid4().hex[:12]
    temporary = root / f".tmp-{workspace_id}"
    destination = root / workspace_id
    try:
        workspace = _build_workspace(sources, temporary, workspace_id, clean_name, limits)
        os.replace(temporary, destination)
        return workspace
    except WorkspaceImportError:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(temporary, ignore_errors=True)
        raise WorkspaceImportError(f"Không thể tạo không gian làm việc: {str(exc).splitlines()[0][:200]}") from exc


def add_sources(directory: Path, sources: list[SourceFile], limits: ImportLimits) -> tuple[dict[str, Any], set[str]]:
    workspace = json.loads((directory / "workspace.json").read_text(encoding="utf-8"))
    validate_sources(sources, workspace["name"], limits)
    manifest = load_manifest(directory / "manifest.yaml")
    con = duckdb.connect(str(directory / "data.duckdb"))
    old_names = set(manifest["tables"])
    try:
        reserved = _reserved(con)
        taken = set(old_names)
        new_names: set[str] = set()
        for index, source in enumerate(sources, len(taken) + 1):
            groups, imported = _import_source(con, source, directory, taken, reserved, limits, index)
            if len(workspace["tables"]) + len(imported) > limits.max_tables_per_workspace:
                raise WorkspaceImportError(f"Không gian tối đa {limits.max_tables_per_workspace} bảng")
            for group in groups:
                manifest["tables"].update(group)
                new_names.update(group)
            workspace["tables"].extend(imported)
            workspace["files"].append(_source_record(source, [table["name"] for table in imported]))
        _primary_keys(con, manifest["tables"], new_names)
        inferred = infer_foreign_keys(con, manifest["tables"])
    finally:
        con.close()
    old_foreign_keys = list(manifest.get("foreign_keys", []))
    additions = [fk for fk in inferred if fk["table"] in new_names or fk["ref_table"] in new_names]
    manifest["foreign_keys"] = old_foreign_keys + [fk for fk in additions if fk not in old_foreign_keys]
    names = [table["name"] for table in workspace["tables"]]
    manifest["dataset"] = _dataset(workspace["name"], names)
    workspace["foreign_keys"] = manifest["foreign_keys"]
    _write_yaml(directory / "manifest.yaml", manifest)
    _write_json(directory / "workspace.json", workspace)
    return workspace, new_names
