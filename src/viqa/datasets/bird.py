"""Build the BIRD test databases (task T03b) through the same path a user upload takes.

Each BIRD SQLite database is exported table by table to CSV and imported with
`viqa.workspaces.import_workspace`, so names, types, primary and foreign keys are inferred exactly as for
an uploaded file (no hand-written conventions). The resulting DuckDB file goes to `<out>/<db>.duckdb` and
its inferred manifest is compared with the committed `bench/bird/<db>/manifest.yaml`.

Usage: python -m viqa.datasets.bird --src <dir with <db>/<db>.sqlite> --out data/bird [--db superstore ...]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

import yaml

from viqa.workspaces import ImportLimits, SourceFile, import_workspace

# SHA-256 of the SQLite files of the BIRD train split (mirror: huggingface.co/datasets/prem-research/birdbench).
SOURCE_SHA256 = {
    "superstore": "6090a5d5214c49b4eb41ab793e87c370bf54973febe6a017d569c6d0c245ab77",
    "car_retails": "a5c434b67cd62c8e35721dfb462405b8750fee684e9d005f79bcc23bacdb1bf5",
    "regional_sales": "9820888505c30dfd913738265ddb9150bf1c33a93e1b236313964ada98423a0c",
    "retail_world": "90ac33a038f95e9f2fae7ed4782b3bbe5e65ee94b7df5422915a745419f77d33",
}
BENCH_DIR = Path(__file__).resolve().parents[3] / "bench" / "bird"
LIMITS = ImportLimits()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def export_csv(sqlite_path: Path, target: Path) -> list[Path]:
    """One CSV per user table, header row first, tables in name order (same order as a sorted upload)."""
    target.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    con = sqlite3.connect(sqlite_path)
    try:
        tables = [row[0] for row in con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        for table in tables:
            cursor = con.execute(f'SELECT * FROM "{table}"')
            path = target / f"{table}.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow([column[0] for column in cursor.description])
                writer.writerows(cursor)
            files.append(path)
    finally:
        con.close()
    return files


def build(db: str, sqlite_path: Path, out_dir: Path, *, check_hash: bool = True) -> tuple[Path, dict]:
    if check_hash and _sha256(sqlite_path) != SOURCE_SHA256[db]:
        raise ValueError(f"{sqlite_path}: SHA-256 không khớp bản BIRD đã dùng cho T03b")
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"bird-{db}-") as work:
        files = export_csv(sqlite_path, Path(work) / "csv")
        workspace = import_workspace([SourceFile(path, path.name) for path in files], Path(work) / "root",
                                     f"BIRD {db}", LIMITS)
        directory = Path(work) / "root" / workspace["id"]
        target = out_dir / f"{db}.duckdb"
        shutil.copyfile(directory / "data.duckdb", target)
        manifest = yaml.safe_load((directory / "manifest.yaml").read_text(encoding="utf-8"))
    return target, manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dựng CSDL BIRD (T03b) qua đường tải lên")
    parser.add_argument("--src", type=Path, required=True, help="thư mục chứa <db>/<db>.sqlite")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--db", nargs="*", default=sorted(SOURCE_SHA256))
    args = parser.parse_args(argv)
    status = 0
    for db in args.db:
        target, manifest = build(db, args.src / db / f"{db}.sqlite", args.out)
        committed_path = BENCH_DIR / db / "manifest.yaml"
        committed = yaml.safe_load(committed_path.read_text(encoding="utf-8")) if committed_path.is_file() else None
        same = committed == manifest
        print(f"{db}: {target} · manifest {'khớp' if same else 'KHÁC'} {committed_path}")
        status |= 0 if same else 1
    return status


if __name__ == "__main__":
    sys.exit(main())
