from __future__ import annotations

import json
import shutil
import sys
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path as FilePath
from typing import Annotated, Any, Literal
from uuid import uuid4

import yaml
from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Path, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from viqa.api.devfake import ScriptedLLM
from viqa.api.models import ModelRegistry
from viqa.api.serialize import column_kind, computed_columns, jsonable
from viqa.api.store import SessionLimitError, SessionStore
from viqa.auth import COOKIE, AuthError, AuthStore, Role, Status, TooManyPending, User
from viqa.bench.linking import extract_schema_refs
from viqa.catalog import Catalog
from viqa.chart import is_ordered as _is_ordered
from viqa.chartedit import ChartEditError, edit_chart
from viqa.columnlabels import column_labels
from viqa.config import Settings
from viqa.contracts import Answer, ColumnRef, Event, FollowUp, PageContext
from viqa.executor import execute
from viqa.explain import explain_sql
from viqa.insight import Facts, column_meanings, compute_facts
from viqa.knowledge import BUILTIN_DIR, KnowledgeError, KnowledgeItem, KnowledgeStore, method_context
from viqa.knowledge.fields import FieldDictionary, has_meaning
from viqa.knowledge.vectors import connect_vectors
from viqa.llm import LiteLLMClient, LLMClient, LLMError
from viqa.manifest import load_manifest
from viqa.manual_chart import CHART_GROUP_LIMIT, CHART_SAMPLE_ROWS, UnknownTable, build_chart
from viqa.pipeline import Pipeline
from viqa.report import (
    DEFAULT_REQUEST,
    REPORT_MAX_OUTPUT_TOKENS,
    REPORT_TIMEOUT_S,
    Finding,
    ReportAgent,
    finding_from_record,
    strip_unknown_charts,
    table_markdown,
)
from viqa.safety import check_read_only
from viqa.starters import schema_sha, suggest_starters
from viqa.workspaces import (
    ImportLimits,
    SampleSpec,
    SourceFile,
    WorkspaceImportError,
    WorkspaceRegistry,
    paste_to_source,
)
from viqa.workspaces.catalog_file import (
    MAX_FILE_BYTES,
    CatalogFileError,
    catalog_csv,
    catalog_payload,
    read_rows,
    rules_from_file,
)
from viqa.workspaces.infer import INFER_MAX_OUTPUT_TOKENS, INFER_TIMEOUT_S, heuristic_notes, infer_notes
from viqa.workspaces.relations import RelationError, list_relations
from viqa.workspaces.relations import detect as detect_relations


class AskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=1000)
    model_id: str | None = None
    parent_id: str | None = Field(default=None, pattern=r"^kq_\d+$")
    no_clarify: bool = False  # T18c: set when the question is the user's pick among clarifying choices


MAX_REPORT_CARDS = 12
MAX_REPORT_EXTRA = 3
ReportLine = Annotated[str, Field(max_length=500)]


class ReportCardRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=64)
    result_id: str = Field(pattern=r"^kq_\d+$")


class ReportRequest(BaseModel):
    """T18a: a report written from chosen results (Page View), with up to 3 analyses the agent adds."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    cards: list[ReportCardRef] = Field(min_length=1, max_length=MAX_REPORT_CARDS)
    extra: int = Field(default=0, ge=0, le=MAX_REPORT_EXTRA)
    focus: str | None = Field(default=None, max_length=500)
    model_id: str | None = None
    page: PageContext | None = None  # T60b: what the Overview page says (title, subtitle, notes); empty is ignored

    @model_validator(mode="after")
    def unique_cards(self) -> ReportRequest:
        if self.page is not None and self.page.empty:
            self.page = None
        if len({(card.session_id, card.result_id) for card in self.cards}) != len(self.cards):
            raise ValueError("kết quả bị chọn trùng")
        return self


class ReportSectionEdit(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    heading: str = Field(min_length=1, max_length=300)
    text: str = Field(default="", max_length=3000)
    session_id: str = Field(min_length=1, max_length=64)
    result_id: str = Field(pattern=r"^kq_\d+$")


class ReportEditRequest(BaseModel):
    """The user's edit of a report: wording, order and removal of sections; never a section on a new result."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    markdown: str | None = Field(default=None, max_length=60000)  # T60b: the text of a Markdown report
    context: str = Field(default="", max_length=2000)
    summary: list[ReportLine] = Field(default_factory=list, max_length=8)
    sections: list[ReportSectionEdit] = Field(default_factory=list, max_length=20)
    checks: list[ReportLine] = Field(default_factory=list, max_length=10)
    recommendations: list[ReportLine] = Field(default_factory=list, max_length=10)
    limitations: list[ReportLine] = Field(default_factory=list, max_length=20)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class ResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)


class UserCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)
    role: Role = "user"


class UserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role | None = None
    password: str | None = Field(default=None, min_length=1, max_length=200)
    status: Status | None = None


# Reachable without a login: health for monitoring, and the login routes themselves.
PUBLIC_PATHS = frozenset({"/api/health", "/api/auth/login", "/api/auth/logout", "/api/auth/me", "/api/auth/register",
                          "/api/auth/reset-request"})
RESET_MESSAGE = "Nếu tên đăng nhập tồn tại, yêu cầu đã được gửi tới quản trị viên."
FAKE_ACCOUNTS = (("admin", "admin1234", "admin"), ("analyst", "analyst1234", "user"))


class SessionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    workspace_id: str = "olist"
    title: str | None = Field(default=None, min_length=1, max_length=80)


class InferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: str | None = None


class ApplyProposalsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tables: list[str] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    conventions: list[int] = Field(default_factory=list)


MAX_PAGE_CARDS = 30
MAX_ENCODING_JSON = 4000


class CardLayout(BaseModel):
    """T45a: grid position of a Page View card on a 12-column grid (x/w in columns, y/h in rows)."""

    model_config = ConfigDict(extra="forbid")

    x: int = Field(ge=0, le=11)
    y: int = Field(ge=0, le=999)
    w: int = Field(ge=1, le=12)
    h: int = Field(ge=1, le=40)

    @model_validator(mode="after")
    def inside_grid(self) -> CardLayout:
        if self.x + self.w > 12:
            raise ValueError("x + w không được vượt 12 cột")
        return self


class RelationsRequest(BaseModel):
    """Items are checked by `workspaces.relations.validate` so every error message is Vietnamese."""

    model_config = ConfigDict(extra="forbid")

    relations: list[dict[str, Any]]


class ModelLayoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    positions: dict[str, Any]


MAX_LAYOUT_TABLES = 500
MAX_LAYOUT_COORD = 20000


def _clean_positions(positions: dict[str, Any]) -> dict[str, dict[str, float]]:
    if len(positions) > MAX_LAYOUT_TABLES:
        raise HTTPException(status_code=422, detail=f"Tối đa {MAX_LAYOUT_TABLES} bảng")
    cleaned: dict[str, dict[str, float]] = {}
    for name, point in positions.items():
        values = [point.get(axis) if isinstance(point, dict) else None for axis in ("x", "y")]
        if not isinstance(point, dict) or set(point) != {"x", "y"} or not all(
            isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= MAX_LAYOUT_COORD
            for value in values
        ):
            raise HTTPException(
                status_code=422, detail=f"Vị trí bảng {name} phải có x, y là số trong khoảng 0 đến {MAX_LAYOUT_COORD}")
        cleaned[name] = {"x": float(values[0]), "y": float(values[1])}
    return cleaned


class PageCard(BaseModel):
    """One card of the Page View: a result shown as KPI, chart or table, or a free-text note."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    kind: Literal["kpi", "chart", "table", "note"]
    width: Literal[2, 3, 6]
    session_id: str | None = Field(default=None, min_length=1, max_length=64)
    result_id: str | None = Field(default=None, pattern=r"^kq_\d+$")
    encoding: dict[str, object] | None = None
    text: str | None = Field(default=None, max_length=2000)
    layout: CardLayout | None = None
    hidden: bool = False

    @field_validator("encoding")
    @classmethod
    def small_encoding(cls, value: dict[str, object] | None) -> dict[str, object] | None:
        if value is not None and len(json.dumps(value, ensure_ascii=False)) > MAX_ENCODING_JSON:
            raise ValueError("encoding quá lớn")
        return value

    @model_validator(mode="after")
    def source_matches_kind(self) -> PageCard:
        if self.kind == "note":
            if not self.text or self.session_id is not None or self.result_id is not None:
                raise ValueError("thẻ ghi chú cần nội dung và không gắn kết quả")
        elif self.session_id is None or self.result_id is None or self.text is not None:
            raise ValueError("thẻ kết quả cần session_id và result_id")
        return self


class EncodingRequest(BaseModel):
    """Chart encoding of one result, kept on the server so a reload keeps the user's chart (T17b)."""
    model_config = ConfigDict(extra="forbid")
    encoding: dict[str, object]

    @field_validator("encoding")
    @classmethod
    def small_encoding(cls, value: dict[str, object]) -> dict[str, object]:
        if len(json.dumps(value, ensure_ascii=False)) > MAX_ENCODING_JSON:
            raise ValueError("encoding quá lớn")
        return value


class ChartField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    table: str | None = Field(default=None, min_length=1, max_length=200)
    aggregate: Literal["none", "sum", "mean", "count", "min", "max"] = "none"
    time_unit: Literal["none", "day", "month", "quarter", "year"] = "none"


class ChartDataRequest(BaseModel):
    """T50a/T51a: one hand-built chart (no LLM): 1-4 fields, aggregated by SQL; a field may name its own table
    (tables are joined along the workspace relations), otherwise it takes the request `table`."""
    model_config = ConfigDict(extra="forbid")
    table: str | None = Field(default=None, min_length=1, max_length=200)
    fields: list[ChartField] = Field(max_length=50)


class ManualChartRequest(ChartDataRequest):
    title: str = Field(min_length=1, max_length=200)
    encoding: dict[str, object] | None = None

    @field_validator("encoding")
    @classmethod
    def small_encoding(cls, value: dict[str, object] | None) -> dict[str, object] | None:
        if value is not None and len(json.dumps(value, ensure_ascii=False)) > MAX_ENCODING_JSON:
            raise ValueError("encoding quá lớn")
        return value


class ChartEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instruction: str = Field(min_length=1, max_length=500)
    encoding: dict[str, object] | None = None
    model_id: str | None = None


class ModelChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_id: str | None = None


class PageRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    subtitle: str = Field(default="", max_length=300)
    items: list[PageCard] = Field(default_factory=list, max_length=MAX_PAGE_CARDS)

    @model_validator(mode="after")
    def unique_ids(self) -> PageRequest:
        if len({card.id for card in self.items}) != len(self.items):
            raise ValueError("mã thẻ bị trùng")
        return self


class PageCreateRequest(BaseModel):
    """T60d: a new Overview page; an empty or missing title means "Trang <n>"."""
    model_config = ConfigDict(extra="forbid")
    title: str | None = None


class PagePatchRequest(BaseModel):
    """T60d: rename and/or move a page. The title is checked by the route so a bad one is 400, not 422."""
    model_config = ConfigDict(extra="forbid")
    title: str | None = None
    position: int | None = None


class SessionTitleRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=80)


class RenameRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str


class KnowledgeBody(BaseModel):
    """Fields a client may set on a custom knowledge item (id, pack and source are fixed by the URL)."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    tier: str | None = None
    tags: list[str] | None = None
    always_apply: bool | None = None
    kinds: list[str] | None = None
    body: str | None = None


class KnowledgeCreate(KnowledgeBody):
    pack: str
    slug: str


def _knowledge_json(item: KnowledgeItem, score: float | None = None) -> dict[str, object]:
    value: dict[str, object] = item.model_dump(mode="json")
    if score is not None:
        value["score"] = round(score, 3)
    return value


def _dataset(catalog: Catalog) -> str:
    dataset = catalog.manifest.get("dataset", {})
    return str(dataset.get("name", "")) if isinstance(dataset, dict) else ""


def _json_rows(rows: list[list[object]]) -> list[list[object]]:
    return [[jsonable(value) for value in row] for row in rows]


def _schema_response(catalog: Catalog) -> dict[str, object]:
    context = catalog.schema_context()
    origins = {(fk["table"], fk["column"], fk["ref_table"], fk["ref_column"]): fk.get("origin")
               for fk in catalog.manifest.get("foreign_keys", [])}
    return {
        "dataset": _dataset(catalog),
        "conventions_vi": list(catalog.manifest.get("conventions_vi", [])),
        "tables": [
            {
                "name": table.name,
                "row_count": table.row_count,
                "description_vi": table.description_vi,
                "primary_key": table.primary_key,
                "columns": [
                    {
                        "name": column.name,
                        "duckdb_type": column.dtype,
                        "kind": column_kind(column.dtype),
                        "description_vi": column.description_vi,
                    }
                    for column in table.columns
                ],
            }
            for table in context.tables
        ],
        "foreign_keys": [
            {**foreign_key.model_dump(mode="json"), "origin": origins.get(
                (foreign_key.table, foreign_key.column, foreign_key.ref_table, foreign_key.ref_column)) or "auto"}
            for foreign_key in context.foreign_keys
        ],
    }


def _knowledge_sources(response: dict[str, object], note_sources: dict[str, dict[str, str]],
                       fields: FieldDictionary) -> None:
    """Label every table/column meaning with where it comes from (D17).

    `workspace`: typed or uploaded by the user (or the hand-written sample manifest); `ai`: an accepted
    proposal; `general`: no workspace meaning, the general field dictionary has one (`general_vi`);
    `none`: neither.
    """
    for table in response["tables"]:  # type: ignore[union-attr]
        meaningful = has_meaning(str(table["description_vi"]))
        table["source"] = note_sources["tables"].get(table["name"], "workspace") if meaningful else "none"
        for column in table["columns"]:
            key = f"{table['name']}.{column['name']}"
            if has_meaning(str(column["description_vi"])):
                column["source"] = note_sources["columns"].get(key, "workspace")
                continue
            entry = fields.match(column["name"])
            column["source"] = "general" if entry else "none"
            if entry:
                column["general_vi"] = entry.description_vi


def _sample_specs(path: str) -> list[SampleSpec]:
    config = FilePath(path)
    if not config.is_file():
        return []
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("samples", []), list):
        raise ValueError("config samples không hợp lệ")
    samples: list[SampleSpec] = []
    for item in raw.get("samples", []):
        if not isinstance(item, dict):
            raise ValueError("config samples không hợp lệ")
        samples.append(SampleSpec(
            item["id"], FilePath(item["db_path"]), FilePath(item["manifest_path"]), item.get("display_name"),
        ))
    return samples


def _sse(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _answer_record(answer: Answer, question: str, model_id: str, currency: str = "") -> dict[str, object]:
    result = answer.result
    titles = dict(zip(answer.knowledge_ids, answer.knowledge_used, strict=False))
    sql = answer.sql or (answer.attempts[-1].sql if answer.attempts else None)
    blocked = bool(answer.attempts and answer.attempts[-1].safety_rejected)
    if blocked:
        status = "blocked"
    elif answer.error:
        status = "error"
    elif answer.plan is not None and answer.plan.question_type == "clarify":
        status = "clarify"
    elif answer.plan is not None and not answer.plan.in_scope:
        status = "out_of_scope"
    elif result and result.row_count == 0:
        status = "empty"
    else:
        status = "ok"
    refs = extract_schema_refs(sql) if sql else None
    table_names = sorted(refs[0]) if refs else []
    if answer.document is not None:
        table_names = sorted(table.name for table in answer.document.tables)
    columns: list[dict[str, object]] = []
    rows: list[list[object]] = []
    row_count = 0
    truncated = False
    if result is not None:
        computed = computed_columns(sql or "", len(result.columns))
        kinds = [column_kind(dtype) for dtype in result.column_types]
        labels = column_labels(list(result.columns), kinds, answer.plan, currency)
        columns = [
            {
                "name": name,
                "duckdb_type": dtype,
                "kind": kind,
                "computed": is_computed,
                **label,
            }
            for name, dtype, kind, is_computed, label
            in zip(result.columns, result.column_types, kinds, computed, labels, strict=True)
        ]
        rows = _json_rows(result.rows)
        row_count = result.row_count
        truncated = result.truncated
    return {
        "id": "",
        "parent_id": answer.parent_id,
        "question": question,
        "model_id": model_id,
        "created_at": datetime.now(UTC).isoformat(),
        "status": status,
        "tables_used": table_names,
        "columns": columns,
        "rows": rows,
        "row_count": row_count,
        "truncated": truncated,
        "ordered": _is_ordered(sql or ""),
        "sql": sql,
        "attempts": [attempt.model_dump(mode="json") for attempt in answer.attempts],
        "error": answer.error,
        "plan": answer.plan.model_dump(mode="json") if answer.plan is not None else None,
        "question_type": answer.plan.question_type if answer.plan is not None else "analyze",
        "document": answer.document.model_dump(mode="json") if answer.document is not None else None,
        "warnings": list(answer.warnings),
        "chart_spec": answer.chart_spec,
        "insight": answer.insight,
        "insight_source": answer.insight_source,
        "insight_parts": answer.insight_parts,
        "insight_dropped": answer.insight_dropped,
        "insight_drops": list(answer.insight_drops),
        "next_questions": list(answer.next_questions),
        "facts": list(answer.facts),
        "encoding": None,
        "knowledge_used": list(answer.knowledge_used),
        "knowledge_refs": [{"id": item_id, "title": title}
                           for item_id, title in zip(answer.knowledge_ids, answer.knowledge_used, strict=False)],
        "knowledge_top_refs": [{"id": item_id, "title": titles.get(item_id, item_id)}
                               for item_id in answer.knowledge_top],
        "timings_ms": dict(answer.timings_ms),
        "usage": answer.usage.model_dump(mode="json"),
    }


def create_app(
    settings: Settings | None = None,
    *,
    catalog: Catalog | None = None,
    llm_factory: Callable[[str], LLMClient] | None = None,
    registry: ModelRegistry | None = None,
    workspaces: WorkspaceRegistry | None = None,
    knowledge: KnowledgeStore | None = None,
    fake_llm: bool = False,
    fake_scripts: Mapping[str, Sequence[str]] | None = None,
    sessions_db: str | FilePath | None = None,
    session_max_results: int = 500,
) -> FastAPI:
    current = settings or Settings()
    owns_catalog = catalog is None
    if catalog is None:
        catalog = Catalog(current.db_path, manifest=load_manifest(current.manifest_path))
    if registry is None:
        registry = ModelRegistry.load(current.models_path)
    owns_workspaces = workspaces is None
    if workspaces is None:
        limits = ImportLimits(
            max_files=current.upload_max_files,
            max_file_bytes=current.upload_max_mb * 1024 * 1024,
        )
        workspaces = WorkspaceRegistry(
            FilePath(current.workspace_root),
            catalog,
            samples=_sample_specs(current.samples_path),
            limits=limits,
            max_workspaces=current.max_workspaces,
        )
    if knowledge is None:
        knowledge = KnowledgeStore(BUILTIN_DIR, FilePath(current.knowledge_root))
        connect_vectors(knowledge, current)  # T26d: embeddings when available, else BM25
    store = SessionStore(
        sessions_db if sessions_db is not None else current.sessions_db,
        max_results=session_max_results,
    )
    auth = AuthStore(store.connection, store.lock, current.auth_ttl_h)
    if fake_llm and current.auth and auth.count() == 0:
        for username, password, role in FAKE_ACCOUNTS:
            auth.add_user(username, password, role)  # type: ignore[arg-type]
        print("CẢNH BÁO: đã tạo tài khoản demo admin/admin1234 và analyst/analyst1234, chỉ dùng cho giả lập.")
    elif not fake_llm and current.auth and auth.count() == 0:
        print("Chưa có tài khoản. Tạo quản trị viên: python -m viqa.users add admin --role admin", file=sys.stderr)
    if fake_llm and llm_factory is None:
        def make_scripted(_: str) -> ScriptedLLM:
            return ScriptedLLM(fake_scripts)

        llm_factory = make_scripted

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            store.close()
            if owns_workspaces:
                workspaces.close()
            if owns_catalog:
                catalog.close()

    def can_see_workspace(user: User | None, wid: str) -> bool:
        """Samples are shared; an upload belongs to its creator; admins see every workspace (T14a)."""
        if user is None or user.is_admin or workspaces.is_sample(wid):
            return True
        return auth.owner_of(wid) == user.id

    def can_use_session(user: User | None, sid: str) -> bool:
        """Own sessions only; a session from before login follows its workspace."""
        if user is None:
            return True
        try:
            owner = store.session_owner(sid)
            workspace_id = store.workspace_of(sid)
        except KeyError:
            return True  # the handler answers 404
        return owner == user.id if owner is not None else can_see_workspace(user, workspace_id)

    def guard(request: Request) -> None:
        """Runs after routing for every route: login, admin-only routes, then workspace and session access."""
        request.state.user = None
        path = request.url.path
        if not current.auth or not path.startswith("/api/") or path in PUBLIC_PATHS:
            return
        user = auth.user_for_token(request.cookies.get(COOKIE))
        if user is None:
            raise HTTPException(status_code=401, detail="Cần đăng nhập")
        request.state.user = user
        admin_only = path.startswith("/api/users") or (
            path.startswith("/api/knowledge") and request.method not in {"GET", "HEAD"})
        if admin_only and not user.is_admin:
            raise HTTPException(status_code=403, detail="Cần quyền quản trị viên")
        params = request.path_params
        if "wid" in params and not can_see_workspace(user, str(params["wid"])):
            raise HTTPException(status_code=404, detail="Không tìm thấy không gian làm việc")
        if "sid" in params and not can_use_session(user, str(params["sid"])):
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên")

    def user_of(request: Request) -> User | None:
        return getattr(request.state, "user", None)

    def page_key(wid: str, request: Request) -> str:
        """Page View per user once login is on, so a shared sample workspace never shows another user's cards."""
        user = user_of(request)
        return wid if user is None else f"{wid}@{user.id}"

    app = FastAPI(title="ViQA API", lifespan=lifespan, dependencies=[Depends(guard)])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(current.cors_origins),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    async def receive_sources(
        files: list[UploadFile] | None,
        paste_text: str | None,
        paste_table_name: str | None,
    ) -> tuple[list[SourceFile], FilePath]:
        incoming = workspaces.root / f".incoming-{uuid4().hex}"
        incoming.mkdir(parents=True, exist_ok=False)
        sources: list[SourceFile] = []
        try:
            for index, upload in enumerate(files or []):
                original = upload.filename or f"file_{index}"
                suffix = FilePath(original).suffix.lower()
                path = incoming / f"src_{index}{suffix}"
                size = 0
                with path.open("wb") as stream:
                    while chunk := await upload.read(1024 * 1024):
                        size += len(chunk)
                        if size > current.upload_max_mb * 1024 * 1024:
                            raise HTTPException(status_code=413, detail=f"File \"{original}\" vượt giới hạn tải lên")
                        stream.write(chunk)
                sources.append(SourceFile(path, original))
            if paste_text is not None and paste_text.strip():
                sources.append(paste_to_source(paste_text, paste_table_name or "", incoming, len(sources)))
            return sources, incoming
        except Exception:
            shutil.rmtree(incoming, ignore_errors=True)
            raise

    def workspace_error(error: Exception, *, creating: bool = False) -> HTTPException:
        if isinstance(error, PermissionError):
            return HTTPException(status_code=403, detail="Không gian mẫu chỉ đọc")
        if isinstance(error, KeyError):
            return HTTPException(status_code=404, detail="Không tìm thấy không gian, bảng hoặc cột")
        if isinstance(error, WorkspaceImportError):
            conflict = creating and "tối đa" in str(error) and "không gian" in str(error)
            return HTTPException(status_code=409 if conflict else 400, detail=str(error))
        return HTTPException(status_code=500, detail="Lỗi không gian làm việc")

    @app.post("/api/auth/login")
    def login(request: LoginRequest, response: Response) -> dict[str, object]:
        if not current.auth:
            raise HTTPException(status_code=409, detail="Đăng nhập đang tắt (VIQA_AUTH=0)")
        user = auth.authenticate(request.username, request.password)
        if user is None:
            raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu")
        if user.status != "active":  # only after the password matched, so the state is not leaked
            raise HTTPException(status_code=403, detail="Tài khoản đang chờ quản trị viên duyệt")
        response.set_cookie(COOKIE, auth.issue_token(user), max_age=int(current.auth_ttl_h * 3600), httponly=True,
                            samesite="lax", secure=current.auth_secure, path="/")
        return {"username": user.username, "role": user.role, "auth": True}

    @app.post("/api/auth/register", status_code=201)
    def register(request: RegisterRequest) -> dict[str, str]:
        if not current.auth:
            raise HTTPException(status_code=409, detail="Đăng nhập đang tắt (VIQA_AUTH=0)")
        try:
            user = auth.register(request.username, request.password)
        except TooManyPending as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except AuthError as exc:
            raise HTTPException(status_code=409 if "tồn tại" in str(exc) else 400, detail=str(exc)) from exc
        return {"username": user.username, "status": user.status}

    @app.post("/api/auth/reset-request", status_code=202)
    def reset_request(request: ResetRequest) -> dict[str, str]:
        if not current.auth:
            raise HTTPException(status_code=409, detail="Đăng nhập đang tắt (VIQA_AUTH=0)")
        auth.request_reset(request.username)
        return {"message": RESET_MESSAGE}

    @app.post("/api/auth/logout", status_code=204)
    def logout(request: Request) -> Response:
        auth.revoke(request.cookies.get(COOKIE))
        response = Response(status_code=204)
        response.delete_cookie(COOKIE, path="/")
        return response

    @app.get("/api/auth/me")
    def me(request: Request) -> dict[str, object]:
        if not current.auth:
            return {"username": None, "role": "admin", "auth": False}
        user = auth.user_for_token(request.cookies.get(COOKIE))
        if user is None:
            raise HTTPException(status_code=401, detail="Cần đăng nhập")
        return {"username": user.username, "role": user.role, "auth": True}

    @app.get("/api/users")
    def list_users() -> list[dict[str, str | None]]:
        return auth.list_users()

    @app.post("/api/users", status_code=201)
    def create_user(request: UserCreateRequest) -> dict[str, str]:
        try:
            user = auth.add_user(request.username, request.password, request.role)
        except AuthError as exc:
            raise HTTPException(status_code=409 if "tồn tại" in str(exc) else 400, detail=str(exc)) from exc
        return {"id": user.id, "username": user.username, "role": user.role}

    @app.patch("/api/users/{uid}")
    def update_user(uid: str, body: UserUpdateRequest, request: Request) -> dict[str, str]:
        me_now = user_of(request)
        if me_now is not None and me_now.id == uid and body.role == "user":
            raise HTTPException(status_code=400, detail="Không thể tự hạ quyền của mình")
        try:
            user = auth.update_user(uid, body.role, body.password, body.status)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy người dùng") from exc
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": user.id, "username": user.username, "role": user.role}

    @app.delete("/api/users/{uid}", status_code=204)
    def delete_user(uid: str, request: Request) -> Response:
        me_now = user_of(request)
        if me_now is not None and me_now.id == uid:
            raise HTTPException(status_code=400, detail="Không thể tự xóa tài khoản của mình")
        try:
            auth.remove_user(uid)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy người dùng") from exc
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return Response(status_code=204)

    @app.get("/api/health")
    def health(request: Request) -> dict[str, object]:
        if current.auth and auth.user_for_token(request.cookies.get(COOKIE)) is None:
            return {"status": "ok"}
        return {
            "status": "ok",
            "dataset": _dataset(catalog),
            "tables": len(catalog.table_names()),
            "fake_llm": fake_llm,
            "workspaces": len(workspaces.list()),
        }

    @app.get("/api/schema")
    def schema() -> dict[str, object]:
        return _schema_response(catalog)

    @app.get("/api/tables/{name}/preview")
    def preview(
        name: Annotated[str, Path()],
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> dict[str, object]:
        if name not in catalog.table_names():
            raise HTTPException(status_code=404, detail="Không tìm thấy bảng")
        table = next(item for item in catalog.schema_context().tables if item.name == name)
        result = execute(catalog, f'SELECT * FROM "{name}" LIMIT {limit}', limit, current.query_timeout_s)
        if result.error:
            raise HTTPException(status_code=500, detail="Không thể xem trước bảng")
        return {
            "name": name,
            "row_count": table.row_count,
            "columns": [
                {"name": column, "duckdb_type": dtype, "kind": column_kind(dtype)}
                for column, dtype in zip(result.columns, result.column_types, strict=True)
            ],
            "rows": _json_rows(result.rows),
        }

    @app.get("/api/models")
    def models() -> list[dict[str, object]]:
        values = registry.public_list()
        if fake_llm:
            return [{**value, "available": True} for value in values]
        return values

    def knowledge_error(error: Exception) -> HTTPException:
        if isinstance(error, PermissionError):
            return HTTPException(status_code=403, detail="Mục tri thức có sẵn chỉ đọc")
        if isinstance(error, KeyError):
            return HTTPException(status_code=404, detail="Không tìm thấy mục tri thức")
        if isinstance(error, FileExistsError):
            return HTTPException(status_code=409, detail="Mục tri thức đã tồn tại")
        return HTTPException(status_code=400, detail=str(error))

    @app.get("/api/knowledge")
    def list_knowledge(tier: str | None = None, pack: str | None = None) -> list[dict[str, object]]:
        return [_knowledge_json(item) for item in knowledge.items(tier=tier, pack=pack)]

    @app.get("/api/knowledge/search")
    def search_knowledge(
        q: Annotated[str, Query(min_length=1, max_length=500)],
        tier: str = "domain",
        k: Annotated[int, Query(ge=1, le=20)] = 5,
    ) -> list[dict[str, object]]:
        found = knowledge.search(q, tier=tier, k=k, include_always=True)
        return [_knowledge_json(item, score) for item, score in found]

    @app.get("/api/knowledge/{pack}/{slug}")
    def get_knowledge(pack: str, slug: str) -> dict[str, object]:
        try:
            return _knowledge_json(knowledge.get(f"{pack}/{slug}"))
        except KeyError as exc:
            raise knowledge_error(exc) from exc

    @app.post("/api/knowledge", status_code=201)
    def create_knowledge(request: KnowledgeCreate) -> dict[str, object]:
        data = request.model_dump(exclude={"pack", "slug"}, exclude_none=True)
        try:
            return _knowledge_json(knowledge.create(request.pack, request.slug, data))
        except (KnowledgeError, FileExistsError, PermissionError) as exc:
            raise knowledge_error(exc) from exc

    @app.put("/api/knowledge/{pack}/{slug}")
    def update_knowledge(pack: str, slug: str, request: KnowledgeBody) -> dict[str, object]:
        try:
            return _knowledge_json(knowledge.update(f"{pack}/{slug}", request.model_dump(exclude_none=True)))
        except (KnowledgeError, KeyError, PermissionError) as exc:
            raise knowledge_error(exc) from exc

    @app.delete("/api/knowledge/{pack}/{slug}", status_code=204)
    def delete_knowledge(pack: str, slug: str) -> Response:
        try:
            knowledge.delete(f"{pack}/{slug}")
        except (KeyError, PermissionError) as exc:
            raise knowledge_error(exc) from exc
        return Response(status_code=204)

    @app.get("/api/workspaces")
    def list_workspaces(request: Request) -> list[dict[str, object]]:
        user = user_of(request)
        return [item for item in workspaces.list() if can_see_workspace(user, str(item["id"]))]

    @app.post("/api/workspaces", status_code=201)
    async def create_workspace(
        request: Request,
        name: Annotated[str, Form()],
        files: Annotated[list[UploadFile] | None, File()] = None,
        paste_text: Annotated[str | None, Form()] = None,
        paste_table_name: Annotated[str | None, Form()] = None,
    ) -> dict[str, object]:
        incoming: FilePath | None = None
        try:
            sources, incoming = await receive_sources(files, paste_text, paste_table_name)
            created = workspaces.create(sources, name)
            user = user_of(request)
            if user is not None:
                auth.set_owner(str(created["id"]), user.id)
            return created
        except HTTPException:
            raise
        except (PermissionError, KeyError, WorkspaceImportError) as exc:
            raise workspace_error(exc, creating=True) from exc
        finally:
            if incoming is not None:
                shutil.rmtree(incoming, ignore_errors=True)

    @app.patch("/api/workspaces/{wid}")
    def rename_workspace(wid: str, request: RenameRequest) -> dict[str, object]:
        try:
            return workspaces.rename(wid, request.name)
        except (PermissionError, KeyError, WorkspaceImportError) as exc:
            raise workspace_error(exc) from exc

    @app.post("/api/workspaces/{wid}/tables", status_code=201)
    async def add_workspace_tables(
        wid: str,
        files: Annotated[list[UploadFile] | None, File()] = None,
        paste_text: Annotated[str | None, Form()] = None,
        paste_table_name: Annotated[str | None, Form()] = None,
    ) -> dict[str, object]:
        incoming: FilePath | None = None
        try:
            sources, incoming = await receive_sources(files, paste_text, paste_table_name)
            return workspaces.add_tables(wid, sources)
        except HTTPException:
            raise
        except (PermissionError, KeyError, WorkspaceImportError) as exc:
            raise workspace_error(exc) from exc
        finally:
            if incoming is not None:
                shutil.rmtree(incoming, ignore_errors=True)

    @app.delete("/api/workspaces/{wid}/tables/{table}")
    def drop_workspace_table(wid: str, table: str) -> dict[str, object]:
        try:
            return workspaces.drop_table(wid, table)
        except (PermissionError, KeyError, WorkspaceImportError) as exc:
            raise workspace_error(exc) from exc

    @app.post("/api/workspaces/{wid}/infer")
    def infer_workspace(wid: str, request: Annotated[InferRequest | None, Body()] = None) -> dict[str, object]:
        """T22: one model call proposes descriptions, concepts and rules; nothing is applied yet."""
        try:
            workspace = workspaces.get(wid)
            if workspace.get("origin") == "sample":
                raise PermissionError(wid)
            schema = workspaces.catalog(wid).schema_context()
        except (PermissionError, KeyError) as exc:
            raise workspace_error(exc) from exc
        edited = workspace.get("edited", {"tables": [], "columns": []})
        model_id = (request.model_id if request is not None else None) or registry.default
        if fake_llm:
            notes, model_id = heuristic_notes(schema, edited), "fake"
        else:
            try:
                available = registry.available(model_id)
            except KeyError as exc:
                raise HTTPException(status_code=400, detail="Mô hình không hợp lệ") from exc
            if not available:
                raise HTTPException(status_code=409, detail="Mô hình chưa sẵn sàng")
            try:
                if llm_factory:
                    llm = llm_factory(model_id)
                else:
                    base = registry.settings_for(model_id, current)
                    llm = LiteLLMClient(replace(
                        base, max_output_tokens=max(base.max_output_tokens, INFER_MAX_OUTPUT_TOKENS),
                        llm_timeout_s=max(base.llm_timeout_s, INFER_TIMEOUT_S),
                    ))
                notes, _ = infer_notes(llm, schema, knowledge if current.knowledge else None, edited)
            except LLMError as error:
                message = str(error)
                for value in registry.sensitive_values(model_id, current):
                    message = message.replace(value, "[đã ẩn]")
                detail = f"Mô hình không trả được đề xuất: {message[:200]}"
                raise HTTPException(status_code=502, detail=detail) from error
        proposals = {"created_at": datetime.now(UTC).isoformat(), "model_id": model_id, **notes.model_dump()}
        try:
            return workspaces.save_proposals(wid, proposals)
        except (PermissionError, KeyError, WorkspaceImportError) as exc:
            raise workspace_error(exc) from exc

    @app.get("/api/workspaces/{wid}/proposals")
    def workspace_proposals(wid: str) -> dict[str, object]:
        try:
            return workspaces.proposals(wid)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Chưa có đề xuất cho không gian này") from exc

    @app.post("/api/workspaces/{wid}/proposals/apply")
    def apply_workspace_proposals(wid: str, request: ApplyProposalsRequest) -> dict[str, object]:
        try:
            return workspaces.apply_proposals(wid, request.model_dump())
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Chưa có đề xuất cho không gian này") from exc
        except (PermissionError, WorkspaceImportError) as exc:
            raise workspace_error(exc) from exc

    @app.delete("/api/workspaces/{wid}/proposals", status_code=204)
    def discard_workspace_proposals(wid: str) -> Response:
        try:
            workspaces.discard_proposals(wid)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Chưa có đề xuất cho không gian này") from exc
        except PermissionError as exc:
            raise workspace_error(exc) from exc
        return Response(status_code=204)

    @app.put("/api/workspaces/{wid}/notes")
    def update_workspace_notes(wid: str, notes: dict[str, object]) -> dict[str, object]:
        try:
            return workspaces.update_notes(wid, notes)
        except (PermissionError, KeyError, WorkspaceImportError) as exc:
            raise workspace_error(exc) from exc

    @app.delete("/api/workspaces/{wid}", status_code=204)
    def delete_workspace(wid: str) -> Response:
        try:
            workspaces.delete(wid)
            store.drop_workspace(wid)
            auth.drop_owner(wid)
            return Response(status_code=204)
        except (PermissionError, KeyError, WorkspaceImportError) as exc:
            raise workspace_error(exc) from exc

    def page_view(wid: str, pid: str | None = None) -> dict[str, object]:
        """`wid` is the page key: the workspace id, plus "@<user id>" once login is on. `pid` None: first page."""
        saved = (store.get_page(wid) if pid is None else store.get_page_by_id(wid, pid)) or {
            "title": "Trang tổng quan", "subtitle": "", "items": [], "updated_at": None}
        items = []
        for card in saved["items"]:  # type: ignore[union-attr]
            entry = dict(card)
            entry["result"], entry["missing"] = None, False
            entry.setdefault("layout", None)
            if card.get("kind") != "note":
                try:
                    entry["result"] = store.get(str(card["session_id"]), str(card["result_id"]))
                except KeyError:
                    entry["missing"] = True
            items.append(entry)
        return {**saved, "items": items}

    def known_workspace(wid: str) -> None:
        try:
            workspaces.get(wid)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy không gian làm việc") from exc

    @app.get("/api/workspaces/{wid}/page")
    def get_page(wid: str, http: Request) -> dict[str, object]:
        known_workspace(wid)
        return page_view(page_key(wid, http))

    def checked_cards(wid: str, request: PageRequest, http: Request) -> list[dict[str, object]]:
        user = user_of(http)
        for card in request.items:
            if card.kind != "note" and (not store.owns_result(wid, str(card.session_id), str(card.result_id))
                                        or not can_use_session(user, str(card.session_id))):
                raise HTTPException(status_code=400, detail=f"Thẻ {card.id}: kết quả không thuộc không gian này")
        return [card.model_dump(exclude_none=True) for card in request.items]

    @app.put("/api/workspaces/{wid}/page")
    def put_page(wid: str, request: PageRequest, http: Request) -> dict[str, object]:
        known_workspace(wid)
        items = checked_cards(wid, request, http)
        key = page_key(wid, http)
        store.save_page(key, request.title, request.subtitle, items)
        return page_view(key)

    def page_list_view(key: str) -> dict[str, object]:
        if not store.list_pages(key):
            store.create_page(key, "Trang tổng quan")
        return {"pages": store.list_pages(key)}

    def page_or_404(key: str, pid: str) -> None:
        if store.get_page_by_id(key, pid) is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy trang")

    @app.get("/api/workspaces/{wid}/pages")
    def list_pages(wid: str, http: Request) -> dict[str, object]:
        known_workspace(wid)
        return page_list_view(page_key(wid, http))

    @app.post("/api/workspaces/{wid}/pages")
    def create_page(wid: str, http: Request, request: PageCreateRequest | None = None) -> dict[str, object]:
        known_workspace(wid)
        key = page_key(wid, http)
        page_list_view(key)  # an owner with no page yet gets the default first page before the new one
        title = ((request.title if request else None) or "").strip()
        if len(title) > 120:
            raise HTTPException(status_code=400, detail="Tiêu đề trang tối đa 120 ký tự")
        if not title:
            taken = {str(page["title"]) for page in store.list_pages(key)}
            number = 2
            while f"Trang {number}" in taken:
                number += 1
            title = f"Trang {number}"
        try:
            pid = store.create_page(key, title)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return page_view(key, pid)

    @app.get("/api/workspaces/{wid}/pages/{pid}")
    def get_page_by_id(wid: str, pid: str, http: Request) -> dict[str, object]:
        known_workspace(wid)
        key = page_key(wid, http)
        page_or_404(key, pid)
        return page_view(key, pid)

    @app.put("/api/workspaces/{wid}/pages/{pid}")
    def put_page_by_id(wid: str, pid: str, request: PageRequest, http: Request) -> dict[str, object]:
        known_workspace(wid)
        key = page_key(wid, http)
        page_or_404(key, pid)
        items = checked_cards(wid, request, http)
        store.save_page_by_id(key, pid, request.title, request.subtitle, items)
        return page_view(key, pid)

    @app.patch("/api/workspaces/{wid}/pages/{pid}")
    def patch_page(wid: str, pid: str, request: PagePatchRequest, http: Request) -> dict[str, object]:
        known_workspace(wid)
        key = page_key(wid, http)
        page_or_404(key, pid)
        if request.title is not None:
            title = request.title.strip()
            if not title or len(title) > 120:
                raise HTTPException(status_code=400, detail="Tiêu đề trang phải có từ 1 đến 120 ký tự")
            store.rename_page(key, pid, title)
        if request.position is not None:
            count = len(store.list_pages(key))
            store.move_page(key, pid, max(0, min(request.position, count - 1)))
        return {"pages": store.list_pages(key)}

    @app.post("/api/workspaces/{wid}/pages/{pid}/duplicate")
    def duplicate_page(wid: str, pid: str, http: Request) -> dict[str, object]:
        known_workspace(wid)
        key = page_key(wid, http)
        page_or_404(key, pid)
        try:
            copy = store.duplicate_page(key, pid)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return page_view(key, copy)

    @app.delete("/api/workspaces/{wid}/pages/{pid}")
    def delete_page(wid: str, pid: str, http: Request) -> dict[str, object]:
        known_workspace(wid)
        key = page_key(wid, http)
        page_or_404(key, pid)
        try:
            store.delete_page(key, pid)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"pages": store.list_pages(key)}

    @app.get("/api/workspaces/{wid}/schema")
    def workspace_schema(wid: str) -> dict[str, object]:
        try:
            workspace = workspaces.get(wid)
            selected = workspaces.catalog(wid)
        except KeyError as exc:
            raise workspace_error(exc) from exc
        response = _schema_response(selected)
        response.update({
            "workspace_id": wid,
            "display_name": workspace.get("display_name") or workspace.get("name") or wid,
            "readonly": workspace.get("origin") == "sample",
            "edited": workspace.get("edited", {"tables": [], "columns": []}),
        })
        _knowledge_sources(response, workspace.get("note_sources", {"tables": {}, "columns": {}}),
                           FieldDictionary.builtin())
        return response

    def relations_response(wid: str) -> dict[str, object]:
        selected = workspaces.catalog(wid)
        cursor = selected.cursor()
        try:
            return {"relations": list_relations(cursor, selected.manifest)}
        finally:
            cursor.close()

    @app.get("/api/workspaces/{wid}/relations")
    def get_relations(wid: str) -> dict[str, object]:
        try:
            return relations_response(wid)
        except KeyError as exc:
            raise workspace_error(exc) from exc

    @app.post("/api/workspaces/{wid}/relations/detect")
    def detect_workspace_relations(wid: str) -> dict[str, object]:
        """Proposals only: nothing is written; the client saves the ones the user accepts with PUT."""
        try:
            selected = workspaces.catalog(wid)
        except KeyError as exc:
            raise workspace_error(exc) from exc
        cursor = selected.cursor()
        try:
            return {"proposals": detect_relations(cursor, selected.manifest)}
        finally:
            cursor.close()

    @app.put("/api/workspaces/{wid}/relations")
    def put_relations(wid: str, request: RelationsRequest) -> dict[str, object]:
        try:
            workspaces.set_relations(wid, request.relations)
            return relations_response(wid)
        except RelationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (PermissionError, KeyError, WorkspaceImportError) as exc:
            raise workspace_error(exc) from exc

    @app.get("/api/workspaces/{wid}/model-layout")
    def get_model_layout(wid: str) -> dict[str, object]:
        try:
            return {"positions": workspaces.model_layout(wid)}
        except KeyError as exc:
            raise workspace_error(exc) from exc

    @app.put("/api/workspaces/{wid}/model-layout")
    def put_model_layout(wid: str, request: ModelLayoutRequest) -> dict[str, object]:
        positions = _clean_positions(request.positions)
        try:
            return {"positions": workspaces.save_model_layout(wid, positions)}
        except (PermissionError, KeyError) as exc:
            raise workspace_error(exc) from exc

    def mutable_catalog(wid: str) -> Catalog:
        workspace = workspaces.get(wid)
        if workspace.get("origin") == "sample":
            raise PermissionError(wid)
        return workspaces.catalog(wid)

    @app.post("/api/workspaces/{wid}/catalog")
    def upload_catalog(wid: str, file: Annotated[UploadFile, File()]) -> dict[str, object]:
        """D17: table/column meanings from a CSV/XLSX catalog; unknown tables or columns are reported."""
        try:
            selected = mutable_catalog(wid)
            rows = read_rows(file.filename or "", file.file.read(MAX_FILE_BYTES + 1))
            payload, tables_done, columns_done, skipped = catalog_payload(rows, selected.schema_context())
            if payload["tables"]:
                workspaces.update_notes(wid, payload)
        except CatalogFileError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (PermissionError, KeyError, WorkspaceImportError) as exc:
            raise workspace_error(exc) from exc
        return {"applied_tables": tables_done, "applied_columns": columns_done, "skipped": skipped}

    @app.post("/api/workspaces/{wid}/rules")
    def upload_rules(wid: str, file: Annotated[UploadFile, File()]) -> dict[str, object]:
        """D17: business rules from TXT/MD/CSV, appended to the workspace rules without duplicates."""
        try:
            selected = mutable_catalog(wid)
            rules = rules_from_file(file.filename or "", file.file.read(MAX_FILE_BYTES + 1))
            existing = [str(rule) for rule in selected.manifest.get("conventions_vi") or []]
            added = [rule for rule in rules if rule not in existing]
            if added:
                workspaces.update_notes(wid, {"conventions_vi": existing + added})
        except CatalogFileError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (PermissionError, KeyError, WorkspaceImportError) as exc:
            raise workspace_error(exc) from exc
        return {"added": len(added), "total": len(existing) + len(added)}

    @app.get("/api/workspaces/{wid}/catalog.csv")
    def download_catalog(wid: str) -> Response:
        """The current catalog as an editable template (one row per table and per column)."""
        try:
            selected = workspaces.catalog(wid)
        except KeyError as exc:
            raise workspace_error(exc) from exc
        return Response(catalog_csv(selected.schema_context()), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="catalog_{wid}.csv"'})

    @app.get("/api/workspaces/{wid}/tables/{name}/preview")
    def workspace_preview(
        wid: str,
        name: Annotated[str, Path()],
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
        order_by: str | None = None,
        desc: bool = False,
    ) -> dict[str, object]:
        try:
            selected = workspaces.catalog(wid)
        except KeyError as exc:
            raise workspace_error(exc) from exc
        if name not in selected.table_names():
            raise HTTPException(status_code=404, detail="Không tìm thấy bảng")
        table = next(item for item in selected.schema_context().tables if item.name == name)
        columns = {column.name for column in table.columns}
        if order_by is not None and order_by not in columns:
            raise HTTPException(status_code=400, detail="Cột sắp xếp không tồn tại")
        def quote(value: str) -> str:
            return '"' + value.replace('"', '""') + '"'

        order = f" ORDER BY {quote(order_by)} {'DESC' if desc else 'ASC'}" if order_by else ""
        sql = f"SELECT * FROM {quote(name)}{order} LIMIT {limit} OFFSET {offset}"
        result = execute(selected, sql, limit, current.query_timeout_s)
        if result.error:
            raise HTTPException(status_code=500, detail="Không thể xem trước bảng")
        return {
            "name": name,
            "row_count": table.row_count,
            "columns": [
                {"name": column, "duckdb_type": dtype, "kind": column_kind(dtype)}
                for column, dtype in zip(result.columns, result.column_types, strict=True)
            ],
            "rows": _json_rows(result.rows),
        }

    def chart_data(selected: Catalog, name: str | None, fields: list[ChartField]) -> dict[str, object]:
        """T50a/T51a: the SQL of a hand-built chart, checked and run like a preview. Raises HTTPException."""
        tables = {
            item.name: ([(column.name, column.dtype) for column in item.columns], item.row_count)
            for item in selected.schema_context().tables
        }

        def relations() -> list[dict[str, object]]:
            cursor = selected.cursor()
            try:
                return list_relations(cursor, selected.manifest)
            finally:
                cursor.close()

        try:
            query = build_chart(name, [field.model_dump() for field in fields], tables, relations,
                                CHART_SAMPLE_ROWS, CHART_GROUP_LIMIT)
        except UnknownTable as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy bảng") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sql = query.sql
        if not check_read_only(sql, set(selected.table_names())).ok:
            raise HTTPException(status_code=500, detail="Không thể dựng dữ liệu biểu đồ")
        result = execute(selected, sql, CHART_GROUP_LIMIT if " GROUP BY " in sql
                         else CHART_SAMPLE_ROWS, current.query_timeout_s)
        if result.error:
            raise HTTPException(status_code=500, detail="Không thể dựng dữ liệu biểu đồ")
        return {"sql": sql, "sampled": query.sampled, "result": result, "fanout": query.fanout,
                "fields": query.fields, "tables_used": query.tables}

    @app.post("/api/workspaces/{wid}/chart-data")
    def workspace_chart_data(wid: str, request: ChartDataRequest) -> dict[str, object]:
        try:
            selected = workspaces.catalog(wid)
        except KeyError as exc:
            raise workspace_error(exc) from exc
        built = chart_data(selected, request.table, request.fields)
        result = built["result"]
        return {
            "columns": [
                {"name": column, "duckdb_type": dtype, "kind": column_kind(dtype)}
                for column, dtype in zip(result.columns, result.column_types, strict=True)  # type: ignore[attr-defined]
            ],
            "rows": _json_rows(result.rows),  # type: ignore[attr-defined]
            "sql": built["sql"],
            "sampled": built["sampled"],
            "fanout": built["fanout"],
            "fields": built["fields"],
            "truncated": result.truncated,  # type: ignore[attr-defined]
            "row_count": result.row_count,  # type: ignore[attr-defined]
        }

    @app.get("/api/sessions")
    def list_sessions(workspace_id: Annotated[str, Query(min_length=1)], http: Request) -> list[dict[str, object]]:
        user = user_of(http)
        if not can_see_workspace(user, workspace_id):
            raise HTTPException(status_code=404, detail="Không tìm thấy không gian làm việc")
        return store.list_sessions(workspace_id, user.id if user is not None else None)

    @app.post("/api/sessions")
    def create_session(http: Request, request: Annotated[SessionRequest | None, Body()] = None) -> dict[str, object]:
        workspace_id = request.workspace_id if request is not None else WorkspaceRegistry.BUILTIN_ID
        user = user_of(http)
        try:
            workspaces.get(workspace_id)
            if not can_see_workspace(user, workspace_id):
                raise KeyError(workspace_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy không gian làm việc") from exc
        title = request.title if request is not None and request.title is not None else "Phiên mới"
        session_id = store.create_session(workspace_id, title, user.id if user is not None else None)
        return {"session_id": session_id, "workspace_id": workspace_id, "title": title}

    @app.patch("/api/sessions/{sid}")
    def rename_session(sid: str, request: SessionTitleRequest) -> dict[str, object]:
        try:
            return store.rename_session(sid, request.title)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên") from exc

    @app.delete("/api/sessions/{sid}", status_code=204)
    def delete_session(sid: str) -> Response:
        if not store.delete_session(sid):
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên")
        return Response(status_code=204)

    @app.get("/api/sessions/{sid}/results")
    def list_results(sid: str) -> list[dict[str, object]]:
        try:
            return store.list(sid)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên") from exc

    @app.get("/api/sessions/{sid}/results/{rid}")
    def get_result(sid: str, rid: str) -> dict[str, object]:
        try:
            return store.get(sid, rid)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy kết quả") from exc

    @app.put("/api/sessions/{sid}/results/{rid}/encoding")
    def save_encoding(sid: str, rid: str, request: EncodingRequest) -> dict[str, object]:
        try:
            store.update_fields(sid, rid, {"encoding": request.encoding})
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy kết quả") from exc
        return {"id": rid, "encoding": request.encoding}

    @app.post("/api/sessions/{sid}/manual-chart")
    def manual_chart(sid: str, request: ManualChartRequest, http: Request) -> dict[str, object]:
        """T50a: a hand-built chart stored as a result of the session, so every result tool works on it."""
        if not store.has_session(sid) or not can_use_session(user_of(http), sid):
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên")
        if store.is_full(sid):
            raise HTTPException(status_code=409, detail=full_message())
        workspace_id = store.workspace_of(sid)
        try:
            selected = workspaces.catalog(workspace_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên") from exc
        built = chart_data(selected, request.table, request.fields)
        answer = Answer(question=request.title, sql=str(built["sql"]), result=built["result"])  # type: ignore[arg-type]
        record = _answer_record(answer, request.title, "manual", selected.currency())
        record.update({"workspace_id": workspace_id, "origin": "manual", "sampled": built["sampled"],
                       "tables_used": built["tables_used"], "fanout": built["fanout"],
                       "encoding": request.encoding})
        try:
            result_id = store.add(sid, record)
        except SessionLimitError as exc:
            raise HTTPException(status_code=409, detail=full_message()) from exc
        return store.get(sid, result_id)

    def model_client(model_id: str | None) -> tuple[LLMClient, str]:
        """T17d: the model for an on-demand call, checked like `ask`."""
        chosen = model_id or registry.default
        try:
            available = registry.available(chosen)
        except KeyError as exc:
            raise HTTPException(status_code=400, detail="Mô hình không hợp lệ") from exc
        if not fake_llm and not available:
            raise HTTPException(status_code=409, detail="Mô hình chưa sẵn sàng")
        llm = llm_factory(chosen) if llm_factory else LiteLLMClient(registry.settings_for(chosen, current))
        return llm, chosen

    def model_failure(error: LLMError, model_id: str, what: str) -> HTTPException:
        message = str(error)
        for value in registry.sensitive_values(model_id, current):
            message = message.replace(value, "[đã ẩn]")
        return HTTPException(status_code=502, detail=f"Mô hình không {what}: {message[:200]}")

    def stored_result(sid: str, rid: str) -> dict[str, object]:
        try:
            return store.get(sid, rid)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy kết quả") from exc

    @app.post("/api/sessions/{sid}/results/{rid}/chart-edit")
    def chart_edit(sid: str, rid: str, request: ChartEditRequest) -> dict[str, object]:
        record = stored_result(sid, rid)
        columns = record.get("columns")
        if record.get("status") != "ok" or record.get("document") or not isinstance(columns, list) or not columns:
            raise HTTPException(status_code=400, detail="Kết quả này không có dữ liệu để vẽ biểu đồ")
        kinds = {str(column["name"]): str(column["kind"]) for column in columns if isinstance(column, dict)}
        base = request.encoding or record.get("encoding") or record.get("chart_spec")
        llm, model_id = model_client(request.model_id)
        try:
            encoding, explanation, _ = edit_chart(
                llm, request.instruction, kinds, base if isinstance(base, dict) else None, bool(record.get("ordered")),
            )
        except ChartEditError as error:
            raise HTTPException(status_code=422, detail=f"Không áp dụng được yêu cầu: {error}") from error
        except LLMError as error:
            raise model_failure(error, model_id, "sửa được biểu đồ") from error
        store.update_fields(sid, rid, {"encoding": encoding})
        return {"id": rid, "encoding": encoding, "explanation": explanation}

    @app.post("/api/sessions/{sid}/results/{rid}/explain")
    def explain(sid: str, rid: str, request: Annotated[ModelChoice | None, Body()] = None) -> dict[str, object]:
        record = stored_result(sid, rid)
        if isinstance(record.get("explanation"), dict):
            return {"id": rid, "explanation": record["explanation"], "cached": True}
        sql = record.get("sql")
        if not isinstance(sql, str) or not sql.strip():
            raise HTTPException(status_code=400, detail="Kết quả này không có SQL để giải thích")
        try:
            schema = workspaces.catalog(str(record.get("workspace_id") or store.workspace_of(sid))).schema_context()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy dữ liệu của kết quả") from exc
        llm, model_id = model_client(request.model_id if request is not None else None)
        tables = record.get("tables_used")
        try:
            output, _ = explain_sql(llm, str(record.get("question", "")), sql, schema,
                                    [str(name) for name in tables] if isinstance(tables, list) else [])
        except LLMError as error:
            raise model_failure(error, model_id, "giải thích được SQL") from error
        explanation = output.model_dump()
        store.update_fields(sid, rid, {"explanation": explanation})
        return {"id": rid, "explanation": explanation, "cached": False}

    @app.get("/api/workspaces/{wid}/starters")
    def starters(wid: str, model_id: str | None = None) -> dict[str, object]:
        try:
            workspaces.get(wid)
            schema = workspaces.catalog(wid).schema_context()
        except KeyError as exc:
            raise workspace_error(exc) from exc
        sha = schema_sha(schema)
        cached = store.get_starters(wid, sha)
        if cached is not None:
            return {"questions": cached, "cached": True}
        llm, chosen = model_client(model_id)
        try:
            questions, _ = suggest_starters(llm, schema)
        except LLMError as error:
            raise model_failure(error, chosen, "gợi ý được câu hỏi") from error
        store.save_starters(wid, sha, chosen, questions)
        return {"questions": questions, "cached": False}

    def hidden(message: str, model_id: str) -> str:
        for value in registry.sensitive_values(model_id, current):
            message = message.replace(value, "[đã ẩn]")
        return message[:300]

    def analyzer(sid: str, workspace_id: str, question_catalog: Catalog, llm: LLMClient,
                 model_id: str) -> Callable[[str], Finding]:
        """T18a: one report step = one stored analysis. No insight call: the report text comes from the facts."""
        step_settings = replace(current, insight=False)

        def analyze(question: str) -> Finding:
            step = Answer(question=question)
            try:
                for _ in Pipeline(question_catalog, llm, step_settings, knowledge).stream_into(step):
                    pass
            except Exception as error:  # noqa: BLE001 - one failed step must not stop the report
                step.error = hidden(f"{type(error).__name__}: {error}", model_id)
            facts = Facts()
            if step.result is not None and step.result.rows and step.document is None and step.error is None:
                facts = compute_facts(step.result, step.plan, question, step.sql or "",
                                       column_meanings(question_catalog.schema_context()))
            step.facts = facts.lines
            record = _answer_record(step, question, model_id, question_catalog.currency())
            record["workspace_id"] = workspace_id
            record["origin"] = "report"
            result_id = store.add(sid, record)
            return Finding(question=question, status=str(record["status"]), facts=facts,
                           session_id=sid, result_id=result_id,
                           table=table_markdown(step.result.columns, step.result.rows) if facts.lines else "")

        return analyze

    def full_message() -> str:
        return f"Phiên đã đủ {store.max_results} kết quả, hãy tạo phiên mới"

    def report_events(answer: Answer, fields: dict[str, object], sid: str, workspace_id: str,
                      question_catalog: Catalog, llm: LLMClient, model_id: str, findings: list[Finding],
                      extra: int | None, page: PageContext | None = None) -> Iterator[str]:
        """Runs the report agent, streams its events and leaves the report fields of the record in `fields`."""
        methods = method_context(knowledge, "report", answer.question) if knowledge is not None and current.knowledge \
            else []
        writer = None
        if llm_factory is None:
            base = registry.settings_for(model_id, current)
            writer = LiteLLMClient(replace(
                base, max_output_tokens=max(base.max_output_tokens, REPORT_MAX_OUTPUT_TOKENS),
                llm_timeout_s=max(base.llm_timeout_s, REPORT_TIMEOUT_S),
            ))
        agent = ReportAgent(llm, question_catalog.schema_context(), methods, current.report_steps, writer)
        analyze = analyzer(sid, workspace_id, question_catalog, llm, model_id)
        try:
            for event in agent.run(answer.question, analyze, findings, extra, page):
                yield _sse(event.type, event.payload)
        finally:  # steps already stored stay listed on the report record, even when the agent stops midway
            answer.usage.add(agent.usage)
            fields.update({"question_type": "report", "report": agent.report, "report_steps": agent.steps})
        if agent.report is None or not (agent.report.get("markdown") or agent.report.get("sections")):
            answer.error = agent.warning or "Không viết được báo cáo"
        elif agent.warning:
            answer.warnings.append(hidden(agent.warning, model_id))

    @app.post("/api/sessions/{sid}/report")
    def page_report(sid: str, request: ReportRequest, http: Request) -> StreamingResponse:
        if not store.has_session(sid):
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên")
        if store.remaining(sid) < min(request.extra, current.report_steps) + 1:
            raise HTTPException(status_code=409, detail=full_message())
        workspace_id = store.workspace_of(sid)
        findings: list[Finding] = []
        for card in request.cards:
            record = None
            if store.owns_result(workspace_id, card.session_id, card.result_id) and \
                    can_use_session(user_of(http), card.session_id):
                record = store.get(card.session_id, card.result_id)
            if record is None or record.get("status") != "ok" or record.get("question_type") == "report":
                raise HTTPException(status_code=400, detail=(
                    f"Kết quả {card.result_id} không dùng được: chỉ chọn kết quả phân tích thành công "
                    "của không gian này"))
            findings.append(finding_from_record(record, card.session_id))
        llm, model_id = model_client(request.model_id)
        question_catalog = workspaces.catalog(workspace_id)
        title = request.page.title.strip() if request.page is not None else ""
        question = request.focus or (f"Báo cáo phân tích trang «{title}»" if title else DEFAULT_REQUEST)

        def stream() -> Iterator[str]:
            answer = Answer(question=question)
            fields: dict[str, object] = {}
            try:
                yield from report_events(answer, fields, sid, workspace_id, question_catalog, llm, model_id,
                                         findings, request.extra, request.page)
            except Exception as error:  # noqa: BLE001 - the SSE contract converts all failures
                answer.error = hidden(f"{type(error).__name__}: {error}", model_id)
                yield _sse("error", {"message": answer.error, "internal": True})
            record = _answer_record(answer, question, model_id, question_catalog.currency())
            record.update(fields)
            record["question_type"] = "report"
            record["workspace_id"] = workspace_id
            try:
                result_id = store.add(sid, record)
            except SessionLimitError:
                yield _sse("error", {"message": full_message(), "internal": False})
                yield _sse("end", {})
                return
            record["id"] = result_id
            yield _sse("answer", record)
            yield _sse("end", {})

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.put("/api/sessions/{sid}/results/{rid}/report")
    def edit_report(sid: str, rid: str, request: ReportEditRequest) -> dict[str, object]:
        record = stored_result(sid, rid)
        old = record.get("report")
        if record.get("question_type") != "report" or not isinstance(old, dict):
            raise HTTPException(status_code=400, detail="Kết quả này không phải báo cáo")
        if old.get("format") == "markdown":  # T60b: the user's text is kept as written; only dead charts go
            if request.markdown is None:
                raise HTTPException(status_code=400, detail="Thiếu nội dung báo cáo")
            refs = [str(chart.get("ref")) for chart in old.get("charts", []) if isinstance(chart, dict)]
            report = {**old, "title": request.title, "markdown": strip_unknown_charts(request.markdown, refs),
                      "source": "user", "edited": True}
            store.update_fields(sid, rid, {"report": report})
            return {**record, "report": report}
        known = {(str(part.get("session_id")), str(part.get("result_id"))): part
                 for part in old.get("sections", []) if isinstance(part, dict)}
        sections = []
        for part in request.sections:
            original = known.get((part.session_id, part.result_id))
            if original is None:
                raise HTTPException(status_code=400, detail="Mục báo cáo trỏ tới kết quả không có trong báo cáo")
            sections.append({**original, "heading": part.heading, "text": part.text, "source": "user"})
        report = {**old, "title": request.title, "context": request.context, "summary": request.summary,
                  "summary_source": "user", "sections": sections, "checks": request.checks,
                  "recommendations": request.recommendations, "limitations": request.limitations, "edited": True}
        store.update_fields(sid, rid, {"report": report})
        return {**record, "report": report}

    @app.post("/api/sessions/{sid}/ask")
    def ask(sid: str, request: AskRequest) -> StreamingResponse:
        if not store.has_session(sid):
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên")
        if store.is_full(sid):
            raise HTTPException(status_code=409, detail=f"Phiên đã đủ {store.max_results} kết quả, hãy tạo phiên mới")
        follow_up: FollowUp | None = None
        if request.parent_id is not None:
            try:
                parent = store.get(sid, request.parent_id)
                columns = parent.get("columns", [])
                if parent.get("status") != "ok" or not parent.get("sql") or not isinstance(columns, list):
                    raise KeyError(request.parent_id)
                follow_up = FollowUp(
                    result_id=request.parent_id,
                    question=str(parent.get("question", "")),
                    sql=str(parent["sql"]),
                    columns=[
                        ColumnRef(name=str(column["name"]), dtype=str(column["duckdb_type"]))
                        for column in columns
                        if isinstance(column, dict) and "name" in column and "duckdb_type" in column
                    ],
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise HTTPException(
                    status_code=400,
                    detail="Chỉ hỏi tiếp được từ một kết quả thành công trong phiên này",
                ) from exc
        model_id = request.model_id or registry.default
        try:
            available = registry.available(model_id)
        except KeyError as exc:
            raise HTTPException(status_code=400, detail="Mô hình không hợp lệ") from exc
        if not fake_llm and not available:
            raise HTTPException(status_code=409, detail="Mô hình chưa sẵn sàng")
        try:
            workspace_id = store.workspace_of(sid)
            question_catalog = workspaces.catalog(workspace_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên") from exc

        def stream() -> Iterator[str]:
            answer = Answer(question=request.question, parent_id=request.parent_id)
            fields: dict[str, object] = {}
            try:
                llm = llm_factory(model_id) if llm_factory else LiteLLMClient(registry.settings_for(model_id, current))
                pipeline = Pipeline(question_catalog, llm, current, knowledge)
                for event in pipeline.stream_into(answer, follow_up, stop_on_report=follow_up is None,
                                                 allow_clarify=not request.no_clarify):
                    converted = _event_payload(event)
                    if converted is not None:
                        yield _sse(event.type, converted)
                if _wants_report(answer):
                    if store.remaining(sid) < current.report_steps + 1:
                        yield _sse("error", {"message": full_message(), "internal": False})
                        yield _sse("end", {})
                        return
                    yield from report_events(answer, fields, sid, workspace_id, question_catalog, llm, model_id,
                                             [], None)
            except Exception as error:  # noqa: BLE001 - the SSE contract converts all failures
                answer.error = hidden(f"{type(error).__name__}: {error}", model_id)
                yield _sse("error", {"message": answer.error, "internal": True})
            record = _answer_record(answer, request.question, model_id, question_catalog.currency())
            record.update(fields)
            record["workspace_id"] = workspace_id
            try:
                result_id = store.add(sid, record)
            except SessionLimitError:
                yield _sse("error", {"message": full_message(), "internal": False})
                yield _sse("end", {})
                return
            record["id"] = result_id
            yield _sse("answer", record)
            yield _sse("end", {})

        return StreamingResponse(stream(), media_type="text/event-stream")

    return app


def _wants_report(answer: Answer) -> bool:
    """The planner classed the question as a report and the pipeline stopped there (T18a)."""
    return (answer.plan is not None and answer.plan.question_type == "report" and answer.sql is None
            and answer.error is None and not answer.attempts)


def _event_payload(event: Event) -> dict[str, object] | None:
    if event.type == "knowledge":
        return {"items": event.payload.get("items", [])}
    if event.type == "schema":
        return {"tables": event.payload.get("tables", [])}
    if event.type == "plan":
        return {
            key: event.payload.get(key)
            for key in ("in_scope", "question_type", "scope_reason", "intent", "answer_shape", "tables", "suggestions")
        }
    if event.type == "stats":
        return {"facts": event.payload.get("facts", [])}
    if event.type == "insight":
        return {key: event.payload.get(key) for key in ("text", "source", "next_questions", "parts", "dropped")}
    if event.type == "document":
        return {"tables": event.payload.get("tables", []), "issues": event.payload.get("issues", 0)}
    if event.type == "sql":
        return {"sql": event.payload.get("sql"), "attempt": event.payload.get("attempt")}
    if event.type == "repair":
        return {
            "sql": event.payload.get("sql"),
            "attempt": event.payload.get("attempt"),
            "error": event.payload.get("error", ""),
        }
    if event.type == "error":
        return {"message": event.payload.get("message", ""), "safety": bool(event.payload.get("safety", False))}
    if event.type == "result":
        return {
            "row_count": event.payload.get("row_count", 0),
            "truncated": event.payload.get("truncated", False),
            "elapsed_ms": event.payload.get("elapsed_ms", 0.0),
        }
    return None


def create_fake_app() -> FastAPI:
    return create_app(fake_llm=True)
