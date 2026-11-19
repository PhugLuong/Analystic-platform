from __future__ import annotations

import csv
import math
import re
import tempfile
import unicodedata
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

HEADER_SCAN_ROWS = 20  # T34: the header row is looked for among the first rows only
CSV_SCAN_ROWS = 30
HEADER_MIN_RATIO = 0.6
_TOTAL_LABELS = {
    "tong cong", "tong", "cong", "total", "grand total", "tong so", "tong tien", "tong doanh thu", "tong so luong",
}
_TAIL_BYTES = 8192
_TAIL_KEEP = 50

VN_NOTE = " (đọc theo định dạng số Việt Nam)"
_CURRENCY_SQL = r"(?i)\s*(đ|₫|vnđ|vnd)$"
_VN_NUMBER_SQL = r"-?\d{1,3}(\.\d{3})*(,\d+)?|-?\d+(,\d+)?"
_THOUSANDS_SQL = r"-?\d{1,3}(,\d{3})+|-?\d+"  # T55f: comma as a thousands separator ("1,234,567", "17,317")
_THREE_DIGITS_SQL = r"-?\d+,\d{3}"  # one comma followed by exactly three digits
_NUMBER_LIKE = re.compile(r"^-?[\d.,]*\d[\d.,]*$")
_CURRENCY = re.compile(_CURRENCY_SQL)
_DATE_LIKE = re.compile(r"^\d{1,4}[/\-.]\d{1,2}[/\-.]\d{1,4}([ T]\d{1,2}:\d{2}(:\d{2})?.*)?$")
_DATE_SQL = r"\d{1,2}/\d{1,2}/\d{4}( \d{1,2}:\d{2}(:\d{2})?)?"
_NOT_NUMERIC = ("DATE", "TIMESTAMP", "TIME", "BOOLEAN")
_BIGINT_MAX_DIGITS = 18
_STRIDE = 13  # statistics collected per column in plan_columns


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _filled(row: list[Any]) -> int:
    return sum(1 for value in row if _text(value))


def _is_text_cell(value: Any) -> bool:
    """True for a non-empty string that is neither a number nor a date (raw CSV text or a typed Excel cell)."""
    if not isinstance(value, str):
        return False
    text = _CURRENCY.sub("", value.strip()).strip()
    return bool(text) and not _NUMBER_LIKE.match(text) and not _DATE_LIKE.match(text)


def find_header_index(rows: list[list[Any]]) -> int | None:
    """First of the leading rows that looks like a header: enough filled cells, all of them plain text."""
    head = rows[:HEADER_SCAN_ROWS]
    widest = max((_filled(row) for row in head), default=0)
    needed = max(2, math.ceil(HEADER_MIN_RATIO * widest))
    for index, row in enumerate(head):
        cells = [value for value in row if _text(value)]
        if len(cells) >= needed and all(_is_text_cell(value) for value in cells):
            return index
    return None


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower().replace("đ", "d"))
    return "".join(char for char in text if not unicodedata.combining(char))


def is_total_row(row: list[Any], header_width: int) -> bool:
    cells = [_text(value) for value in row if _text(value)]
    if not cells or len(cells) >= header_width:
        return False
    label = _fold(cells[0]).strip().rstrip(":").strip()
    return label in _TOTAL_LABELS or label.startswith("tong cong")


def trim_rows(rows: list[list[Any]]) -> tuple[list[list[Any]], int, int]:
    """Drop rows above the header and total rows at the end (Excel path). Returns rows, dropped_top, dropped_total."""
    header = find_header_index(rows)
    if header is None:
        return rows, 0, 0
    width = _filled(rows[header])
    end = len(rows)
    while end > header + 1 and is_total_row(rows[end - 1], width):
        end -= 1
    return rows[header:end], sum(1 for row in rows[:header] if _filled(row)), len(rows) - end


@dataclass
class CsvPlan:
    path: Path
    skip: int = 0
    top: int = 0
    bottom: int = 0
    temp_dir: tempfile.TemporaryDirectory[str] | None = None

    def close(self) -> None:
        if self.temp_dir is not None:
            self.temp_dir.cleanup()
            self.temp_dir = None


def _delimiter(path: Path, suffix: str) -> str:
    if suffix == ".tsv":
        return "\t"
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        lines = [line for _, line in zip(range(CSV_SCAN_ROWS), stream, strict=False)]
    best, best_width = ",", 0
    for candidate in (",", ";", "\t", "|"):
        width = max((len(row) for row in csv.reader(lines, delimiter=candidate)), default=0)
        if width > best_width:
            best, best_width = candidate, width
    return best


def _last_line_is_total(path: Path, delimiter: str, width: int) -> bool:
    size = path.stat().st_size
    with path.open("rb") as stream:
        stream.seek(max(0, size - _TAIL_BYTES))
        tail = stream.read().decode("utf-8", errors="ignore")
    lines = [line for line in tail.splitlines() if line.strip()]
    if not lines:
        return False
    rows = list(csv.reader([lines[-1]], delimiter=delimiter))
    return bool(rows) and is_total_row(rows[0], width)


def plan_csv(path: Path, suffix: str) -> CsvPlan:
    """Find extra title rows (-> skip=N for read_csv) and trailing total rows (-> trimmed temp copy)."""
    plan = CsvPlan(path)
    try:
        delimiter = _delimiter(path, suffix)
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            head = [row for _, row in zip(range(CSV_SCAN_ROWS), csv.reader(stream, delimiter=delimiter), strict=False)]
    except (OSError, UnicodeDecodeError, csv.Error):
        return plan
    header = find_header_index(head)
    if header is None:
        return plan
    plan.skip = header
    plan.top = sum(1 for row in head[:header] if _filled(row))
    width = _filled(head[header])
    if not _last_line_is_total(path, delimiter, width):
        return plan
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=delimiter)
        for _ in range(header):
            next(reader, None)
        count = 0
        last: deque[list[str]] = deque(maxlen=_TAIL_KEEP)
        for row in reader:
            if row:
                count += 1
                last.append(row)
    dropped = 0
    while dropped < len(last) - 1 and is_total_row(last[len(last) - 1 - dropped], width):
        dropped += 1
    if not dropped:
        return plan
    plan.temp_dir = tempfile.TemporaryDirectory(prefix="viqa-csv-")
    trimmed = Path(plan.temp_dir.name) / f"trimmed{suffix}"
    with (
        path.open("r", encoding="utf-8-sig", newline="") as source,
        trimmed.open("w", encoding="utf-8", newline="") as out,
    ):
        reader = csv.reader(source, delimiter=delimiter)
        writer = csv.writer(out, delimiter=delimiter)
        for _ in range(header):
            next(reader, None)
        written = 0
        for row in reader:
            if row and written < count - dropped:
                writer.writerow(row)
                written += 1
    plan.path, plan.skip, plan.bottom = trimmed, 0, dropped
    return plan


DMY_NOTE = " (ngày đọc từ chữ theo định dạng ngày/tháng/năm)"
MDY_NOTE = " (ngày đọc từ chữ theo định dạng tháng/ngày/năm)"


@dataclass(frozen=True)
class ColumnFix:
    kind: str  # "bigint", "double" (Vietnamese numbers) or "date" / "timestamp" (dd/mm/yyyy or mm/dd/yyyy text)
    parsed_sql: str
    date_order: str = ""  # "dmy" or "mdy" for date / timestamp columns

    @property
    def vietnamese_number(self) -> bool:
        return self.kind in {"bigint", "double"}

    @property
    def note(self) -> str:
        """The unit/format note added to the column's meaning."""
        if self.vietnamese_number:
            return VN_NOTE
        return {"dmy": DMY_NOTE, "mdy": MDY_NOTE}.get(self.date_order, "")


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _strptime_sql(text: str, order: str = "dmy") -> str:
    first, second = ("%d", "%m") if order == "dmy" else ("%m", "%d")
    base = f"{first}/{second}/%Y"
    return (
        f"coalesce(try_strptime({text}, '{base} %H:%M:%S'), try_strptime({text}, '{base} %H:%M'), "
        f"try_strptime({text}, '{base}'))"
    )


def plan_columns(
    con: duckdb.DuckDBPyConnection, varchar_reader: str, described: list[tuple[Any, ...]]
) -> dict[str, ColumnFix]:
    """Columns whose raw text is Vietnamese-formatted numbers or dd/mm/yyyy dates, decided from all_varchar text."""
    eligible = [(index, str(row[0]), str(row[1]).upper()) for index, row in enumerate(described)]
    inner: list[str] = []
    outer: list[str] = []
    for index, name, _dtype in eligible:
        raw = _q(name)
        text, num = f"t{index}", f"s{index}"
        inner.append(f"NULLIF(trim({raw}), '') AS {text}")
        inner.append(f"NULLIF(trim(regexp_replace(trim({raw}), '{_CURRENCY_SQL}', '')), '') AS {num}")
        outer.append(f"count({text}), count(*) FILTER (WHERE regexp_full_match({num}, '{_VN_NUMBER_SQL}'))")
        outer.append(f"count(*) FILTER (WHERE {num} ~ '[.,]' OR {num} <> {text})")
        outer.append(f"count(*) FILTER (WHERE {num} LIKE '%,%')")
        outer.append(f"coalesce(max(length(regexp_replace({num}, '[-.,]', '', 'g'))), 0)")
        outer.append(f"count(*) FILTER (WHERE regexp_full_match({text}, '{_DATE_SQL}'))")
        outer.append(f"count({_strptime_sql(text)})")
        outer.append(f"count(*) FILTER (WHERE {text} LIKE '% %')")
        outer.append(f"count(*) FILTER (WHERE length({num}) - length(replace({num}, ',', '')) >= 2)")
        outer.append(f"count(*) FILTER (WHERE regexp_full_match({num}, '{_THREE_DIGITS_SQL}'))")
        outer.append(f"count(*) FILTER (WHERE {num} LIKE '%.%')")
        outer.append(f"count(*) FILTER (WHERE regexp_full_match({num}, '{_THOUSANDS_SQL}'))")
        outer.append(f"count({_strptime_sql(text, 'mdy')})")
    if not eligible:
        return {}
    stats = con.execute(f"SELECT {', '.join(outer)} FROM (SELECT {', '.join(inner)} FROM {varchar_reader})").fetchone()
    fixes: dict[str, ColumnFix] = {}
    for position, (_, name, dtype) in enumerate(eligible):
        (filled, matched, marked, commas, digits, date_like, parsed, timed,
         multi, three, dots, matched_th, parsed_mdy) = stats[position * _STRIDE:position * _STRIDE + _STRIDE]
        if not filled:
            continue
        raw = _q(name)
        stripped = f"NULLIF(trim(regexp_replace(trim({raw}), '{_CURRENCY_SQL}', '')), '')"
        thousands = commas > 0 and (multi > 0 or (three == commas and dots == 0))  # T55f
        if not dtype.startswith(_NOT_NUMERIC) and thousands and matched_th == filled and digits <= _BIGINT_MAX_DIGITS:
            fixes[name] = ColumnFix("bigint", f"CAST(replace({stripped}, ',', '') AS BIGINT)")
        elif not dtype.startswith(_NOT_NUMERIC) and not thousands and matched == filled and marked > 0:
            kind = "double" if commas or digits > _BIGINT_MAX_DIGITS else "bigint"
            target = "DOUBLE" if kind == "double" else "BIGINT"
            fixes[name] = ColumnFix(kind, f"CAST(replace(replace({stripped}, '.', ''), ',', '.') AS {target})")
        elif dtype == "VARCHAR" and date_like == filled and filled in (parsed, parsed_mdy):
            # T57b: a format that reads every value wins; when both do (all day and month <= 12) keep day-first.
            order = "dmy" if parsed == filled else "mdy"
            plain = f"NULLIF(trim({raw}), '')"
            target = "TIMESTAMP" if timed else "DATE"
            fixes[name] = ColumnFix("timestamp" if timed else "date",
                                    f"CAST({_strptime_sql(plain, order)} AS {target})", order)
        elif dtype.startswith(("DATE", "TIMESTAMP")) and date_like == filled and filled not in (parsed, parsed_mdy):
            # T57b: the sniffer typed the column as a date but the text mixes day-first and month-first values
            # (no single format reads them all): keep the text rather than fail the import or guess.
            fixes[name] = ColumnFix("text", f"NULLIF(trim({raw}), '')")
    return fixes
