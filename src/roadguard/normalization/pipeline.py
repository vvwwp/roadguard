"""Deterministic M1 normalization from immutable M0 GeoJSON snapshots."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
from pyproj import Transformer
from shapely.errors import GEOSException  # type: ignore[import-untyped]
from shapely.geometry import LineString, shape  # type: ignore[import-untyped]
from shapely.ops import transform  # type: ignore[import-untyped]

from roadguard.build import build_identity
from roadguard.canonical import canonical_sha256, file_sha256
from roadguard.config import M0Config
from roadguard.errors import ContractError, ReproducibilityError
from roadguard.geojson import load_feature_collection

NORMALIZATION_SCHEMA_VERSION = "m1-normalization/v1"
_NORMALIZED_COLUMNS = (
    "normalized_id",
    "source_id",
    "source_version",
    "valid_from",
    "valid_to",
    "road_class",
    "name",
    "oneway_direction",
    "maxspeed_raw",
    "tags",
    "geometry",
    "length_m",
)


@dataclass(frozen=True)
class NormalizedFeature:
    """A stable, database-ready representation of one road feature."""

    normalized_id: str
    source_id: str
    source_version: int
    valid_from: str
    valid_to: str
    road_class: str
    name: str | None
    oneway_direction: str
    maxspeed_raw: str | None
    tags: dict[str, Any]
    geometry: bytes
    length_m: float

    def content_dict(self) -> dict[str, Any]:
        return {
            "normalized_id": self.normalized_id,
            "source_id": self.source_id,
            "source_version": self.source_version,
            "valid_from": self.valid_from,
            "valid_to": self.valid_to,
            "road_class": self.road_class,
            "name": self.name,
            "oneway_direction": self.oneway_direction,
            "maxspeed_raw": self.maxspeed_raw,
            "tags": self.tags,
            "geometry_wkb_hex": self.geometry.hex(),
            "length_m": self.length_m,
        }


def _iso_timestamp(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ContractError(f"feature is missing {field}")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractError(f"invalid timestamp in {field}: {value}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ContractError(f"timestamp in {field} must include an offset")
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _text(properties: dict[str, Any], key: str) -> str | None:
    value = properties.get(key)
    if value is None:
        return None
    return str(value)


def _source_version(properties: dict[str, Any]) -> int:
    value = properties.get("@version", 0)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ContractError(f"invalid @version: {value}") from exc


def _oneway_direction(properties: dict[str, Any]) -> str:
    raw = properties.get("oneway")
    if raw is None:
        return "unknown"
    normalized = str(raw).strip().lower()
    if normalized in {"yes", "true", "1"}:
        return "forward"
    if normalized in {"-1", "reverse"}:
        return "reverse"
    if normalized in {"no", "false", "0"}:
        return "both"
    return "unknown"


def _tags(properties: dict[str, Any]) -> dict[str, Any]:
    return {key: properties[key] for key in sorted(properties) if not key.startswith("@")}


def _normalize_feature(feature: dict[str, Any], transformer: Transformer) -> NormalizedFeature:
    properties = feature.get("properties")
    geometry = feature.get("geometry")
    if not isinstance(properties, dict):
        raise ContractError("feature properties must be an object")
    source_id = properties.get("@osmId")
    if not isinstance(source_id, str) or not source_id:
        raise ContractError("feature has no string @osmId")
    if not isinstance(geometry, dict):
        raise ContractError(f"feature {source_id} has no geometry")
    try:
        line = shape(geometry)
    except (TypeError, ValueError, GEOSException) as exc:
        raise ContractError(f"feature {source_id} has invalid geometry") from exc
    if not isinstance(line, LineString) or line.is_empty or len(line.coords) < 2:
        raise ContractError(f"feature {source_id} must be a non-empty LineString")
    projected = transform(transformer.transform, line)
    length_m = float(projected.length)
    highway = _text(properties, "highway")
    road_class = highway.strip().lower() if highway and highway.strip() else "unknown"
    valid_from = _iso_timestamp(properties.get("@validFrom"), "@validFrom")
    valid_to = _iso_timestamp(properties.get("@validTo"), "@validTo")
    if _timestamp_for_compare(valid_to) <= _timestamp_for_compare(valid_from):
        raise ContractError(f"feature {source_id} has invalid validity interval")
    return NormalizedFeature(
        normalized_id=f"osm:{source_id}",
        source_id=source_id,
        source_version=_source_version(properties),
        valid_from=valid_from,
        valid_to=valid_to,
        road_class=road_class,
        name=_text(properties, "name"),
        oneway_direction=_oneway_direction(properties),
        maxspeed_raw=_text(properties, "maxspeed"),
        tags=_tags(properties),
        geometry=line.wkb,
        length_m=length_m,
    )


def normalize_features(
    features: Sequence[Mapping[str, Any]],
    *,
    source_crs: str,
    analysis_crs: str,
) -> list[NormalizedFeature]:
    """Normalize an in-memory feature collection for offline evaluation."""
    transformer = Transformer.from_crs(source_crs, analysis_crs, always_xy=True)
    normalized = sorted(
        [_normalize_feature(dict(feature), transformer) for feature in features],
        key=lambda feature: feature.source_id,
    )
    if len({feature.source_id for feature in normalized}) != len(normalized):
        raise ContractError("duplicate source_id in feature collection")
    return normalized


def _timestamp_for_compare(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def normalized_content_sha256(features: list[NormalizedFeature]) -> str:
    payload = json.dumps(
        [feature.content_dict() for feature in features],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _contract(config: M0Config, area_id: str) -> dict[str, Any]:
    area = config.area(area_id)
    return {
        "schema_version": NORMALIZATION_SCHEMA_VERSION,
        "source_crs": config.coordinate_reference_system,
        "analysis_crs": area.analysis_crs,
        "geometry_encoding": "WKB LineString, EPSG:4326",
        "oneway_mapping": {
            "yes|true|1": "forward",
            "-1|reverse": "reverse",
            "no|false|0": "both",
            "other_or_missing": "unknown",
        },
        "normalized_id": "osm:<@osmId>",
    }


def contract_hash(config: M0Config, area_id: str) -> str:
    payload = json.dumps(
        _contract(config, area_id), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _write_parquet(path: Path, features: list[NormalizedFeature]) -> None:
    schema = pa.schema(
        [
            ("normalized_id", pa.string()),
            ("source_id", pa.string()),
            ("source_version", pa.int64()),
            ("valid_from", pa.string()),
            ("valid_to", pa.string()),
            ("road_class", pa.string()),
            ("name", pa.string()),
            ("oneway_direction", pa.string()),
            ("maxspeed_raw", pa.string()),
            ("tags", pa.string()),
            ("geometry", pa.binary()),
            ("length_m", pa.float64()),
        ]
    )
    rows = [
        {
            "normalized_id": feature.normalized_id,
            "source_id": feature.source_id,
            "source_version": feature.source_version,
            "valid_from": feature.valid_from,
            "valid_to": feature.valid_to,
            "road_class": feature.road_class,
            "name": feature.name,
            "oneway_direction": feature.oneway_direction,
            "maxspeed_raw": feature.maxspeed_raw,
            "tags": json.dumps(
                feature.tags,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ),
            "geometry": feature.geometry,
            "length_m": feature.length_m,
        }
        for feature in features
    ]
    table = pa.Table.from_pylist(rows, schema=schema)
    metadata = dict(table.schema.metadata or {})
    metadata[b"geo"] = json.dumps(
        {
            "version": "1.1.0",
            "primary_column": "geometry",
            "columns": {
                "geometry": {
                    "encoding": "WKB",
                    "geometry_types": ["LineString"],
                    "crs": "EPSG:4326",
                }
            },
        },
        separators=(",", ":"),
    ).encode("utf-8")
    metadata[b"roadguard.normalization"] = NORMALIZATION_SCHEMA_VERSION.encode("utf-8")
    pq.write_table(table.replace_schema_metadata(metadata), path, compression="zstd")


def read_normalized_parquet(path: Path) -> list[NormalizedFeature]:
    try:
        table = pq.read_table(path)
    except Exception as exc:
        raise ContractError(f"cannot read normalized parquet {path}: {exc}") from exc
    missing = [column for column in _NORMALIZED_COLUMNS if column not in table.column_names]
    if missing:
        raise ContractError(f"normalized parquet is missing columns: {', '.join(missing)}")
    features: list[NormalizedFeature] = []
    for row in table.select(list(_NORMALIZED_COLUMNS)).to_pylist():
        try:
            tags = json.loads(row["tags"])
            geometry = bytes(row["geometry"])
            if not isinstance(tags, dict):
                raise TypeError("tags must be an object")
            feature = NormalizedFeature(
                normalized_id=str(row["normalized_id"]),
                source_id=str(row["source_id"]),
                source_version=int(row["source_version"]),
                valid_from=str(row["valid_from"]),
                valid_to=str(row["valid_to"]),
                road_class=str(row["road_class"]),
                name=None if row["name"] is None else str(row["name"]),
                oneway_direction=str(row["oneway_direction"]),
                maxspeed_raw=None if row["maxspeed_raw"] is None else str(row["maxspeed_raw"]),
                tags=tags,
                geometry=geometry,
                length_m=float(row["length_m"]),
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ContractError(f"invalid normalized row in {path}") from exc
        features.append(feature)
    sorted_features = sorted(features, key=lambda feature: feature.source_id)
    if features != sorted_features:
        raise ContractError(f"normalized parquet is not sorted by source_id: {path}")
    if len({feature.source_id for feature in features}) != len(features):
        raise ContractError(f"normalized parquet has duplicate source_id: {path}")
    return features


def _snapshot_features(
    run_dir: Path, snapshot: str, snapshot_meta: dict[str, Any]
) -> list[dict[str, Any]]:
    path = run_dir / str(snapshot_meta["path"])
    if file_sha256(str(path)) != snapshot_meta.get("file_sha256"):
        raise ReproducibilityError(f"snapshot file hash mismatch: {path}")
    document = load_feature_collection(path)
    features = cast(list[dict[str, Any]], document["features"])
    if canonical_sha256(features) != snapshot_meta.get("canonical_sha256"):
        raise ReproducibilityError(f"snapshot canonical hash mismatch: {path}")
    if len(features) != snapshot_meta.get("feature_count"):
        raise ReproducibilityError(f"snapshot feature count mismatch: {path}")
    return features


def normalize_run(config: M0Config, run_dir: Path, out_dir: Path | None = None) -> dict[str, Any]:
    """Normalize a complete immutable M0 run into deterministic Parquet files."""
    manifest_path = run_dir / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read M0 manifest {manifest_path}: {exc}") from exc
    if manifest.get("schema_version") != "m0-acquisition/v1":
        raise ContractError("unsupported M0 acquisition manifest schema")
    area_id = manifest.get("area", {}).get("id")
    if not isinstance(area_id, str):
        raise ContractError("M0 manifest has no area id")
    area = config.area(area_id)
    if manifest["area"].get("coordinate_reference_system") != config.coordinate_reference_system:
        raise ReproducibilityError("M0 coordinate reference system does not match config")
    target = out_dir or run_dir / "normalized"
    if target.exists():
        raise ReproducibilityError(f"normalized output directory already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.parent / f".{target.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    try:
        transformer = Transformer.from_crs(
            config.coordinate_reference_system, area.analysis_crs, always_xy=True
        )
        versions: dict[str, Any] = {}
        for snapshot_name in ("baseline", "candidate"):
            snapshot_meta = manifest.get("snapshots", {}).get(snapshot_name)
            if not isinstance(snapshot_meta, dict):
                raise ContractError(f"M0 manifest has no {snapshot_name} snapshot")
            source_features = _snapshot_features(run_dir, snapshot_name, snapshot_meta)
            normalized = sorted(
                [_normalize_feature(feature, transformer) for feature in source_features],
                key=lambda feature: feature.source_id,
            )
            if len({feature.source_id for feature in normalized}) != len(normalized):
                raise ContractError(f"duplicate source_id in {snapshot_name} snapshot")
            parquet_path = partial / f"{snapshot_name}.parquet"
            _write_parquet(parquet_path, normalized)
            class_counts = dict(sorted(Counter(f.road_class for f in normalized).items()))
            versions[snapshot_name] = {
                "timestamp": snapshot_meta["timestamp"],
                "path": f"{snapshot_name}.parquet",
                "file_sha256": file_sha256(str(parquet_path)),
                "content_sha256": normalized_content_sha256(normalized),
                "feature_count": len(normalized),
                "total_length_m": math.fsum(f.length_m for f in normalized),
                "road_class_counts": class_counts,
            }
        source_manifest_sha = file_sha256(str(manifest_path))
        report: dict[str, Any] = {
            "schema_version": NORMALIZATION_SCHEMA_VERSION,
            "build": build_identity(),
            "source": {
                "run_id": manifest.get("run_id"),
                "manifest_path": os.path.relpath(manifest_path, partial),
                "manifest_sha256": source_manifest_sha,
            },
            "area": {
                "id": area.id,
                "name": area.name,
                "bbox": list(area.bbox),
                "source_crs": config.coordinate_reference_system,
                "analysis_crs": area.analysis_crs,
            },
            "contract": _contract(config, area_id),
            "contract_sha256": contract_hash(config, area_id),
            "versions": versions,
        }
        (partial / "manifest.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        partial.rename(target)
        return report
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
