"""PostGIS query layer for the M6 read-only API."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import and_, case, func, literal, or_, select, union_all
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from roadguard.api.errors import ApiNotFoundError, EvidenceUnavailableError
from roadguard.errors import StorageError
from roadguard.storage.models import (
    DatasetVersion,
    DiffRun,
    GateResult,
    GraphIssue,
    GraphRun,
    MetricResult,
    RoadChange,
    StudyArea,
    ValidationIssue,
    ValidationRun,
)


def _json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return str(value.isoformat()).replace("+00:00", "Z")


def _geometry(value: Any) -> Any:
    return _json(value)


def _page(limit: int, offset: int, total: int) -> dict[str, Any]:
    next_offset = offset + limit if offset + limit < total else None
    return {
        "limit": limit,
        "offset": offset,
        "total": total,
        "next_offset": next_offset,
    }


def _validate_page(limit: int, offset: int) -> None:
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    if offset < 0:
        raise ValueError("offset must be non-negative")


def _area_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "source_crs": row["source_crs"],
        "analysis_srid": row["analysis_srid"],
        "bbox": _geometry(row["bbox"]),
    }


def _version_dict(row: Any) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "area_id": row["area_id"],
        "snapshot_at": _iso(row["snapshot_at"]),
        "source_manifest_sha256": row["source_manifest_sha256"],
        "normalization_contract_sha256": row["normalization_contract_sha256"],
        "content_sha256": row["content_sha256"],
        "parquet_sha256": row["parquet_sha256"],
        "feature_count": row["feature_count"],
        "total_length_m": row["total_length_m"],
        "road_class_counts": row["road_class_counts"],
        "imported_at": _iso(row.get("imported_at")),
    }


def list_areas(connection: Connection, *, limit: int = 100, offset: int = 0) -> dict[str, Any]:
    _validate_page(limit, offset)
    try:
        total = int(connection.execute(select(func.count()).select_from(StudyArea)).scalar_one())
        statement = (
            select(
                StudyArea.id.label("id"),
                StudyArea.name.label("name"),
                StudyArea.source_crs.label("source_crs"),
                StudyArea.analysis_srid.label("analysis_srid"),
                func.ST_AsGeoJSON(StudyArea.bbox).label("bbox"),
            )
            .order_by(StudyArea.id)
            .limit(limit)
            .offset(offset)
        )
        items = [_area_dict(row) for row in connection.execute(statement).mappings()]
        return {"items": items, "page": _page(limit, offset, total)}
    except SQLAlchemyError as exc:
        raise StorageError("database area query failed") from exc


def _version_statement(area_id: str | None = None) -> Any:
    statement = select(
        DatasetVersion.id.label("id"),
        DatasetVersion.study_area_id.label("area_id"),
        DatasetVersion.snapshot_at.label("snapshot_at"),
        DatasetVersion.source_manifest_sha256.label("source_manifest_sha256"),
        DatasetVersion.normalization_contract_sha256.label("normalization_contract_sha256"),
        DatasetVersion.content_sha256.label("content_sha256"),
        DatasetVersion.parquet_sha256.label("parquet_sha256"),
        DatasetVersion.feature_count.label("feature_count"),
        DatasetVersion.total_length_m.label("total_length_m"),
        DatasetVersion.road_class_counts.label("road_class_counts"),
        DatasetVersion.imported_at.label("imported_at"),
    )
    if area_id:
        statement = statement.where(DatasetVersion.study_area_id == area_id)
    return statement


def list_versions(
    connection: Connection,
    *,
    area_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    _validate_page(limit, offset)
    try:
        count_statement = select(func.count()).select_from(DatasetVersion)
        if area_id:
            count_statement = count_statement.where(DatasetVersion.study_area_id == area_id)
        total = int(connection.execute(count_statement).scalar_one())
        statement = (
            _version_statement(area_id)
            .order_by(DatasetVersion.study_area_id, DatasetVersion.snapshot_at, DatasetVersion.id)
            .limit(limit)
            .offset(offset)
        )
        items = [_version_dict(row) for row in connection.execute(statement).mappings()]
        return {"items": items, "page": _page(limit, offset, total)}
    except SQLAlchemyError as exc:
        raise StorageError("database version query failed") from exc


def _run_list_statement(area_id: str | None, status: str | None) -> Any:
    statement = (
        select(
            GateResult.id.label("id"),
            GateResult.status.label("status"),
            GateResult.validation_run_id.label("validation_run_id"),
            GateResult.graph_run_id.label("graph_run_id"),
            GateResult.created_at.label("created_at"),
            case(
                (ValidationRun.diff_run_id == GraphRun.diff_run_id, ValidationRun.diff_run_id),
                else_=None,
            ).label("diff_run_id"),
            ValidationRun.baseline_version_id.label("baseline_version_id"),
            ValidationRun.candidate_version_id.label("candidate_version_id"),
            StudyArea.id.label("area_id"),
            StudyArea.name.label("area_name"),
            DatasetVersion.snapshot_at.label("candidate_snapshot_at"),
            DatasetVersion.feature_count.label("candidate_feature_count"),
            GateResult.summary.label("summary"),
        )
        .select_from(GateResult)
        .join(ValidationRun, ValidationRun.id == GateResult.validation_run_id)
        .join(GraphRun, GraphRun.id == GateResult.graph_run_id)
        .join(DatasetVersion, DatasetVersion.id == ValidationRun.candidate_version_id)
        .join(StudyArea, StudyArea.id == DatasetVersion.study_area_id)
    )
    if area_id:
        statement = statement.where(StudyArea.id == area_id)
    if status:
        statement = statement.where(GateResult.status == status)
    return statement


def _run_dict(row: Any) -> dict[str, Any]:
    summary = row["summary"] or {}
    return {
        "id": str(row["id"]),
        "area_id": row["area_id"],
        "area_name": row["area_name"],
        "status": row["status"],
        "created_at": _iso(row["created_at"]),
        "validation_run_id": str(row["validation_run_id"]),
        "graph_run_id": str(row["graph_run_id"]),
        "diff_run_id": None if row["diff_run_id"] is None else str(row["diff_run_id"]),
        "baseline_version_id": str(row["baseline_version_id"]),
        "candidate_version_id": str(row["candidate_version_id"]),
        "candidate_snapshot_at": _iso(row["candidate_snapshot_at"]),
        "candidate_feature_count": row["candidate_feature_count"],
        "finding_count": summary.get("finding_count", 0),
        "triggered_rule_count": summary.get("triggered_rule_count", 0),
    }


def list_runs(
    connection: Connection,
    *,
    area_id: str | None = None,
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    _validate_page(limit, offset)
    try:
        base = _run_list_statement(area_id, status)
        total = int(
            connection.execute(select(func.count()).select_from(base.subquery())).scalar_one()
        )
        statement = (
            base.order_by(GateResult.created_at.desc(), GateResult.id).limit(limit).offset(offset)
        )
        items = [_run_dict(row) for row in connection.execute(statement).mappings()]
        return {"items": items, "page": _page(limit, offset, total)}
    except SQLAlchemyError as exc:
        raise StorageError("database run query failed") from exc


@dataclass(frozen=True)
class RunContext:
    overview: dict[str, Any]
    gate: dict[str, Any]
    validation: dict[str, Any]
    graph: dict[str, Any]
    diff: dict[str, Any] | None
    baseline: dict[str, Any]
    candidate: dict[str, Any]
    area: dict[str, Any]


def _load_version(connection: Connection, version_id: UUID) -> dict[str, Any]:
    statement = _version_statement().where(DatasetVersion.id == version_id)
    row = connection.execute(statement).mappings().one_or_none()
    if row is None:
        raise StorageError(f"dataset version disappeared: {version_id}")
    return _version_dict(row)


def load_run(connection: Connection, run_id: UUID) -> RunContext:
    try:
        statement = (
            select(
                GateResult.id.label("gate_id"),
                GateResult.status.label("gate_status"),
                GateResult.settings.label("gate_settings"),
                GateResult.settings_sha256.label("gate_settings_sha256"),
                GateResult.triggered_rules.label("triggered_rules"),
                GateResult.summary.label("gate_summary"),
                GateResult.created_at.label("gate_created_at"),
                ValidationRun.id.label("validation_id"),
                ValidationRun.baseline_version_id.label("validation_baseline_id"),
                ValidationRun.candidate_version_id.label("validation_candidate_id"),
                ValidationRun.diff_run_id.label("validation_diff_id"),
                ValidationRun.settings.label("validation_settings"),
                ValidationRun.settings_sha256.label("validation_settings_sha256"),
                ValidationRun.summary.label("validation_summary"),
                ValidationRun.status.label("validation_status"),
                ValidationRun.issue_count.label("validation_issue_count"),
                GraphRun.id.label("graph_id"),
                GraphRun.baseline_version_id.label("graph_baseline_id"),
                GraphRun.candidate_version_id.label("graph_candidate_id"),
                GraphRun.diff_run_id.label("graph_diff_id"),
                GraphRun.settings.label("graph_settings"),
                GraphRun.settings_sha256.label("graph_settings_sha256"),
                GraphRun.summary.label("graph_summary"),
                GraphRun.issue_count.label("graph_issue_count"),
            )
            .select_from(GateResult)
            .join(ValidationRun, ValidationRun.id == GateResult.validation_run_id)
            .join(GraphRun, GraphRun.id == GateResult.graph_run_id)
            .where(GateResult.id == run_id)
        )
        row = connection.execute(statement).mappings().one_or_none()
        if row is None:
            raise ApiNotFoundError(f"run not found: {run_id}")
        if (
            row["validation_baseline_id"] != row["graph_baseline_id"]
            or row["validation_candidate_id"] != row["graph_candidate_id"]
        ):
            raise StorageError(f"run has inconsistent version pair: {run_id}")
        baseline = _load_version(connection, row["validation_baseline_id"])
        candidate = _load_version(connection, row["validation_candidate_id"])
        area_row = (
            connection.execute(
                select(
                    StudyArea.id.label("id"),
                    StudyArea.name.label("name"),
                    StudyArea.source_crs.label("source_crs"),
                    StudyArea.analysis_srid.label("analysis_srid"),
                    func.ST_AsGeoJSON(StudyArea.bbox).label("bbox"),
                ).where(StudyArea.id == candidate["area_id"])
            )
            .mappings()
            .one_or_none()
        )
        if area_row is None:
            raise StorageError(f"study area disappeared: {candidate['area_id']}")
        area = _area_dict(area_row)
        validation = {
            "id": str(row["validation_id"]),
            "status": row["validation_status"],
            "issue_count": row["validation_issue_count"],
            "settings": row["validation_settings"],
            "settings_sha256": row["validation_settings_sha256"],
            "summary": row["validation_summary"],
            "diff_run_id": (
                None if row["validation_diff_id"] is None else str(row["validation_diff_id"])
            ),
        }
        graph = {
            "id": str(row["graph_id"]),
            "issue_count": row["graph_issue_count"],
            "settings": row["graph_settings"],
            "settings_sha256": row["graph_settings_sha256"],
            "summary": row["graph_summary"],
            "diff_run_id": None if row["graph_diff_id"] is None else str(row["graph_diff_id"]),
        }
        gate = {
            "id": str(row["gate_id"]),
            "status": row["gate_status"],
            "created_at": _iso(row["gate_created_at"]),
            "settings": row["gate_settings"],
            "settings_sha256": row["gate_settings_sha256"],
            "triggered_rules": row["triggered_rules"],
            "summary": row["gate_summary"],
            "validation_run_id": str(row["validation_id"]),
            "graph_run_id": str(row["graph_id"]),
        }
        diff_id = (
            row["validation_diff_id"]
            if row["validation_diff_id"] is not None
            and row["validation_diff_id"] == row["graph_diff_id"]
            else None
        )
        diff = None
        if diff_id is not None:
            diff_row = (
                connection.execute(
                    select(
                        DiffRun.id.label("id"),
                        DiffRun.settings.label("settings"),
                        DiffRun.settings_sha256.label("settings_sha256"),
                        DiffRun.summary.label("summary"),
                        DiffRun.change_count.label("change_count"),
                        DiffRun.created_at.label("created_at"),
                        DiffRun.baseline_version_id.label("baseline_version_id"),
                        DiffRun.candidate_version_id.label("candidate_version_id"),
                    ).where(DiffRun.id == diff_id)
                )
                .mappings()
                .one_or_none()
            )
            if diff_row is None:
                raise StorageError(f"diff run disappeared: {diff_id}")
            if (
                diff_row["baseline_version_id"] != row["validation_baseline_id"]
                or diff_row["candidate_version_id"] != row["validation_candidate_id"]
            ):
                raise StorageError(f"diff run has inconsistent version pair: {diff_id}")
            diff = {
                "id": str(diff_row["id"]),
                "settings": diff_row["settings"],
                "settings_sha256": diff_row["settings_sha256"],
                "summary": diff_row["summary"],
                "change_count": diff_row["change_count"],
                "created_at": _iso(diff_row["created_at"]),
            }
        overview = {
            "id": str(row["gate_id"]),
            "area_id": area["id"],
            "area_name": area["name"],
            "status": gate["status"],
            "created_at": gate["created_at"],
            "validation_run_id": validation["id"],
            "graph_run_id": graph["id"],
            "diff_run_id": None if diff_id is None else str(diff_id),
            "baseline_version_id": baseline["id"],
            "candidate_version_id": candidate["id"],
            "candidate_snapshot_at": candidate["snapshot_at"],
            "candidate_feature_count": candidate["feature_count"],
            "finding_count": (gate["summary"] or {}).get("finding_count", 0),
            "triggered_rule_count": (gate["summary"] or {}).get("triggered_rule_count", 0),
        }
        return RunContext(overview, gate, validation, graph, diff, baseline, candidate, area)
    except (ApiNotFoundError, StorageError):
        raise
    except SQLAlchemyError as exc:
        raise StorageError("database run detail query failed") from exc


def _change_statement(
    diff_id: UUID,
    *,
    bbox: tuple[float, float, float, float] | None,
    change_types: Sequence[str],
) -> Any:
    display_geometry = func.ST_AsGeoJSON(
        func.coalesce(RoadChange.after_geometry, RoadChange.before_geometry)
    ).label("geometry")
    statement = select(
        RoadChange.id.label("id"),
        RoadChange.match_group_id.label("match_group_id"),
        RoadChange.change_type.label("change_type"),
        RoadChange.match_level.label("match_level"),
        RoadChange.match_direction.label("match_direction"),
        RoadChange.baseline_source_ids.label("baseline_source_ids"),
        RoadChange.candidate_source_ids.label("candidate_source_ids"),
        RoadChange.changed_fields.label("changed_fields"),
        RoadChange.hausdorff_distance_m.label("hausdorff_distance_m"),
        RoadChange.length_change_ratio.label("length_change_ratio"),
        RoadChange.grid_cell.label("grid_cell"),
        RoadChange.evidence.label("evidence"),
        display_geometry,
    ).where(RoadChange.diff_run_id == diff_id)
    if change_types:
        statement = statement.where(RoadChange.change_type.in_(change_types))
    else:
        statement = statement.where(RoadChange.change_type != "unchanged")
    if bbox is not None:
        envelope = func.ST_MakeEnvelope(*bbox, 4326)
        statement = statement.where(
            or_(
                and_(
                    RoadChange.before_geometry.is_not(None),
                    func.ST_Intersects(RoadChange.before_geometry, envelope),
                ),
                and_(
                    RoadChange.after_geometry.is_not(None),
                    func.ST_Intersects(RoadChange.after_geometry, envelope),
                ),
            )
        )
    return statement


def _change_feature(row: Any) -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": str(row["id"]),
        "geometry": _geometry(row["geometry"]),
        "properties": {
            "change_id": str(row["id"]),
            "match_group_id": str(row["match_group_id"]),
            "change_type": row["change_type"],
            "match_level": row["match_level"],
            "match_direction": row["match_direction"],
            "baseline_source_ids": row["baseline_source_ids"],
            "candidate_source_ids": row["candidate_source_ids"],
            "changed_fields": row["changed_fields"],
            "hausdorff_distance_m": row["hausdorff_distance_m"],
            "length_change_ratio": row["length_change_ratio"],
            "grid_cell": row["grid_cell"],
            "evidence": row["evidence"],
        },
    }


def list_changes(
    connection: Connection,
    context: RunContext,
    *,
    bbox: tuple[float, float, float, float] | None = None,
    change_types: Sequence[str] | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    _validate_page(limit, offset)
    if context.diff is None:
        raise EvidenceUnavailableError("run has no consistently linked diff evidence")
    try:
        filters = _change_statement(
            UUID(context.diff["id"]), bbox=bbox, change_types=change_types or []
        )
        total = int(
            connection.execute(select(func.count()).select_from(filters.subquery())).scalar_one()
        )
        statement = (
            filters.order_by(RoadChange.change_type, RoadChange.id).limit(limit).offset(offset)
        )
        features = [_change_feature(row) for row in connection.execute(statement).mappings()]
        return {
            "type": "FeatureCollection",
            "features": features,
            "page": _page(limit, offset, total),
        }
    except (EvidenceUnavailableError, StorageError):
        raise
    except SQLAlchemyError as exc:
        raise StorageError("database change query failed") from exc


def _issue_statement(
    table: Any,
    run_column: Any,
    run_id: UUID,
    stage: str,
    *,
    bbox: tuple[float, float, float, float] | None,
    rule_ids: Sequence[str],
    severities: Sequence[str],
) -> Any:
    statement = select(
        table.id.label("id"),
        literal(stage).label("stage"),
        table.rule_id.label("rule_id"),
        table.severity.label("severity"),
        table.feature_source_ids.label("feature_source_ids"),
        table.message.label("message"),
        table.actual.label("actual"),
        table.expected.label("expected"),
        table.evidence.label("evidence"),
        func.ST_AsGeoJSON(table.evidence_geometry).label("geometry"),
    ).where(run_column == run_id)
    if rule_ids:
        statement = statement.where(table.rule_id.in_(rule_ids))
    if severities:
        statement = statement.where(table.severity.in_(severities))
    if bbox is not None:
        statement = statement.where(
            and_(
                table.evidence_geometry.is_not(None),
                func.ST_Intersects(table.evidence_geometry, func.ST_MakeEnvelope(*bbox, 4326)),
            )
        )
    return statement


def _issue_feature(row: Any) -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": f"{row['stage']}:{row['id']}",
        "geometry": _geometry(row["geometry"]),
        "properties": {
            "issue_id": str(row["id"]),
            "stage": row["stage"],
            "rule_id": row["rule_id"],
            "severity": row["severity"],
            "feature_source_ids": row["feature_source_ids"],
            "message": row["message"],
            "actual": row["actual"],
            "expected": row["expected"],
            "evidence": row["evidence"],
        },
    }


def list_issues(
    connection: Connection,
    context: RunContext,
    *,
    bbox: tuple[float, float, float, float] | None = None,
    stages: Sequence[str] | None = None,
    rule_ids: Sequence[str] | None = None,
    severities: Sequence[str] | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    _validate_page(limit, offset)
    active_stages = list(stages or ["validation", "graph"])
    if context.validation is None:
        active_stages = [stage for stage in active_stages if stage != "validation"]
    try:
        statements: list[Any] = []
        for stage in active_stages:
            if stage == "validation":
                table: Any = ValidationIssue
                column: Any = ValidationIssue.validation_run_id
                run_id = UUID(context.validation["id"])
            elif stage == "graph":
                table = GraphIssue
                column = GraphIssue.graph_run_id
                run_id = UUID(context.graph["id"])
            else:
                raise ValueError(f"unsupported issue stage: {stage}")
            statements.append(
                _issue_statement(
                    table,
                    column,
                    run_id,
                    stage,
                    bbox=bbox,
                    rule_ids=rule_ids or [],
                    severities=severities or [],
                )
            )
        combined = union_all(*statements).subquery()
        total = int(connection.execute(select(func.count()).select_from(combined)).scalar_one())
        statement = (
            select(combined)
            .order_by(combined.c.stage, combined.c.rule_id, combined.c.severity, combined.c.id)
            .limit(limit)
            .offset(offset)
        )
        features = [_issue_feature(row) for row in connection.execute(statement).mappings()]
        return {
            "type": "FeatureCollection",
            "features": features,
            "page": _page(limit, offset, total),
        }
    except SQLAlchemyError as exc:
        raise StorageError("database issue query failed") from exc


def list_metrics(connection: Connection, context: RunContext) -> list[dict[str, Any]]:
    try:
        statement = (
            select(
                MetricResult.metric_name,
                MetricResult.dimensions,
                MetricResult.value,
                MetricResult.unit,
                MetricResult.parameters,
            )
            .where(MetricResult.graph_run_id == UUID(context.graph["id"]))
            .order_by(MetricResult.metric_name)
        )
        return [
            {
                "name": row["metric_name"],
                "dimensions": row["dimensions"],
                "value": row["value"],
                "unit": row["unit"],
                "parameters": row["parameters"],
            }
            for row in connection.execute(statement).mappings()
        ]
    except SQLAlchemyError as exc:
        raise StorageError("database metric query failed") from exc


def run_detail(context: RunContext) -> dict[str, Any]:
    return {
        **context.overview,
        "area": context.area,
        "baseline": context.baseline,
        "candidate": context.candidate,
        "gate": context.gate,
        "validation": context.validation,
        "graph": context.graph,
        "diff": context.diff,
    }


def run_report(connection: Connection, context: RunContext) -> dict[str, Any]:
    changes = None
    if context.diff is not None:
        changes = list_changes(connection, context, limit=1, offset=0)
    issues = list_issues(connection, context, limit=1, offset=0)
    return {
        "run": run_detail(context),
        "gate": context.gate,
        "validation": context.validation,
        "graph": context.graph,
        "diff": context.diff,
        "metrics": list_metrics(connection, context),
        "counts": {
            "changes": None if changes is None else changes["page"]["total"],
            "issues": issues["page"]["total"],
            "validation_issues": context.validation["issue_count"],
            "graph_issues": context.graph["issue_count"],
        },
    }
