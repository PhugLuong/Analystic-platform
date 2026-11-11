"""Workspace knowledge files (D17, T26a): a catalog of table/column meanings and a list of business rules.

Catalog: CSV (`,` `;` or tab) or XLSX with the columns `bang, truong, y_nghia, khai_niem` (English
`table, column, description, concept` also accepted). An empty `truong` describes the table itself.
Rules: TXT/MD with one rule per line (bullets, numbering and `#` lines are ignored) or CSV with `quy_tac`.
"""
from __future__ import annotations

import csv
import io
import re
from typing import Any

from openpyxl import load_workbook

from viqa.contracts import SchemaContext
from viqa.knowledge.fields import fold_name

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
MAX_RULE = 300
MAX_DESCRIPTION = 500
CONCEPT = re.compile(r"\s*\(khái niệm: ([^)]*)\)\s*$")

_HEADERS = {
    "bang": "table", "ten_bang": "table", "table": "table", "table_name": "table",
    "truong": "column", "cot": "column", "ten_cot": "column", "column": "column", "field": "column",
    "column_name": "column",
    "y_nghia": "description", "mo_ta": "description", "description": "description", "meaning": "description",
    "khai_niem": "concept", "concept": "concept",
}
_RULE_HEADERS = {"quy_tac", "rule", "rules", "noi_dung"}
_BULLET = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")


class CatalogFileError(ValueError):
    pass


def _suffix(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _check_size(data: bytes) -> None:
    if not data:
        raise CatalogFileError("File rỗng")
    if len(data) > MAX_FILE_BYTES:
        raise CatalogFileError("File tri thức tối đa 2 MB")


def _table(filename: str, data: bytes) -> list[list[str]]:
    _check_size(data)
    suffix = _suffix(filename)
    if suffix in {"csv", "tsv", "txt"}:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise CatalogFileError("File phải mã hóa UTF-8") from exc
        first = text.splitlines()[0] if text.strip() else ""
        delimiter = max(["\t", ";", ","], key=first.count) if first else ","
        return [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
    if suffix == "xlsx":
        try:
            sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
        except Exception as exc:  # noqa: BLE001 - any broken workbook is the user's file problem
            raise CatalogFileError("Không đọc được file Excel") from exc
        rows = sheet.iter_rows(values_only=True)
        return [["" if cell is None else str(cell).strip() for cell in row] for row in rows]
    raise CatalogFileError("Chỉ nhận file CSV, TSV hoặc XLSX")


def read_rows(filename: str, data: bytes) -> list[dict[str, str]]:
    """Rows as `{table, column, description, concept, row}` (row = 1-based line in the file)."""
    table = [row for row in _table(filename, data) if any(row)]
    if not table:
        raise CatalogFileError("File rỗng")
    header = [_HEADERS.get(fold_name(cell), "") for cell in table[0]]
    if "table" not in header or "description" not in header:
        raise CatalogFileError("Thiếu cột bắt buộc: bang và y_nghia (hoặc table và description)")
    if len(table) - 1 > MAX_ROWS:
        raise CatalogFileError(f"Catalog tối đa {MAX_ROWS} dòng")
    rows = []
    for number, values in enumerate(table[1:], start=2):
        item = {"table": "", "column": "", "description": "", "concept": ""}
        for key, value in zip(header, values, strict=False):
            if key and not item[key]:
                item[key] = value
        rows.append({**item, "row": str(number)})
    return rows


def catalog_payload(rows: list[dict[str, str]], schema: SchemaContext) -> tuple[dict[str, Any], int, int, list[dict]]:
    """`update_notes` payload, number of tables and columns described, and skipped rows with a reason."""
    columns = {t.name: {c.name for c in t.columns} for t in schema.tables}
    folded_tables = {fold_name(name): name for name in columns}
    payload: dict[str, Any] = {"tables": {}}
    skipped: list[dict] = []
    tables_done: set[str] = set()
    columns_done: set[str] = set()
    for row in rows:
        number = int(row["row"])
        table = row["table"] if row["table"] in columns else folded_tables.get(fold_name(row["table"]))
        description = re.sub(r"\s+", " ", row["description"]).strip()
        if table is None:
            skipped.append({"row": number, "reason": f"Không có bảng “{row['table']}”"})
            continue
        if not description:
            skipped.append({"row": number, "reason": "Thiếu ý nghĩa"})
            continue
        concept = row["concept"].strip()
        if concept and concept.casefold() not in description.casefold():
            description = f"{description} (khái niệm: {concept})"
        description = description[:MAX_DESCRIPTION]
        if not row["column"]:
            payload["tables"].setdefault(table, {})["description_vi"] = description
            tables_done.add(table)
            continue
        folded_columns = {fold_name(name): name for name in columns[table]}
        column = row["column"] if row["column"] in columns[table] else folded_columns.get(fold_name(row["column"]))
        if column is None:
            skipped.append({"row": number, "reason": f"Bảng {table} không có cột “{row['column']}”"})
            continue
        payload["tables"].setdefault(table, {}).setdefault("columns", {})[column] = description
        columns_done.add(f"{table}.{column}")
    return payload, len(tables_done), len(columns_done), skipped


def rules_from_file(filename: str, data: bytes) -> list[str]:
    """Distinct rules in file order; lines longer than the rule limit raise an error."""
    _check_size(data)
    suffix = _suffix(filename)
    if suffix == "csv":
        table = [row for row in _table(filename, data) if any(row)]
        header = [fold_name(cell) for cell in table[0]] if table else []
        index = next((i for i, name in enumerate(header) if name in _RULE_HEADERS), None)
        if index is None:
            raise CatalogFileError("File CSV quy tắc cần cột quy_tac")
        lines = [row[index] if index < len(row) else "" for row in table[1:]]
    elif suffix in {"txt", "md"}:
        try:
            lines = data.decode("utf-8-sig").splitlines()
        except UnicodeDecodeError as exc:
            raise CatalogFileError("File phải mã hóa UTF-8") from exc
    else:
        raise CatalogFileError("Quy tắc nhận file TXT, MD hoặc CSV")
    rules: list[str] = []
    for line in lines:
        text = _BULLET.sub("", line).strip()
        if not text or text.startswith("#"):
            continue
        if len(text) > MAX_RULE:
            raise CatalogFileError(f"Mỗi quy tắc tối đa {MAX_RULE} ký tự")
        if text not in rules:
            rules.append(text)
    return rules


def split_concept(description: str) -> tuple[str, str]:
    match = CONCEPT.search(description)
    return (description[: match.start()].strip(), match.group(1).strip()) if match else (description, "")


def catalog_csv(schema: SchemaContext) -> bytes:
    """Current catalog as an editable CSV (UTF-8 with BOM so Excel shows Vietnamese correctly)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["bang", "truong", "kieu", "y_nghia", "khai_niem"])
    for table in schema.tables:
        writer.writerow([table.name, "", "", *split_concept(table.description_vi)])
        for column in table.columns:
            writer.writerow([table.name, column.name, column.dtype, *split_concept(column.description_vi)])
    return buffer.getvalue().encode("utf-8-sig")
