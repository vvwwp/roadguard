"""PostGIS-backed M2 diff execution and auditable artifact export."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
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
from roadguard.diff.engine import (
    DIFF_ENGINE_VERSION,
    DiffResult,
    DiffSettings,
    RoadChange,
    compute_diff,
)
from roadguard.errors import ContractError, ReproducibilityError, StorageError
from roadguard.normalization import NormalizedFeature
from roadguard.storage.database import create_db_engine
from roadguard.storage.models import (
    DatasetVersion,
    DiffRun,
    RoadFeature,
    StudyArea,
)
from roadguard.storage.models import (
    RoadChange as StoredRoadChange,
)

DIFF_RUN_NAMESPACE = UUID("4fc7468c-89c0-414e-aaf1-95063ab78ae8")
DIFF_SCHEMA_VERSION = "m2-diff/v1"


@dataclass(frozen=True)
class _VersionPair:
    baseline_id: UUID
    candidate_id: UUID
    area_id: str
    analysis_crs: str


def diff_run_id(baseline_id: UUID, candidate_id: UUID, settings_sha256: str) -> UUID:
    return uuid5(DIFF_RUN_NAMESPACE, f"{baseline_id}|{candidate_id}|{settings_sha256}")


def _iso_timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _load_pair(connection: Connection, baseline_id: UUID, candidate_id: UUID) -> _VersionPair:
    if baseline_id == candidate_id:
        raise ContractError("baseline and candidate dataset versions must differ")
    statement = (
        select(
            DatasetVersion.id,
            DatasetVersion.study_area_id,
            DatasetVersion.snapshot_at,
            StudyArea.analysis_srid,
        )
        .join(StudyArea, StudyArea.id == DatasetVersion.study_area_id)
        .where(DatasetVersion.id.in_((baseline_id, candidate_id)))
    )
    rows = {row["id"]: row for row in connection.execute(statement).mappings()}
    missing = [
        str(version_id) for version_id in (baseline_id, candidate_id) if version_id not in rows
    ]
    if missing:
        raise ContractError(f"dataset version not found: {', '.join(missing)}")
    baseline = rows[baseline_id]
    candidate = rows[candidate_id]
    if baseline["study_area_id"] != candidate["study_area_id"]:
        raise ContractError("baseline and candidate dataset versions belong to different areas")
    if baseline["snapshot_at"] >= candidate["snapshot_at"]:
        raise ContractError("baseline dataset version must be older than candidate")
    if baseline["analysis_srid"] != candidate["analysis_srid"]:
        raise ReproducibilityError("dataset versions have inconsistent analysis CRS")
    return _VersionPair(
        baseline_id=baseline_id,
        candidate_id=candidate_id,
        area_id=str(baseline["study_area_id"]),
        analysis_crs=f"EPSG:{baseline['analysis_srid']}",
    )


def _load_features(connection: Connection, version_id: UUID) -> list[NormalizedFeature]:
    statement = (
        select(
            RoadFeature.normalized_id,
            RoadFeature.source_id,
            RoadFeature.source_version,
            RoadFeature.valid_from,
            RoadFeature.valid_to,
            RoadFeature.road_class,
            RoadFeature.name,
            RoadFeature.oneway_direction,
            RoadFeature.maxspeed_raw,
            RoadFeature.tags,
            func.ST_AsBinary(RoadFeature.geometry).label("geometry"),
            RoadFeature.length_m,
        )
        .where(RoadFeature.dataset_version_id == version_id)
        .order_by(RoadFeature.source_id)
    )
    return [
        NormalizedFeature(
            normalized_id=str(row["normalized_id"]),
            source_id=str(row["source_id"]),
            source_version=int(row["source_version"]),
            valid_from=_iso_timestamp(row["valid_from"]),
            valid_to=_iso_timestamp(row["valid_to"]),
            road_class=str(row["road_class"]),
            name=None if row["name"] is None else str(row["name"]),
            oneway_direction=str(row["oneway_direction"]),
            maxspeed_raw=None if row["maxspeed_raw"] is None else str(row["maxspeed_raw"]),
            tags=dict(row["tags"]),
            geometry=bytes(row["geometry"]),
            length_m=float(row["length_m"]),
        )
        for row in connection.execute(statement).mappings()
    ]


def _existing_run_matches(connection: Connection, run_id: UUID, result: DiffResult) -> bool:
    existing = (
        connection.execute(
            select(
                DiffRun.settings_sha256,
                DiffRun.settings,
                DiffRun.summary,
                DiffRun.change_count,
            ).where(DiffRun.id == run_id)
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
        or existing["change_count"] != len(result.changes)
    ):
        raise ReproducibilityError(f"diff run metadata mismatch: {run_id}")
    actual_count = connection.execute(
        select(func.count())
        .select_from(StoredRoadChange)
        .where(StoredRoadChange.diff_run_id == run_id)
    ).scalar_one()
    if int(actual_count) != len(result.changes):
        raise ReproducibilityError(f"diff run change count mismatch: {run_id}")
    return True


def _persist_run(
    connection: Connection,
    pair: _VersionPair,
    run_id: UUID,
    result: DiffResult,
) -> bool:
    if _existing_run_matches(connection, run_id, result):
        return False
    connection.execute(
        insert(DiffRun).values(
            id=run_id,
            baseline_version_id=pair.baseline_id,
            candidate_version_id=pair.candidate_id,
            settings_sha256=result.settings_sha256,
            settings=result.settings.contract_dict(),
            summary=result.summary,
            change_count=len(result.changes),
        )
    )
    rows = [
        {
            "id": change.id,
            "diff_run_id": run_id,
            "match_group_id": change.match_group_id,
            "change_type": change.change_type,
            "match_level": change.match_level,
            "match_direction": change.match_direction,
            "baseline_source_ids": list(change.baseline_ids),
            "candidate_source_ids": list(change.candidate_ids),
            "changed_fields": change.changed_fields,
            "hausdorff_distance_m": change.hausdorff_distance_m,
            "length_change_ratio": change.length_change_ratio,
            "grid_cell": change.grid_cell,
            "before_geometry": (
                None
                if change.before_geometry is None
                else WKBElement(change.before_geometry, srid=4326)
            ),
            "after_geometry": (
                None
                if change.after_geometry is None
                else WKBElement(change.after_geometry, srid=4326)
            ),
            "evidence": change.evidence,
        }
        for change in result.changes
    ]
    connection.execute(insert(StoredRoadChange), rows)
    return True


def _properties(change: RoadChange) -> dict[str, Any]:
    return {
        "change_id": str(change.id),
        "match_group_id": str(change.match_group_id),
        "change_type": change.change_type,
        "match_level": change.match_level,
        "match_direction": change.match_direction,
        "baseline_source_ids": list(change.baseline_ids),
        "candidate_source_ids": list(change.candidate_ids),
        "changed_fields": change.changed_fields,
        "hausdorff_distance_m": change.hausdorff_distance_m,
        "length_change_ratio": change.length_change_ratio,
        "grid_cell": change.grid_cell,
        "evidence": change.evidence,
    }


def _geojson_feature(change: RoadChange, geometry: bytes) -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": str(change.id),
        "geometry": mapping(from_wkb(geometry)),
        "properties": _properties(change),
    }


def _display_geometry(change: RoadChange) -> bytes:
    geometry = change.after_geometry or change.before_geometry
    if geometry is None:
        raise ReproducibilityError(f"change has no display geometry: {change.id}")
    return geometry


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _feature_collection(features: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": features}


def _write_artifacts(
    target: Path,
    pair: _VersionPair,
    run_id: UUID,
    result: DiffResult,
) -> None:
    changed = [change for change in result.changes if change.change_type != "unchanged"]
    combined_features = [_geojson_feature(change, _display_geometry(change)) for change in changed]
    before_features = [
        _geojson_feature(change, change.before_geometry)
        for change in changed
        if change.before_geometry is not None
    ]
    after_features = [
        _geojson_feature(change, change.after_geometry)
        for change in changed
        if change.after_geometry is not None
    ]
    _write_json(target / "summary.json", result.summary)
    _write_json(target / "changes.geojson", _feature_collection(combined_features))
    _write_json(target / "changes-before.geojson", _feature_collection(before_features))
    _write_json(target / "changes-after.geojson", _feature_collection(after_features))
    artifact_names = (
        "summary.json",
        "changes.geojson",
        "changes-before.geojson",
        "changes-after.geojson",
    )
    manifest = {
        "schema_version": DIFF_SCHEMA_VERSION,
        "build": build_identity(),
        "run_id": str(run_id),
        "area_id": pair.area_id,
        "analysis_crs": pair.analysis_crs,
        "baseline_version_id": str(pair.baseline_id),
        "candidate_version_id": str(pair.candidate_id),
        "engine_version": DIFF_ENGINE_VERSION,
        "settings": result.settings.as_dict(),
        "settings_sha256": result.settings_sha256,
        "change_count": len(result.changes),
        "exported_change_count": len(changed),
        "artifacts": {name: {"sha256": file_sha256(str(target / name))} for name in artifact_names},
    }
    _write_json(target / "manifest.json", manifest)


def execute_diff(
    baseline_id: UUID,
    candidate_id: UUID,
    out_dir: Path,
    *,
    settings: DiffSettings | None = None,
    database_url: str | None = None,
) -> dict[str, Any]:
    """Compute, persist, and export a deterministic M2 diff run."""
    if out_dir.exists():
        raise ReproducibilityError(f"diff output directory already exists: {out_dir}")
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
        active_settings = settings or DiffSettings()
        run_id = diff_run_id(baseline_id, candidate_id, active_settings.sha256())
        result = compute_diff(
            baseline,
            candidate,
            analysis_crs=pair.analysis_crs,
            settings=active_settings,
            identity=str(run_id),
        )
        _write_artifacts(partial, pair, run_id, result)
        with engine.begin() as connection:
            imported = _persist_run(connection, pair, run_id, result)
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
            "diff execution failed; ensure M2 migrations are applied and inputs are valid"
        ) from exc
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    finally:
        engine.dispose()
