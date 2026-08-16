"""Transactional, deterministic import of M1 normalized snapshots."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

from geoalchemy2.elements import WKBElement
from geoalchemy2.shape import from_shape
from shapely.geometry import Polygon  # type: ignore[import-untyped]
from sqlalchemy import func, insert, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from roadguard.canonical import file_sha256
from roadguard.errors import ContractError, ReproducibilityError, StorageError
from roadguard.normalization import (
    NORMALIZATION_SCHEMA_VERSION,
    NormalizedFeature,
    normalized_content_sha256,
    read_normalized_parquet,
)
from roadguard.storage.database import create_db_engine
from roadguard.storage.models import DatasetVersion, RoadFeature, StudyArea

DATASET_NAMESPACE = UUID("d879cc41-3ac3-4b45-9d98-79c9df6b2f7a")


def dataset_version_id(
    area_id: str, snapshot_at: str, normalization_sha256: str, content_sha256: str
) -> UUID:
    identity = f"{area_id}|{snapshot_at}|{normalization_sha256}|{content_sha256}"
    return uuid5(DATASET_NAMESPACE, identity)


def _timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractError(f"invalid normalized timestamp: {value}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ContractError(f"normalized timestamp has no offset: {value}")
    return parsed.astimezone(UTC)


def _contract_hash(contract: Mapping[str, Any]) -> str:
    payload = json.dumps(
        contract, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _load_manifest(normalized_dir: Path) -> dict[str, Any]:
    path = normalized_dir / "manifest.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read normalized manifest {path}: {exc}") from exc
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != NORMALIZATION_SCHEMA_VERSION
    ):
        raise ContractError("unsupported normalized manifest schema")
    source = manifest.get("source")
    area = manifest.get("area")
    contract = manifest.get("contract")
    versions = manifest.get("versions")
    if not isinstance(source, dict) or not isinstance(area, dict):
        raise ContractError("normalized manifest is missing source or area")
    if not isinstance(contract, dict) or not isinstance(versions, dict):
        raise ContractError("normalized manifest is missing contract or versions")
    if _contract_hash(contract) != manifest.get("contract_sha256"):
        raise ReproducibilityError("normalization contract hash mismatch")
    source_manifest = (normalized_dir / str(source.get("manifest_path", ""))).resolve()
    if not source_manifest.is_file():
        raise ContractError(f"source M0 manifest does not exist: {source_manifest}")
    if file_sha256(str(source_manifest)) != source.get("manifest_sha256"):
        raise ReproducibilityError(f"source M0 manifest hash mismatch: {source_manifest}")
    return manifest


def _load_version(
    normalized_dir: Path, version_name: str, metadata: Mapping[str, Any]
) -> tuple[list[NormalizedFeature], dict[str, Any]]:
    path = normalized_dir / str(metadata.get("path", ""))
    if not path.is_file():
        raise ContractError(f"normalized parquet does not exist: {path}")
    if file_sha256(str(path)) != metadata.get("file_sha256"):
        raise ReproducibilityError(f"normalized parquet hash mismatch: {path}")
    features = read_normalized_parquet(path)
    content_hash = normalized_content_sha256(features)
    if content_hash != metadata.get("content_sha256"):
        raise ReproducibilityError(f"normalized content hash mismatch: {path}")
    if len(features) != metadata.get("feature_count"):
        raise ReproducibilityError(f"normalized feature count mismatch: {path}")
    classes: dict[str, int] = {}
    for feature in features:
        classes[feature.road_class] = classes.get(feature.road_class, 0) + 1
    if classes != metadata.get("road_class_counts"):
        raise ReproducibilityError(f"normalized road class counts mismatch: {path}")
    total_length = math.fsum(feature.length_m for feature in features)
    if not math.isclose(total_length, float(metadata.get("total_length_m", -1)), abs_tol=1e-9):
        raise ReproducibilityError(f"normalized length metric mismatch: {path}")
    return features, {
        "name": version_name,
        "path": path,
        "parquet_sha256": str(metadata["file_sha256"]),
        "content_sha256": content_hash,
        "timestamp": _timestamp(str(metadata["timestamp"])),
        "feature_count": len(features),
        "total_length_m": total_length,
        "road_class_counts": classes,
    }


def _ensure_area(connection: Connection, area: Mapping[str, Any]) -> None:
    area_id = str(area["id"])
    bbox = area.get("bbox")
    if not isinstance(bbox, list) or len(bbox) != 4:
        raise ContractError("normalized area bbox must contain four values")
    existing = (
        connection.execute(
            select(
                StudyArea.id,
                StudyArea.name,
                StudyArea.source_crs,
                StudyArea.analysis_srid,
            ).where(StudyArea.id == area_id)
        )
        .mappings()
        .one_or_none()
    )
    if existing is None:
        polygon = Polygon(
            [
                (float(bbox[0]), float(bbox[1])),
                (float(bbox[2]), float(bbox[1])),
                (float(bbox[2]), float(bbox[3])),
                (float(bbox[0]), float(bbox[3])),
                (float(bbox[0]), float(bbox[1])),
            ]
        )
        connection.execute(
            insert(StudyArea).values(
                id=area_id,
                name=str(area["name"]),
                bbox=from_shape(polygon, srid=4326),
                source_crs=str(area["source_crs"]),
                analysis_srid=int(str(area["analysis_crs"]).split(":", 1)[1]),
            )
        )
        return
    expected_srid = int(str(area["analysis_crs"]).split(":", 1)[1])
    if (
        existing["name"] != area["name"]
        or existing["source_crs"] != area["source_crs"]
        or existing["analysis_srid"] != expected_srid
    ):
        raise ReproducibilityError(f"study area metadata mismatch: {area_id}")


def _existing_version_matches(
    connection: Connection, version_id: UUID, metadata: Mapping[str, Any]
) -> bool:
    existing = (
        connection.execute(
            select(
                DatasetVersion.snapshot_at,
                DatasetVersion.source_manifest_sha256,
                DatasetVersion.normalization_contract_sha256,
                DatasetVersion.content_sha256,
                DatasetVersion.parquet_sha256,
                DatasetVersion.feature_count,
                DatasetVersion.total_length_m,
                DatasetVersion.road_class_counts,
            ).where(DatasetVersion.id == version_id)
        )
        .mappings()
        .one_or_none()
    )
    if existing is None:
        return False
    fields_match = (
        existing["snapshot_at"] == metadata["timestamp"]
        and existing["normalization_contract_sha256"] == metadata["contract_sha256"]
        and existing["content_sha256"] == metadata["content_sha256"]
        and existing["parquet_sha256"] == metadata["parquet_sha256"]
        and existing["feature_count"] == metadata["feature_count"]
        and math.isclose(existing["total_length_m"], metadata["total_length_m"], abs_tol=1e-9)
        and existing["road_class_counts"] == metadata["road_class_counts"]
    )
    if not fields_match:
        raise ReproducibilityError(f"dataset version metadata mismatch: {version_id}")
    actual_count = connection.execute(
        select(func.count())
        .select_from(RoadFeature)
        .where(RoadFeature.dataset_version_id == version_id)
    ).scalar_one()
    if int(actual_count) != int(metadata["feature_count"]):
        raise ReproducibilityError(f"dataset version feature count mismatch: {version_id}")
    return True


def _insert_version(
    connection: Connection,
    area_id: str,
    version_id: UUID,
    metadata: Mapping[str, Any],
    contract_sha256: str,
    source_manifest_sha256: str,
    features: list[NormalizedFeature],
) -> None:
    connection.execute(
        insert(DatasetVersion).values(
            id=version_id,
            study_area_id=area_id,
            snapshot_at=metadata["timestamp"],
            source_manifest_sha256=source_manifest_sha256,
            normalization_contract_sha256=contract_sha256,
            content_sha256=metadata["content_sha256"],
            parquet_sha256=metadata["parquet_sha256"],
            feature_count=metadata["feature_count"],
            total_length_m=metadata["total_length_m"],
            road_class_counts=metadata["road_class_counts"],
        )
    )
    rows = [
        {
            "dataset_version_id": version_id,
            "normalized_id": feature.normalized_id,
            "source_id": feature.source_id,
            "source_version": feature.source_version,
            "valid_from": _timestamp(feature.valid_from),
            "valid_to": _timestamp(feature.valid_to),
            "road_class": feature.road_class,
            "name": feature.name,
            "oneway_direction": feature.oneway_direction,
            "maxspeed_raw": feature.maxspeed_raw,
            "tags": feature.tags,
            "geometry": WKBElement(feature.geometry, srid=4326),
            "length_m": feature.length_m,
        }
        for feature in features
    ]
    connection.execute(insert(RoadFeature), rows)


def load_normalized(normalized_dir: Path, database_url: str | None = None) -> dict[str, Any]:
    """Validate and atomically import both normalized snapshots."""
    manifest = _load_manifest(normalized_dir)
    area = manifest["area"]
    source_manifest_sha256 = str(manifest["source"]["manifest_sha256"])
    contract_sha256 = str(manifest["contract_sha256"])
    loaded: dict[str, tuple[list[NormalizedFeature], dict[str, Any]]] = {}
    for version_name in ("baseline", "candidate"):
        metadata = manifest["versions"].get(version_name)
        if not isinstance(metadata, dict):
            raise ContractError(f"normalized manifest has no {version_name} version")
        loaded[version_name] = _load_version(normalized_dir, version_name, metadata)

    engine = create_db_engine(database_url)
    result: dict[str, Any] = {"area_id": area["id"], "versions": {}}
    try:
        with engine.begin() as connection:
            _ensure_area(connection, area)
            for version_name in ("baseline", "candidate"):
                features, metadata = loaded[version_name]
                version_id = dataset_version_id(
                    str(area["id"]),
                    str(manifest["versions"][version_name]["timestamp"]),
                    contract_sha256,
                    str(metadata["content_sha256"]),
                )
                metadata = {
                    **metadata,
                    "source_manifest_sha256": source_manifest_sha256,
                    "contract_sha256": contract_sha256,
                }
                imported = not _existing_version_matches(connection, version_id, metadata)
                if imported:
                    _insert_version(
                        connection,
                        str(area["id"]),
                        version_id,
                        metadata,
                        contract_sha256,
                        source_manifest_sha256,
                        features,
                    )
                result["versions"][version_name] = {
                    "id": str(version_id),
                    "imported": imported,
                    "feature_count": metadata["feature_count"],
                    "total_length_m": metadata["total_length_m"],
                }
    except (ContractError, ReproducibilityError):
        raise
    except SQLAlchemyError as exc:
        raise StorageError(
            "database import failed; ensure migrations are applied and PostGIS is available"
        ) from exc
    finally:
        engine.dispose()
    return result
