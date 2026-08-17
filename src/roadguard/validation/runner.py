"""PostGIS-backed M3 validation execution and auditable artifact export."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, replace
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
from roadguard.storage.database import create_db_engine
from roadguard.storage.models import (
    StudyArea,
    ValidationRun,
)
from roadguard.storage.models import (
    ValidationIssue as StoredValidationIssue,
)
from roadguard.validation.rules import (
    VALIDATION_ENGINE_VERSION,
    ValidationIssue,
    ValidationResult,
    ValidationSettings,
    validate_features,
)

VALIDATION_SCHEMA_VERSION = "m3-validation/v1"
VALIDATION_RUN_NAMESPACE = UUID("0e1c17b1-35f6-442d-95d5-f14cc0a1003c")


def validation_run_id(baseline_id: UUID, candidate_id: UUID, settings_sha256: str) -> UUID:
    return uuid5(VALIDATION_RUN_NAMESPACE, f"{baseline_id}|{candidate_id}|{settings_sha256}")


@dataclass(frozen=True)
class _ValidationContext:
    baseline_id: UUID
    candidate_id: UUID
    area_id: str
    analysis_crs: str
    study_bbox: tuple[float, float, float, float]


def _load_context(
    connection: Connection, baseline_id: UUID, candidate_id: UUID
) -> _ValidationContext:
    pair = _load_pair(connection, baseline_id, candidate_id)
    row = (
        connection.execute(
            select(func.ST_AsGeoJSON(StudyArea.bbox).label("bbox")).where(
                StudyArea.id == pair.area_id
            )
        )
        .mappings()
        .one()
    )
    geometry = json.loads(str(row["bbox"]))
    coordinates = geometry["coordinates"][0]
    lons = [float(point[0]) for point in coordinates]
    lats = [float(point[1]) for point in coordinates]
    return _ValidationContext(
        baseline_id=baseline_id,
        candidate_id=candidate_id,
        area_id=pair.area_id,
        analysis_crs=pair.analysis_crs,
        study_bbox=(min(lons), min(lats), max(lons), max(lats)),
    )


def _existing_run_matches(connection: Connection, run_id: UUID, result: ValidationResult) -> bool:
    existing = (
        connection.execute(
            select(
                ValidationRun.settings_sha256,
                ValidationRun.settings,
                ValidationRun.summary,
                ValidationRun.issue_count,
            ).where(ValidationRun.id == run_id)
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
        or existing["issue_count"] != len(result.issues)
    ):
        raise ReproducibilityError(f"validation run metadata mismatch: {run_id}")
    actual_count = connection.execute(
        select(func.count())
        .select_from(StoredValidationIssue)
        .where(StoredValidationIssue.validation_run_id == run_id)
    ).scalar_one()
    if int(actual_count) != len(result.issues):
        raise ReproducibilityError(f"validation issue count mismatch: {run_id}")
    return True


def _status(result: ValidationResult) -> str:
    if any(issue.severity == "error" for issue in result.issues):
        return "FAIL"
    if result.issues:
        return "WARN"
    return "PASS"


def _persist_run(
    connection: Connection,
    context: _ValidationContext,
    run_id: UUID,
    result: ValidationResult,
    diff_run_id: UUID | None,
) -> bool:
    if _existing_run_matches(connection, run_id, result):
        return False
    connection.execute(
        insert(ValidationRun).values(
            id=run_id,
            baseline_version_id=context.baseline_id,
            candidate_version_id=context.candidate_id,
            diff_run_id=diff_run_id,
            settings_sha256=result.settings_sha256,
            settings=result.settings.contract_dict(),
            summary=result.summary,
            status=_status(result),
            issue_count=len(result.issues),
        )
    )
    rows = [
        {
            "id": issue.id,
            "validation_run_id": run_id,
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
    ]
    if rows:
        connection.execute(insert(StoredValidationIssue), rows)
    return True


def _issue_properties(issue: ValidationIssue) -> dict[str, Any]:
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
    context: _ValidationContext,
    run_id: UUID,
    result: ValidationResult,
) -> None:
    issues_json = []
    for issue in result.issues:
        issues_json.append(
            {
                **_issue_properties(issue),
                "evidence_geometry_wkb_hex": (
                    None if issue.evidence_geometry is None else issue.evidence_geometry.hex()
                ),
            }
        )
    issue_features = [
        {
            "type": "Feature",
            "id": str(issue.id),
            "geometry": (
                None
                if issue.evidence_geometry is None
                else mapping(from_wkb(issue.evidence_geometry))
            ),
            "properties": _issue_properties(issue),
        }
        for issue in result.issues
        if issue.evidence_geometry is not None
    ]
    _write_json(target / "summary.json", result.summary)
    _write_json(target / "issues.json", issues_json)
    _write_json(
        target / "issues.geojson",
        {"type": "FeatureCollection", "features": issue_features},
    )
    artifact_names = ("summary.json", "issues.json", "issues.geojson")
    manifest = {
        "schema_version": VALIDATION_SCHEMA_VERSION,
        "build": build_identity(),
        "run_id": str(run_id),
        "area_id": context.area_id,
        "analysis_crs": context.analysis_crs,
        "study_bbox": list(context.study_bbox),
        "baseline_version_id": str(context.baseline_id),
        "candidate_version_id": str(context.candidate_id),
        "engine_version": VALIDATION_ENGINE_VERSION,
        "settings": result.settings.contract_dict()["settings"],
        "settings_sha256": result.settings_sha256,
        "status": _status(result),
        "issue_count": len(result.issues),
        "artifacts": {name: {"sha256": file_sha256(str(target / name))} for name in artifact_names},
    }
    _write_json(target / "manifest.json", manifest)


def execute_validation(
    baseline_id: UUID,
    candidate_id: UUID,
    out_dir: Path,
    *,
    settings: ValidationSettings | None = None,
    database_url: str | None = None,
    diff_run_id: UUID | None = None,
) -> dict[str, Any]:
    """Validate two imported versions, persist issues, and export evidence."""
    if out_dir.exists():
        raise ReproducibilityError(f"validation output directory already exists: {out_dir}")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    partial = out_dir.parent / f".{out_dir.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir()
    engine = create_db_engine(database_url)
    try:
        with engine.connect() as connection:
            context = _load_context(connection, baseline_id, candidate_id)
            baseline = _load_features(connection, baseline_id)
            candidate = _load_features(connection, candidate_id)
        active = settings or ValidationSettings()
        result = validate_features(
            baseline,
            candidate,
            analysis_crs=context.analysis_crs,
            settings=active,
            study_bbox=context.study_bbox,
        )
        run_id = validation_run_id(baseline_id, candidate_id, result.settings_sha256)
        result = replace(
            result,
            issues=tuple(
                replace(
                    issue,
                    id=uuid5(VALIDATION_RUN_NAMESPACE, f"{run_id}|{issue.id}"),
                )
                for issue in result.issues
            ),
        )
        _write_artifacts(partial, context, run_id, result)
        with engine.begin() as connection:
            imported = _persist_run(connection, context, run_id, result, diff_run_id)
        partial.rename(out_dir)
        return {
            "id": str(run_id),
            "area_id": context.area_id,
            "baseline_version_id": str(baseline_id),
            "candidate_version_id": str(candidate_id),
            "imported": imported,
            "out_dir": str(out_dir),
            "status": _status(result),
            "summary": result.summary,
        }
    except (ContractError, ReproducibilityError):
        shutil.rmtree(partial, ignore_errors=True)
        raise
    except (OSError, SQLAlchemyError, ValueError) as exc:
        shutil.rmtree(partial, ignore_errors=True)
        raise StorageError(
            "validation execution failed; ensure M3 migrations are applied and inputs are valid"
        ) from exc
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    finally:
        engine.dispose()
