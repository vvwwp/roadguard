"""Read-only FastAPI application for M6 evidence browsing."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import asynccontextmanager
from typing import Any, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from roadguard import __version__
from roadguard.api.errors import ApiNotFoundError, EvidenceUnavailableError
from roadguard.api.repository import (
    list_areas,
    list_changes,
    list_issues,
    list_metrics,
    list_runs,
    list_versions,
    load_run,
    run_detail,
    run_report,
)
from roadguard.api.schemas import FeatureCollection, ItemPage
from roadguard.errors import RoadGuardError, StorageError
from roadguard.storage.database import create_db_engine

ChangeType = Literal[
    "added",
    "removed",
    "geometry_changed",
    "attribute_changed",
    "geometry_and_attribute_changed",
    "split",
    "merge",
]
IssueStage = Literal["validation", "graph"]
Severity = Literal["error", "warning"]
GateStatus = Literal["PASS", "WARN", "FAIL"]


def _database_url(value: str | None) -> str | None:
    return value or os.environ.get("ROADGUARD_DATABASE_URL")


@asynccontextmanager
async def _lifespan(application: FastAPI, database_url: str | None) -> Any:
    engine = create_db_engine(database_url)
    application.state.db_engine = engine
    try:
        yield
    finally:
        engine.dispose()


def _connection(request: Request) -> Iterator[Connection]:
    engine: Engine = request.app.state.db_engine
    try:
        with engine.connect() as connection:
            yield connection
    except SQLAlchemyError as exc:
        raise StorageError("database connection failed") from exc


def _parse_bbox(value: str | None) -> tuple[float, float, float, float] | None:
    if value is None:
        return None
    try:
        parts = tuple(float(item.strip()) for item in value.split(","))
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_bbox",
                "message": "bbox must be min_lon,min_lat,max_lon,max_lat",
            },
        ) from exc
    if len(parts) != 4 or not (parts[0] < parts[2] and parts[1] < parts[3]):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_bbox",
                "message": "bbox must be min_lon,min_lat,max_lon,max_lat",
            },
        )
    return (parts[0], parts[1], parts[2], parts[3])


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


def create_app(database_url: str | None = None) -> FastAPI:
    """Create the API application with a process-wide read-only engine."""

    application = FastAPI(
        title="RoadGuard API",
        version=__version__,
        description="Read-only quality-gate results and GeoJSON evidence.",
        lifespan=lambda app: _lifespan(app, _database_url(database_url)),
    )
    origins = [
        item.strip()
        for item in os.environ.get(
            "ROADGUARD_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if item.strip()
    ]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    @application.exception_handler(ApiNotFoundError)
    async def _not_found(_: Request, exc: ApiNotFoundError) -> JSONResponse:
        return _error_response(404, "not_found", str(exc))

    @application.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "request parameters are invalid",
                    "details": exc.errors(),
                }
            },
        )

    @application.exception_handler(HTTPException)
    async def _http_error(_: Request, exc: HTTPException) -> JSONResponse:
        if isinstance(exc.detail, dict):
            code = str(exc.detail.get("code", "http_error"))
            message = str(exc.detail.get("message", "request failed"))
        else:
            code = "http_error"
            message = str(exc.detail)
        return _error_response(exc.status_code, code, message)

    @application.exception_handler(EvidenceUnavailableError)
    async def _evidence_unavailable(_: Request, exc: EvidenceUnavailableError) -> JSONResponse:
        return _error_response(409, "evidence_unavailable", str(exc))

    @application.exception_handler(StorageError)
    async def _storage_error(_: Request, exc: StorageError) -> JSONResponse:
        return _error_response(503, "storage_unavailable", str(exc))

    @application.exception_handler(RoadGuardError)
    async def _roadguard_error(_: Request, exc: RoadGuardError) -> JSONResponse:
        return _error_response(500, "roadguard_error", str(exc))

    @application.get("/health")
    def health(connection: Connection = Depends(_connection)) -> dict[str, str]:
        try:
            connection.execute(text("SELECT 1"))
            revision = str(
                connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            )
        except SQLAlchemyError as exc:
            raise StorageError("database is not migrated or unavailable") from exc
        return {"status": "ok", "database": "ok", "schema_revision": revision}

    @application.get("/api/areas", response_model=ItemPage)
    def areas(
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
        connection: Connection = Depends(_connection),
    ) -> dict[str, Any]:
        return list_areas(connection, limit=limit, offset=offset)

    @application.get("/api/versions", response_model=ItemPage)
    def versions(
        area_id: str | None = Query(default=None, min_length=1),
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
        connection: Connection = Depends(_connection),
    ) -> dict[str, Any]:
        return list_versions(connection, area_id=area_id, limit=limit, offset=offset)

    @application.get("/api/runs", response_model=ItemPage)
    def runs(
        area_id: str | None = Query(default=None, min_length=1),
        status: GateStatus | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
        connection: Connection = Depends(_connection),
    ) -> dict[str, Any]:
        return list_runs(connection, area_id=area_id, status=status, limit=limit, offset=offset)

    @application.get("/api/runs/{run_id}")
    def run(run_id: UUID, connection: Connection = Depends(_connection)) -> dict[str, Any]:
        return run_detail(load_run(connection, run_id))

    @application.get("/api/runs/{run_id}/changes", response_model=FeatureCollection)
    def changes(
        run_id: UUID,
        bbox: str | None = Query(default=None),
        change_type: list[ChangeType] | None = Query(default=None),
        limit: int = Query(default=200, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
        connection: Connection = Depends(_connection),
    ) -> dict[str, Any]:
        return list_changes(
            connection,
            load_run(connection, run_id),
            bbox=_parse_bbox(bbox),
            change_types=change_type,
            limit=limit,
            offset=offset,
        )

    @application.get("/api/runs/{run_id}/issues", response_model=FeatureCollection)
    def issues(
        run_id: UUID,
        bbox: str | None = Query(default=None),
        stage: list[IssueStage] | None = Query(default=None),
        rule_id: list[str] | None = Query(default=None),
        severity: list[Severity] | None = Query(default=None),
        limit: int = Query(default=200, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
        connection: Connection = Depends(_connection),
    ) -> dict[str, Any]:
        return list_issues(
            connection,
            load_run(connection, run_id),
            bbox=_parse_bbox(bbox),
            stages=stage,
            rule_ids=rule_id,
            severities=severity,
            limit=limit,
            offset=offset,
        )

    @application.get("/api/runs/{run_id}/metrics")
    def metrics(run_id: UUID, connection: Connection = Depends(_connection)) -> dict[str, Any]:
        context = load_run(connection, run_id)
        return {"items": list_metrics(connection, context)}

    @application.get("/api/runs/{run_id}/gate")
    def gate(run_id: UUID, connection: Connection = Depends(_connection)) -> dict[str, Any]:
        return load_run(connection, run_id).gate

    @application.get("/api/runs/{run_id}/report")
    def report(run_id: UUID, connection: Connection = Depends(_connection)) -> dict[str, Any]:
        return run_report(connection, load_run(connection, run_id))

    return application


app = create_app()
