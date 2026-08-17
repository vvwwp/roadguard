"""PostGIS-backed M4 graph analysis and auditable artifact export."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

from geoalchemy2.elements import WKBElement
from shapely import from_wkb  # type: ignore[import-untyped]
from shapely.geometry import mapping  # type: ignore[import-untyped]
from sqlalchemy import func, insert, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from roadguard.build import build_identity
from roadguard.canonical import file_sha256
from roadguard.diff.runner import _load_features, _load_pair
from roadguard.errors import ContractError, ReproducibilityError, StorageError
from roadguard.graph.engine import (
    GRAPH_ENGINE_VERSION,
    GraphAnalysisResult,
    GraphIssue,
    GraphSettings,
    analyze_graph_versions,
)
from roadguard.storage.database import create_db_engine
from roadguard.storage.models import GraphIssue as StoredGraphIssue
from roadguard.storage.models import GraphRun, MetricResult

GRAPH_SCHEMA_VERSION = "m4-graph-analysis/v1"
GRAPH_RUN_NAMESPACE = UUID("09c4b92e-041e-45d2-a8f7-a9ead3a5aa7d")
METRIC_NAMESPACE = UUID("ef7ebf11-0115-4c9f-8891-f8b878390a52")


def graph_run_id(baseline_id: UUID, candidate_id: UUID, settings_sha256: str) -> UUID:
    return uuid5(GRAPH_RUN_NAMESPACE, f"{baseline_id}|{candidate_id}|{settings_sha256}")


def _existing_run_matches(
    connection: Connection, run_id: UUID, result: GraphAnalysisResult
) -> bool:
    existing = (
        connection.execute(
            select(
                GraphRun.settings_sha256,
                GraphRun.settings,
                GraphRun.summary,
                GraphRun.issue_count,
            ).where(GraphRun.id == run_id)
        )
        .mappings()
        .one_or_none()
    )
    if existing is None:
        return False
    if (
        existing["settings_sha256"] != result.settings_sha256
        or existing["settings"] != result.settings.contract_dict()
        or existing["summary"] != result.summary
        or int(existing["issue_count"]) != len(result.issues)
    ):
        raise ReproducibilityError(f"graph run metadata mismatch: {run_id}")
    issue_count = connection.execute(
        select(func.count())
        .select_from(StoredGraphIssue)
        .where(StoredGraphIssue.graph_run_id == run_id)
    ).scalar_one()
    metric_count = connection.execute(
        select(func.count()).select_from(MetricResult).where(MetricResult.graph_run_id == run_id)
    ).scalar_one()
    if int(issue_count) != len(result.issues) or int(metric_count) != len(result.metrics):
        raise ReproducibilityError(f"graph run child record mismatch: {run_id}")
    return True


def _persist_run(
    connection: Connection,
    run_id: UUID,
    baseline_id: UUID,
    candidate_id: UUID,
    result: GraphAnalysisResult,
    diff_run_id: UUID | None,
) -> bool:
    if _existing_run_matches(connection, run_id, result):
        return False
    connection.execute(
        insert(GraphRun).values(
            id=run_id,
            baseline_version_id=baseline_id,
            candidate_version_id=candidate_id,
            diff_run_id=diff_run_id,
            settings_sha256=result.settings_sha256,
            settings=result.settings.contract_dict(),
            summary=result.summary,
            issue_count=len(result.issues),
        )
    )
    if result.issues:
        connection.execute(
            insert(StoredGraphIssue),
            [
                {
                    "id": issue.id,
                    "graph_run_id": run_id,
                    "rule_id": issue.rule_id,
                    "severity": issue.severity,
                    "feature_source_ids": list(issue.feature_source_ids),
                    "message": issue.message,
                    "actual": issue.actual,
                    "expected": issue.expected,
                    "evidence": issue.evidence,
                    "evidence_geometry": (
                        None
                        if issue.evidence_geometry is None
                        else WKBElement(issue.evidence_geometry, srid=4326)
                    ),
                }
                for issue in result.issues
            ],
        )
    connection.execute(
        insert(MetricResult),
        [
            {
                "id": uuid5(METRIC_NAMESPACE, f"{run_id}|{metric.name}"),
                "graph_run_id": run_id,
                "metric_name": metric.name,
                "dimensions": {},
                "value": metric.value,
                "unit": metric.unit,
                "parameters": metric.parameters,
            }
            for metric in result.metrics
        ],
    )
    return True


def _issue_properties(issue: GraphIssue) -> dict[str, Any]:
    return {
        "issue_id": str(issue.id),
        "rule_id": issue.rule_id,
        "severity": issue.severity,
        "feature_source_ids": list(issue.feature_source_ids),
        "message": issue.message,
        "actual": issue.actual,
        "expected": issue.expected,
        "evidence": issue.evidence,
    }


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_artifacts(
    target: Path,
    run_id: UUID,
    area_id: str,
    analysis_crs: str,
    baseline_id: UUID,
    candidate_id: UUID,
    result: GraphAnalysisResult,
) -> None:
    issues_json = [
        {
            **_issue_properties(issue),
            "evidence_geometry_wkb_hex": (
                None if issue.evidence_geometry is None else issue.evidence_geometry.hex()
            ),
        }
        for issue in result.issues
    ]
    issue_features = [
        {
            "type": "Feature",
            "id": str(issue.id),
            "geometry": mapping(from_wkb(issue.evidence_geometry)),
            "properties": _issue_properties(issue),
        }
        for issue in result.issues
        if issue.evidence_geometry is not None
    ]
    metrics = [
        {
            "name": metric.name,
            "value": metric.value,
            "unit": metric.unit,
            "dimensions": {},
            "parameters": metric.parameters,
        }
        for metric in result.metrics
    ]
    _write_json(target / "summary.json", result.summary)
    _write_json(target / "metrics.json", metrics)
    _write_json(target / "samples.json", list(result.samples))
    _write_json(target / "issues.json", issues_json)
    _write_json(
        target / "issues.geojson", {"type": "FeatureCollection", "features": issue_features}
    )
    artifact_names = (
        "summary.json",
        "metrics.json",
        "samples.json",
        "issues.json",
        "issues.geojson",
    )
    manifest = {
        "schema_version": GRAPH_SCHEMA_VERSION,
        "build": build_identity(),
        "run_id": str(run_id),
        "area_id": area_id,
        "analysis_crs": analysis_crs,
        "baseline_version_id": str(baseline_id),
        "candidate_version_id": str(candidate_id),
        "engine_version": GRAPH_ENGINE_VERSION,
        "settings": result.settings.contract_dict()["settings"],
        "settings_sha256": result.settings_sha256,
        "issue_count": len(result.issues),
        "metric_count": len(result.metrics),
        "sample_count": len(result.samples),
        "artifacts": {name: {"sha256": file_sha256(str(target / name))} for name in artifact_names},
    }
    _write_json(target / "manifest.json", manifest)


def execute_graph_analysis(
    baseline_id: UUID,
    candidate_id: UUID,
    out_dir: Path,
    *,
    settings: GraphSettings | None = None,
    database_url: str | None = None,
    diff_run_id: UUID | None = None,
) -> dict[str, Any]:
    """Analyze two imported versions, persist M4 results, and export evidence."""
    if out_dir.exists():
        raise ReproducibilityError(f"graph output directory already exists: {out_dir}")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    partial = out_dir.parent / f".{out_dir.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir()
    engine = create_db_engine(database_url)
    try:
        with engine.connect() as connection:
            pair = _load_pair(connection, baseline_id, candidate_id)
            baseline = _load_features(connection, baseline_id)
            candidate = _load_features(connection, candidate_id)
        active = settings or GraphSettings()
        run_id = graph_run_id(baseline_id, candidate_id, active.sha256())
        result = analyze_graph_versions(
            baseline,
            candidate,
            analysis_crs=pair.analysis_crs,
            settings=active,
            identity=str(run_id),
        )
        _write_artifacts(
            partial,
            run_id,
            pair.area_id,
            pair.analysis_crs,
            baseline_id,
            candidate_id,
            result,
        )
        with engine.begin() as connection:
            imported = _persist_run(
                connection,
                run_id,
                baseline_id,
                candidate_id,
                result,
                diff_run_id,
            )
        partial.rename(out_dir)
        return {
            "id": str(run_id),
            "area_id": pair.area_id,
            "baseline_version_id": str(baseline_id),
            "candidate_version_id": str(candidate_id),
            "imported": imported,
            "out_dir": str(out_dir),
            "summary": result.summary,
        }
    except (ContractError, ReproducibilityError):
        shutil.rmtree(partial, ignore_errors=True)
        raise
    except (OSError, SQLAlchemyError, ValueError) as exc:
        shutil.rmtree(partial, ignore_errors=True)
        raise StorageError(
            "graph analysis failed; ensure M4 migrations are applied and inputs are valid"
        ) from exc
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    finally:
        engine.dispose()
