from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated

from fastapi import FastAPI, HTTPException, Path, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from viqa.api.devfake import ScriptedLLM
from viqa.api.models import ModelRegistry
from viqa.api.serialize import column_kind, computed_columns, jsonable
from viqa.api.store import ResultStore
from viqa.bench.linking import extract_schema_refs
from viqa.catalog import Catalog
from viqa.config import Settings
from viqa.contracts import Answer, Event
from viqa.executor import execute
from viqa.llm import LiteLLMClient, LLMClient
from viqa.manifest import load_manifest
from viqa.pipeline import Pipeline


class AskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=1000)
    model_id: str | None = None


def _dataset(catalog: Catalog) -> str:
    dataset = catalog.manifest.get("dataset", {})
    return str(dataset.get("name", "")) if isinstance(dataset, dict) else ""


def _json_rows(rows: list[list[object]]) -> list[list[object]]:
    return [[jsonable(value) for value in row] for row in rows]


def _is_ordered(sql: str) -> bool:
    try:
        tree = parse_one(sql, read="duckdb")
    except (ParseError, ValueError):
        return False
    return isinstance(tree, (exp.Select, exp.SetOperation)) and tree.args.get("order") is not None


def _sse(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _answer_record(answer: Answer, question: str, model_id: str) -> dict[str, object]:
    result = answer.result
    sql = answer.sql or (answer.attempts[-1].sql if answer.attempts else None)
    blocked = bool(answer.attempts and answer.attempts[-1].safety_rejected)
    if blocked:
        status = "blocked"
    elif answer.error:
        status = "error"
    elif answer.plan is not None and not answer.plan.in_scope:
        status = "out_of_scope"
    elif result and result.row_count == 0:
        status = "empty"
    else:
        status = "ok"
    refs = extract_schema_refs(sql) if sql else None
    table_names = sorted(refs[0]) if refs else []
    columns: list[dict[str, object]] = []
    rows: list[list[object]] = []
    row_count = 0
    truncated = False
    if result is not None:
        computed = computed_columns(sql or "", len(result.columns))
        columns = [
            {
                "name": name,
                "duckdb_type": dtype,
                "kind": column_kind(dtype),
                "computed": is_computed,
            }
            for name, dtype, is_computed in zip(result.columns, result.column_types, computed, strict=True)
        ]
        rows = _json_rows(result.rows)
        row_count = result.row_count
        truncated = result.truncated
    return {
        "id": "",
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
        "warnings": list(answer.warnings),
        "timings_ms": dict(answer.timings_ms),
        "usage": answer.usage.model_dump(mode="json"),
    }


def create_app(
    settings: Settings | None = None,
    *,
    catalog: Catalog | None = None,
    llm_factory: Callable[[str], LLMClient] | None = None,
    registry: ModelRegistry | None = None,
    fake_llm: bool = False,
    fake_scripts: Mapping[str, Sequence[str]] | None = None,
) -> FastAPI:
    current = settings or Settings()
    owns_catalog = catalog is None
    if catalog is None:
        catalog = Catalog(current.db_path, manifest=load_manifest(current.manifest_path))
    if registry is None:
        registry = ModelRegistry.load(current.models_path)
    store = ResultStore()
    if fake_llm and llm_factory is None:
        def make_scripted(_: str) -> ScriptedLLM:
            return ScriptedLLM(fake_scripts)

        llm_factory = make_scripted

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if owns_catalog:
                catalog.close()

    app = FastAPI(title="ViQA API", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(current.cors_origins),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "dataset": _dataset(catalog),
            "tables": len(catalog.table_names()),
            "fake_llm": fake_llm,
        }

    @app.get("/api/schema")
    def schema() -> dict[str, object]:
        context = catalog.schema_context()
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
            "foreign_keys": [foreign_key.model_dump(mode="json") for foreign_key in context.foreign_keys],
        }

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

    @app.post("/api/sessions")
    def create_session() -> dict[str, str]:
        return {"session_id": store.create_session()}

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

    @app.post("/api/sessions/{sid}/ask")
    def ask(sid: str, request: AskRequest) -> StreamingResponse:
        if not store.has_session(sid):
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên")
        model_id = request.model_id or registry.default
        try:
            available = registry.available(model_id)
        except KeyError as exc:
            raise HTTPException(status_code=400, detail="Mô hình không hợp lệ") from exc
        if not fake_llm and not available:
            raise HTTPException(status_code=409, detail="Mô hình chưa sẵn sàng")

        def stream() -> Iterator[str]:
            answer = Answer(question=request.question)
            try:
                llm = llm_factory(model_id) if llm_factory else LiteLLMClient(registry.settings_for(model_id, current))
                for event in Pipeline(catalog, llm, current).stream_into(answer):
                    converted = _event_payload(event)
                    if converted is not None:
                        yield _sse(event.type, converted)
            except Exception as error:  # noqa: BLE001 - the SSE contract converts all failures
                message = f"{type(error).__name__}: {error}"
                for value in registry.sensitive_values(model_id, current):
                    message = message.replace(value, "[đã ẩn]")
                answer.error = message[:300]
                yield _sse("error", {"message": answer.error, "internal": True})
            record = _answer_record(answer, request.question, model_id)
            result_id = store.add(sid, record)
            record["id"] = result_id
            yield _sse("answer", record)
            yield _sse("end", {})

        return StreamingResponse(stream(), media_type="text/event-stream")

    return app


def _event_payload(event: Event) -> dict[str, object] | None:
    if event.type == "schema":
        return {"tables": event.payload.get("tables", [])}
    if event.type == "plan":
        return {
            key: event.payload.get(key)
            for key in ("in_scope", "scope_reason", "intent", "answer_shape", "tables")
        }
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
