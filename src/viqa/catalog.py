"""Read-only DuckDB catalog: opens the database and builds the SchemaContext."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import duckdb

from viqa.contracts import ColumnInfo, ForeignKey, SchemaContext, TableInfo
from viqa.manifest import manifest_currency
from viqa.profile import profile_schema

# Second safety layer: no file/network access, no extension autoload, settings locked.
READ_ONLY_CONFIG = {
    "enable_external_access": False,
    "autoinstall_known_extensions": False,
    "autoload_known_extensions": False,
    "lock_configuration": True,
}


def _is_temporal(dtype: str) -> bool:
    upper = dtype.upper()
    return upper == "DATE" or upper.startswith("TIMESTAMP")


class Catalog:
    """Owns one read-only connection. Use `cursor()` per query (one cursor per thread)."""

    def __init__(self, db_path: str | Path, manifest: dict[str, Any] | None = None, samples_per_column: int = 3):
        path = Path(db_path)
        if not path.is_file():
            raise FileNotFoundError(f"Không tìm thấy file DuckDB: {path}")
        self.db_path = path
        self.manifest = manifest or {}
        self.samples_per_column = samples_per_column
        self._con = duckdb.connect(str(path), read_only=True, config=dict(READ_ONLY_CONFIG))
        self._schema: SchemaContext | None = None
        self._schema_lock = threading.Lock()

    def cursor(self) -> duckdb.DuckDBPyConnection:
        return self._con.cursor()

    def close(self) -> None:
        self._con.close()

    def table_names(self) -> list[str]:
        cur = self._con.cursor()
        try:
            rows = cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'main' AND table_type IN ('BASE TABLE', 'VIEW') ORDER BY table_name"
            ).fetchall()
        finally:
            cur.close()
        return [r[0] for r in rows]

    def schema_context(self) -> SchemaContext:
        """Built once and cached; the database is read-only so it cannot change underneath."""
        if self._schema is None:
            with self._schema_lock:
                if self._schema is None:
                    self._schema = self._build_schema()
        return self._schema

    def _build_schema(self) -> SchemaContext:
        cur = self._con.cursor()
        try:
            return self._build_schema_with(cur)
        finally:
            cur.close()

    def _build_schema_with(self, cur: duckdb.DuckDBPyConnection) -> SchemaContext:
        meta_tables = self.manifest.get("tables", {})
        tables: list[TableInfo] = []
        for name in self.table_names():
            meta = meta_tables.get(name, {})
            col_meta = meta.get("columns", {})
            columns = []
            for col_name, dtype in cur.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'main' AND table_name = ? ORDER BY ordinal_position", [name]
            ).fetchall():
                is_temporal = _is_temporal(dtype)
                columns.append(ColumnInfo(name=col_name, dtype=dtype,
                                          samples=[] if is_temporal else self._samples(cur, name, col_name),
                                          value_range=(self._value_range(cur, name, col_name, dtype)
                                                       if is_temporal else None),
                                          description_vi=col_meta.get(col_name, "")))
            row_count = cur.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            tables.append(TableInfo(name=name, columns=columns, row_count=row_count,
                                    primary_key=list(meta.get("primary_key", [])),
                                    description_vi=meta.get("description_vi", "")))
        fks = [ForeignKey(**fk) for fk in self.manifest.get("foreign_keys", [])]
        conventions = list(self.manifest.get("conventions_vi", []))
        return profile_schema(cur, SchemaContext(tables=tables, foreign_keys=fks, conventions=conventions,
                                                 currency=self.currency()))

    def currency(self) -> str:
        """T67: the money unit of the data: the manifest key `currency`, else a code in a convention, else ''."""
        return manifest_currency(self.manifest)

    def _value_range(self, cur: duckdb.DuckDBPyConnection, table: str, column: str,
                     dtype: str) -> tuple[str, str] | None:
        """T37b: (MIN, MAX) of a DATE/TIMESTAMP column as ISO strings, one query; None when all NULL."""
        fmt = "%Y-%m-%d" if dtype.upper() == "DATE" else "%Y-%m-%d %H:%M:%S"
        low, high = cur.execute(
            f'SELECT strftime(MIN("{column}"), ?), strftime(MAX("{column}"), ?) FROM "{table}"', [fmt, fmt]
        ).fetchone()
        if low is None or high is None:
            return None
        return low, high

    def _samples(self, cur: duckdb.DuckDBPyConnection, table: str, column: str) -> list[Any]:
        if self.samples_per_column <= 0:
            return []
        rows = cur.execute(
            f'SELECT DISTINCT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL '
            f'ORDER BY 1 LIMIT {int(self.samples_per_column)}'
        ).fetchall()
        return [r[0] for r in rows]
