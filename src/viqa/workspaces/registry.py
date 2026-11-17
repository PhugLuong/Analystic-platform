from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import uuid4

import duckdb

from viqa.catalog import Catalog
from viqa.manifest import load_manifest
from viqa.workspaces.importer import (
    ImportLimits,
    SourceFile,
    WorkspaceImportError,
    _dataset,
    _write_json,
    _write_yaml,
    add_sources,
    import_workspace,
    validate_workspace,
)
from viqa.workspaces.infer import InferredNotes, apply_selection
from viqa.workspaces.relations import validate as validate_relations

_UPLOAD_ID = re.compile(r"^ws_[0-9a-f]{12}$")
_SAMPLE_ID = re.compile(r"^[a-z][a-z0-9_]{1,30}$")


@dataclass(frozen=True)
class SampleSpec:
    id: str
    db_path: Path
    manifest_path: Path
    display_name: str | None = None


class WorkspaceRegistry:
    BUILTIN_ID = "olist"
    # Shown in the UI only; the Olist manifest stays untouched so benchmark hashes do not change.
    BUILTIN_DISPLAY_NAME = "Olist — thương mại điện tử Brazil"

    def __init__(
        self,
        root: Path,
        builtin: Catalog,
        *,
        samples: list[SampleSpec] | tuple[SampleSpec, ...] = (),
        limits: ImportLimits,
        max_workspaces: int = 20,
    ):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.builtin = builtin
        self.limits = limits
        self.max_workspaces = max_workspaces
        self._lock = Lock()
        self._catalogs: dict[str, Catalog] = {}
        self._samples: dict[str, SampleSpec] = {}
        for sample in samples:
            if not _SAMPLE_ID.fullmatch(sample.id) or sample.id == self.BUILTIN_ID or sample.id in self._samples:
                raise ValueError(f"Mẫu không hợp lệ: {sample.id}")
            if not sample.db_path.is_file() or not sample.manifest_path.is_file():
                raise ValueError(f"Thiếu file của mẫu: {sample.id}")
            load_manifest(sample.manifest_path)
            self._samples[sample.id] = sample
        self._recover()

    def _recover(self) -> None:
        for path in list(self.root.iterdir()):
            if path.is_dir() and (path.name.startswith(".tmp-") or path.name.startswith(".incoming-")):
                shutil.rmtree(path, ignore_errors=True)
        grouped: dict[str, list[Path]] = {}
        for path in self.root.glob(".old-ws_*-*"):
            match = re.match(r"^\.old-(ws_[0-9a-f]{12})-", path.name)
            if path.is_dir() and match:
                grouped.setdefault(match.group(1), []).append(path)
        for workspace_id, paths in grouped.items():
            paths.sort(key=lambda item: item.stat().st_mtime, reverse=True)
            destination = self.root / workspace_id
            if not destination.exists():
                os.replace(paths[0], destination)
                paths = paths[1:]
            for path in paths:
                shutil.rmtree(path, ignore_errors=True)

    def _valid_upload_dir(self, path: Path) -> bool:
        return (
            path.is_dir()
            and _UPLOAD_ID.fullmatch(path.name) is not None
            and all((path / name).is_file() for name in ("data.duckdb", "manifest.yaml", "workspace.json"))
        )

    def _upload_ids(self) -> list[str]:
        return [path.name for path in self.root.iterdir() if self._valid_upload_dir(path)]

    def _read_upload(self, workspace_id: str) -> dict[str, Any]:
        if not _UPLOAD_ID.fullmatch(workspace_id):
            raise KeyError(workspace_id)
        directory = self.root / workspace_id
        if not self._valid_upload_dir(directory):
            raise KeyError(workspace_id)
        try:
            return json.loads((directory / "workspace.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise KeyError(workspace_id) from exc

    def is_sample(self, workspace_id: str) -> bool:
        """Sample workspaces are read-only and shared by every user (T14a)."""
        return workspace_id == self.BUILTIN_ID or workspace_id in self._samples

    def _assert_mutable(self, workspace_id: str) -> None:
        if self.is_sample(workspace_id):
            raise PermissionError(workspace_id)

    def _display_name(self, workspace_id: str, name: str) -> str:
        if workspace_id == self.BUILTIN_ID:
            return self.BUILTIN_DISPLAY_NAME
        sample = self._samples.get(workspace_id)
        return sample.display_name if sample is not None and sample.display_name else name

    def _sample_summary(self, workspace_id: str, catalog: Catalog) -> dict[str, Any]:
        context = catalog.schema_context()
        dataset = catalog.manifest.get("dataset", {})
        name = dataset.get("name", "Olist") if isinstance(dataset, dict) else "Olist"
        return {
            "id": workspace_id,
            "name": name,
            "display_name": self._display_name(workspace_id, name),
            "origin": "sample",
            "readonly": True,
            "table_count": len(context.tables),
            "row_count": sum(table.row_count for table in context.tables),
            "created_at": None,
            "has_conventions": bool(context.conventions),
        }

    @staticmethod
    def _upload_summary(workspace: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": workspace["id"],
            "name": workspace["name"],
            "display_name": workspace["name"],
            "origin": "upload",
            "readonly": False,
            "table_count": len(workspace["tables"]),
            "row_count": sum(int(table["row_count"]) for table in workspace["tables"]),
            "created_at": workspace["created_at"],
            "has_conventions": False,
        }

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            values = [self._sample_summary(self.BUILTIN_ID, self.builtin)]
            for workspace_id in self._samples:
                values.append(self._sample_summary(workspace_id, self._sample_catalog(workspace_id)))
            uploads = [self._read_upload(workspace_id) for workspace_id in self._upload_ids()]
            uploads.sort(key=lambda item: item["created_at"], reverse=True)
            for workspace in uploads:
                summary = self._upload_summary(workspace)
                manifest = load_manifest(self.root / workspace["id"] / "manifest.yaml")
                summary["has_conventions"] = bool(manifest.get("conventions_vi"))
                values.append(summary)
            return values

    def get(self, workspace_id: str) -> dict[str, Any]:
        with self._lock:
            if workspace_id == self.BUILTIN_ID or workspace_id in self._samples:
                catalog = self.builtin if workspace_id == self.BUILTIN_ID else self._sample_catalog(workspace_id)
                summary = self._sample_summary(workspace_id, catalog)
                return {key: summary[key] for key in ("id", "name", "display_name", "origin")}
            workspace = self._read_upload(workspace_id)
            return {**workspace, "display_name": workspace["name"]}

    def _sample_catalog(self, workspace_id: str) -> Catalog:
        if workspace_id not in self._catalogs:
            spec = self._samples[workspace_id]
            self._catalogs[workspace_id] = Catalog(spec.db_path, manifest=load_manifest(spec.manifest_path))
        return self._catalogs[workspace_id]

    def catalog(self, workspace_id: str) -> Catalog:
        with self._lock:
            if workspace_id == self.BUILTIN_ID:
                return self.builtin
            if workspace_id in self._samples:
                return self._sample_catalog(workspace_id)
            workspace = self._read_upload(workspace_id)
            if workspace_id not in self._catalogs:
                directory = self.root / workspace["id"]
                self._catalogs[workspace_id] = Catalog(
                    directory / "data.duckdb", manifest=load_manifest(directory / "manifest.yaml")
                )
            return self._catalogs[workspace_id]

    def create(self, sources: list[SourceFile], name: str) -> dict[str, Any]:
        with self._lock:
            count = len(self._upload_ids())
            if count >= self.max_workspaces:
                raise WorkspaceImportError(f"Đã đạt **tối đa {self.max_workspaces} không gian** làm việc")
            return import_workspace(sources, self.root, name, self.limits)

    def _close_cached(self, workspace_id: str) -> None:
        catalog = self._catalogs.pop(workspace_id, None)
        if catalog is not None:
            catalog.close()

    def _edit(self, workspace_id: str, change: Callable[[Path], dict[str, Any]]) -> dict[str, Any]:
        self._assert_mutable(workspace_id)
        self._read_upload(workspace_id)
        self._close_cached(workspace_id)
        current = self.root / workspace_id
        token = uuid4().hex[:8]
        temporary = self.root / f".tmp-{workspace_id}-{token}"
        old = self.root / f".old-{workspace_id}-{token}"
        try:
            shutil.copytree(current, temporary)
            workspace = change(temporary)
            workspace["updated_at"] = datetime.now(UTC).isoformat()
            _write_json(temporary / "workspace.json", workspace)
            validate_workspace(temporary)
            os.replace(current, old)
            try:
                os.replace(temporary, current)
            except Exception:
                os.replace(old, current)
                raise
            shutil.rmtree(old)
            return workspace
        except Exception:
            shutil.rmtree(temporary, ignore_errors=True)
            if old.exists() and not current.exists():
                os.replace(old, current)
            elif old.exists():
                shutil.rmtree(old, ignore_errors=True)
            raise

    def set_relations(self, workspace_id: str, relations: list[dict[str, Any]]) -> dict[str, Any]:
        """T45a: replace the manifest foreign keys (and the workspace.json copy) after validating them."""
        with self._lock:
            def change(directory: Path) -> dict[str, Any]:
                workspace = json.loads((directory / "workspace.json").read_text(encoding="utf-8"))
                manifest = load_manifest(directory / "manifest.yaml")
                con = duckdb.connect(str(directory / "data.duckdb"), read_only=True)
                try:
                    foreign_keys = validate_relations(con, manifest, relations)
                finally:
                    con.close()
                manifest["foreign_keys"] = foreign_keys
                workspace["foreign_keys"] = foreign_keys
                _write_yaml(directory / "manifest.yaml", manifest)
                return workspace

            return self._edit(workspace_id, change)

    LAYOUT_FILE = "model_layout.json"

    def _layout_path(self, workspace_id: str) -> Path:
        if workspace_id == self.BUILTIN_ID or workspace_id in self._samples:
            return self.root / ".layouts" / f"{workspace_id}.json"
        self._read_upload(workspace_id)
        return self.root / workspace_id / self.LAYOUT_FILE

    def model_layout(self, workspace_id: str) -> dict[str, dict[str, float]]:
        """T45a: saved table positions of the Model View, limited to tables that still exist."""
        names = set(self.catalog(workspace_id).table_names())
        with self._lock:
            path = self._layout_path(workspace_id)
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))["positions"]
            except (OSError, ValueError, KeyError, TypeError):
                return {}
            if not isinstance(saved, dict):
                return {}
            return {name: value for name, value in saved.items() if name in names and isinstance(value, dict)}

    def save_model_layout(
        self, workspace_id: str, positions: dict[str, dict[str, float]]
    ) -> dict[str, dict[str, float]]:
        """Display option only, so samples may save it too; PermissionError when the folder is not writable."""
        names = set(self.catalog(workspace_id).table_names())
        kept = {name: {"x": float(value["x"]), "y": float(value["y"])} for name, value in positions.items()
                if name in names}
        with self._lock:
            path = self._layout_path(workspace_id)
            temporary = path.with_suffix(".json.tmp")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary.write_text(json.dumps({"positions": kept}, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(temporary, path)
            except OSError as exc:
                raise PermissionError(workspace_id) from exc
        return kept

    def rename(self, workspace_id: str, name: str) -> dict[str, Any]:
        with self._lock:
            value = name.strip()
            if not 1 <= len(value) <= 80:
                raise WorkspaceImportError("**Tên không gian làm việc** phải từ 1 đến 80 ký tự")

            def change(directory: Path) -> dict[str, Any]:
                workspace = json.loads((directory / "workspace.json").read_text(encoding="utf-8"))
                manifest = load_manifest(directory / "manifest.yaml")
                workspace["name"] = value
                manifest["dataset"] = _dataset(value, [table["name"] for table in workspace["tables"]])
                _write_yaml(directory / "manifest.yaml", manifest)
                return workspace

            return self._edit(workspace_id, change)

    def add_tables(self, workspace_id: str, sources: list[SourceFile]) -> dict[str, Any]:
        with self._lock:
            return self._edit(workspace_id, lambda directory: add_sources(directory, sources, self.limits)[0])

    def drop_table(self, workspace_id: str, table: str) -> dict[str, Any]:
        with self._lock:
            def change(directory: Path) -> dict[str, Any]:
                workspace = json.loads((directory / "workspace.json").read_text(encoding="utf-8"))
                names = [item["name"] for item in workspace["tables"]]
                if table not in names:
                    raise KeyError(table)
                if len(names) == 1:
                    raise WorkspaceImportError("Không gian phải **còn ít nhất 1 bảng**")
                con = duckdb.connect(str(directory / "data.duckdb"))
                try:
                    con.execute(f'DROP TABLE "{table.replace(chr(34), chr(34) * 2)}"')
                finally:
                    con.close()
                manifest = load_manifest(directory / "manifest.yaml")
                del manifest["tables"][table]
                foreign_keys = [
                    fk for fk in manifest["foreign_keys"] if fk["table"] != table and fk["ref_table"] != table
                ]
                manifest["foreign_keys"] = foreign_keys
                workspace["tables"] = [item for item in workspace["tables"] if item["name"] != table]
                for file in workspace["files"]:
                    file["tables"] = [name for name in file["tables"] if name != table]
                workspace["foreign_keys"] = foreign_keys
                workspace["edited"]["tables"] = [name for name in workspace["edited"]["tables"] if name != table]
                workspace["edited"]["columns"] = [
                    name for name in workspace["edited"]["columns"] if not name.startswith(f"{table}.")
                ]
                sources = workspace.get("note_sources", {"tables": {}, "columns": {}})
                sources["tables"].pop(table, None)
                sources["columns"] = {k: v for k, v in sources["columns"].items() if not k.startswith(f"{table}.")}
                manifest["dataset"] = _dataset(workspace["name"], [item["name"] for item in workspace["tables"]])
                _write_yaml(directory / "manifest.yaml", manifest)
                return workspace

            return self._edit(workspace_id, change)

    @staticmethod
    def _note(value: Any) -> str:
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 500:
            raise WorkspaceImportError("Mô tả phải từ 1 đến 500 ký tự")
        return value.strip()

    def update_notes(self, workspace_id: str, notes: dict[str, Any], source: str = "workspace") -> dict[str, Any]:
        """Write table/column meanings and rules. `source` records who wrote each meaning (D17):
        `workspace` (typed or uploaded by the user) or `ai` (an accepted proposal)."""
        with self._lock:
            def change(directory: Path) -> dict[str, Any]:
                workspace = json.loads((directory / "workspace.json").read_text(encoding="utf-8"))
                manifest = load_manifest(directory / "manifest.yaml")
                sources = workspace.setdefault("note_sources", {"tables": {}, "columns": {}})
                for table, updates in notes.get("tables", {}).items():
                    if table not in manifest["tables"]:
                        raise KeyError(table)
                    if "description_vi" in updates:
                        manifest["tables"][table]["description_vi"] = self._note(updates["description_vi"])
                        if table not in workspace["edited"]["tables"]:
                            workspace["edited"]["tables"].append(table)
                        sources["tables"][table] = source
                    for column, description in updates.get("columns", {}).items():
                        if column not in manifest["tables"][table]["columns"]:
                            raise KeyError(f"{table}.{column}")
                        manifest["tables"][table]["columns"][column] = self._note(description)
                        key = f"{table}.{column}"
                        if key not in workspace["edited"]["columns"]:
                            workspace["edited"]["columns"].append(key)
                        sources["columns"][key] = source
                if "conventions_vi" in notes:
                    conventions = notes["conventions_vi"]
                    if not isinstance(conventions, list) or len(conventions) > 30:
                        raise WorkspaceImportError("Quy tắc tối đa 30 mục")
                    cleaned = []
                    for convention in conventions:
                        if not isinstance(convention, str) or not 1 <= len(convention.strip()) <= 300:
                            raise WorkspaceImportError("Mỗi quy tắc phải từ 1 đến 300 ký tự")
                        cleaned.append(convention.strip())
                    manifest["conventions_vi"] = cleaned
                _write_yaml(directory / "manifest.yaml", manifest)
                return workspace

            return self._edit(workspace_id, change)

    # ---- tier B proposals (T22) --------------------------------------------------------
    PROPOSALS_FILE = "proposals.json"

    def save_proposals(self, workspace_id: str, proposals: dict[str, Any]) -> dict[str, Any]:
        """Store (replace) the pending inference proposals of an uploaded workspace."""
        with self._lock:
            self._assert_mutable(workspace_id)
            self._read_upload(workspace_id)
            path = self.root / workspace_id / self.PROPOSALS_FILE
            temporary = path.with_suffix(".json.tmp")
            _write_json(temporary, proposals)
            os.replace(temporary, path)
            return proposals

    def proposals(self, workspace_id: str) -> dict[str, Any]:
        """Pending proposals; KeyError when the workspace or its proposals do not exist."""
        with self._lock:
            self._read_upload(workspace_id)
            path = self.root / workspace_id / self.PROPOSALS_FILE
            if not path.is_file():
                raise KeyError(f"{workspace_id}/proposals")
            return json.loads(path.read_text(encoding="utf-8"))

    def discard_proposals(self, workspace_id: str) -> None:
        with self._lock:
            self._assert_mutable(workspace_id)
            self._read_upload(workspace_id)
            path = self.root / workspace_id / self.PROPOSALS_FILE
            if not path.is_file():
                raise KeyError(f"{workspace_id}/proposals")
            path.unlink()

    def apply_proposals(self, workspace_id: str, accept: dict[str, Any]) -> dict[str, Any]:
        """Write the accepted proposals into the manifest, then drop the pending file.

        Accepted rules are appended to the existing rules (never replace what the user wrote).
        """
        notes = InferredNotes.model_validate(self.proposals(workspace_id))
        payload = apply_selection(notes, accept)
        if "conventions_vi" in payload:
            manifest = load_manifest(self.root / workspace_id / "manifest.yaml")
            existing = list(manifest.get("conventions_vi") or [])
            payload["conventions_vi"] = existing + [text for text in payload["conventions_vi"] if text not in existing]
        workspace = self.update_notes(workspace_id, payload, source="ai")
        with self._lock:
            (self.root / workspace_id / self.PROPOSALS_FILE).unlink(missing_ok=True)
        return workspace

    def delete(self, workspace_id: str) -> None:
        with self._lock:
            self._assert_mutable(workspace_id)
            self._read_upload(workspace_id)
            self._close_cached(workspace_id)
            shutil.rmtree(self.root / workspace_id)

    def close(self) -> None:
        with self._lock:
            for catalog in self._catalogs.values():
                catalog.close()
            self._catalogs.clear()
