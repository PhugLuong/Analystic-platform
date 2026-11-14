from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from uuid import uuid4

from viqa.workspaces.importer import SourceFile, WorkspaceImportError, import_workspace, refresh_keys


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m viqa.workspaces")
    commands = parser.add_subparsers(dest="command", required=True)
    import_parser = commands.add_parser("import")
    import_parser.add_argument("--root", type=Path, required=True)
    import_parser.add_argument("--name", required=True)
    import_parser.add_argument("files", nargs="+")
    list_parser = commands.add_parser("list")
    list_parser.add_argument("--root", type=Path, required=True)
    delete_parser = commands.add_parser("delete")
    delete_parser.add_argument("--root", type=Path, required=True)
    delete_parser.add_argument("id")
    rekey = commands.add_parser("rekey")
    rekey.add_argument("directory", type=Path)
    sample = commands.add_parser("import-sample")
    sample.add_argument("--dest", type=Path, required=True)
    sample.add_argument("--name", required=True)
    sample.add_argument("files", nargs="+")
    return parser


def _copy_sources(paths: list[str], incoming: Path) -> list[SourceFile]:
    incoming.mkdir(parents=True, exist_ok=False)
    sources: list[SourceFile] = []
    for index, raw in enumerate(paths):
        source = Path(raw)
        destination = incoming / f"src_{index}{source.suffix.lower()}"
        shutil.copyfile(source, destination)
        sources.append(SourceFile(destination, source.name))
    return sources


def _import(root: Path, name: str, files: list[str]) -> dict[str, object]:
    root.mkdir(parents=True, exist_ok=True)
    incoming = root / f".incoming-{uuid4().hex}"
    try:
        return import_workspace(_copy_sources(files, incoming), root, name)
    finally:
        shutil.rmtree(incoming, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "import":
            print(json.dumps(_import(args.root, args.name, args.files), ensure_ascii=False))
            return 0
        if args.command == "list":
            values = []
            if args.root.is_dir():
                for path in args.root.iterdir():
                    metadata = path / "workspace.json"
                    if re.fullmatch(r"ws_[0-9a-f]{12}", path.name) and metadata.is_file():
                        values.append(json.loads(metadata.read_text(encoding="utf-8")))
            values.sort(key=lambda item: item["created_at"], reverse=True)
            print(json.dumps(values, ensure_ascii=False))
            return 0
        if args.command == "delete":
            if not re.fullmatch(r"ws_[0-9a-f]{12}", args.id) or not (args.root / args.id).is_dir():
                raise WorkspaceImportError("Không tìm thấy không gian làm việc")
            shutil.rmtree(args.root / args.id)
            return 0
        if args.command == "rekey":
            if not (args.directory / "data.duckdb").is_file() or not (args.directory / "manifest.yaml").is_file():
                raise WorkspaceImportError("Không tìm thấy không gian làm việc")
            print(json.dumps(refresh_keys(args.directory)["changed"], ensure_ascii=False, indent=2))
            return 0
        if args.dest.exists():
            print("Thư mục đích đã tồn tại", file=sys.stderr)
            return 2
        staging = args.dest.parent / f".incoming-{uuid4().hex}"
        try:
            workspace = _import(staging, args.name, args.files)
            directory = staging / workspace["id"]
            args.dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(directory), args.dest)
            print(json.dumps(workspace, ensure_ascii=False))
            return 0
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    except (OSError, WorkspaceImportError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
