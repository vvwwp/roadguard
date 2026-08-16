"""Read-only M1 queries shared by the CLI and future API layers."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from roadguard.errors import StorageError
from roadguard.storage.database import create_db_engine
from roadguard.storage.models import DatasetVersion, RoadFeature


def _feature_dict(row: dict[str, Any]) -> dict[str, Any]:
    result = dict(row)
    geometry = result.get("geometry")
    if isinstance(geometry, str):
        result["geometry"] = json.loads(geometry)
    return result


def _version_dict(version: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(version["id"]),
        "area_id": version["study_area_id"],
        "snapshot_at": version["snapshot_at"].isoformat().replace("+00:00", "Z"),
        "source_manifest_sha256": version["source_manifest_sha256"],
        "normalization_contract_sha256": version["normalization_contract_sha256"],
        "content_sha256": version["content_sha256"],
        "parquet_sha256": version["parquet_sha256"],
        "feature_count": version["feature_count"],
        "total_length_m": version["total_length_m"],
        "road_class_counts": version["road_class_counts"],
    }


def list_versions(
    database_url: str | None = None, area_id: str | None = None
) -> list[dict[str, Any]]:
    engine = create_db_engine(database_url)
    try:
        with engine.connect() as connection:
            statement = select(
                DatasetVersion.id,
                DatasetVersion.study_area_id,
                DatasetVersion.snapshot_at,
                DatasetVersion.source_manifest_sha256,
                DatasetVersion.normalization_contract_sha256,
                DatasetVersion.content_sha256,
                DatasetVersion.parquet_sha256,
                DatasetVersion.feature_count,
                DatasetVersion.total_length_m,
                DatasetVersion.road_class_counts,
            ).order_by(DatasetVersion.study_area_id, DatasetVersion.snapshot_at)
            if area_id:
                statement = statement.where(DatasetVersion.study_area_id == area_id)
            return [
                _version_dict(dict(version)) for version in connection.execute(statement).mappings()
            ]
    except SQLAlchemyError as exc:
        raise StorageError("database version query failed") from exc
    finally:
        engine.dispose()


def get_feature(
    version_id: UUID, source_id: str, database_url: str | None = None
) -> dict[str, Any] | None:
    engine = create_db_engine(database_url)
    try:
        with engine.connect() as connection:
            statement = (
                select(
                    RoadFeature.normalized_id,
                    RoadFeature.source_id,
                    RoadFeature.source_version,
                    RoadFeature.road_class,
                    RoadFeature.name,
                    RoadFeature.oneway_direction,
                    RoadFeature.maxspeed_raw,
                    RoadFeature.tags,
                    RoadFeature.length_m,
                    func.ST_AsGeoJSON(RoadFeature.geometry).label("geometry"),
                )
                .where(RoadFeature.dataset_version_id == version_id)
                .where(RoadFeature.source_id == source_id)
            )
            row = connection.execute(statement).mappings().one_or_none()
            return None if row is None else _feature_dict(dict(row))
    except SQLAlchemyError as exc:
        raise StorageError("database feature query failed") from exc
    finally:
        engine.dispose()


def query_features(
    version_id: UUID,
    *,
    bbox: Sequence[float] | None = None,
    road_class: str | None = None,
    limit: int = 100,
    offset: int = 0,
    database_url: str | None = None,
) -> list[dict[str, Any]]:
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    if offset < 0:
        raise ValueError("offset must be non-negative")
    engine = create_db_engine(database_url)
    try:
        with engine.connect() as connection:
            statement = (
                select(
                    RoadFeature.normalized_id,
                    RoadFeature.source_id,
                    RoadFeature.source_version,
                    RoadFeature.road_class,
                    RoadFeature.name,
                    RoadFeature.oneway_direction,
                    RoadFeature.maxspeed_raw,
                    RoadFeature.tags,
                    RoadFeature.length_m,
                    func.ST_AsGeoJSON(RoadFeature.geometry).label("geometry"),
                )
                .where(RoadFeature.dataset_version_id == version_id)
                .order_by(RoadFeature.normalized_id)
                .limit(limit)
                .offset(offset)
            )
            if road_class:
                statement = statement.where(RoadFeature.road_class == road_class)
            if bbox is not None:
                if len(bbox) != 4:
                    raise ValueError("bbox must contain min_lon,min_lat,max_lon,max_lat")
                statement = statement.where(
                    func.ST_Intersects(
                        RoadFeature.geometry,
                        func.ST_MakeEnvelope(bbox[0], bbox[1], bbox[2], bbox[3], 4326),
                    )
                )
            return [_feature_dict(dict(row)) for row in connection.execute(statement).mappings()]
    except ValueError:
        raise
    except SQLAlchemyError as exc:
        raise StorageError("database spatial feature query failed") from exc
    finally:
        engine.dispose()
