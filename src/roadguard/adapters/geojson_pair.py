"""Prepare a pair of local GeoJSON snapshots for the existing M0/M1 pipeline.

The adapter deliberately has a narrow contract. It accepts two GeoJSON
FeatureCollections of LineStrings, maps user-selected properties to the
normalizer's stable fields, and writes an immutable ``m0-acquisition/v1``
directory. It does not change any downstream rule or storage semantics.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pyproj import Transformer
from pyproj.exceptions import CRSError
from shapely.errors import GEOSException  # type: ignore[import-untyped]
from shapely.geometry import LineString, mapping, shape  # type: ignore[import-untyped]
from shapely.ops import transform  # type: ignore[import-untyped]

from roadguard.build import build_identity
from roadguard.canonical import canonical_features, canonical_sha256, file_sha256
from roadguard.config import M0Config
from roadguard.errors import ContractError, ReproducibilityError
from roadguard.geojson import write_feature_collection
from roadguard.pipeline import utc_now

GEOJSON_ADAPTER_SCHEMA_VERSION = "roadguard-geojson-pair/v1"
_FEATURE_ID_SENTINELS = {"@feature_id", "feature.id", "__feature_id__"}


def _parse_timestamp(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractError(f"invalid {field} timestamp: {value}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ContractError(f"{field} timestamp must include an offset")
    return parsed.astimezone(UTC)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _load_feature_collection(path: Path) -> list[dict[str, Any]]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read GeoJSON {path}: {exc}") from exc
    if not isinstance(document, Mapping) or document.get("type") != "FeatureCollection":
        raise ContractError(f"GeoJSON input must be a FeatureCollection: {path}")
    raw_features = document.get("features")
    if not isinstance(raw_features, list):
        raise ContractError(f"GeoJSON FeatureCollection.features must be a list: {path}")
    features: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_features):
        if not isinstance(raw, Mapping) or raw.get("type") != "Feature":
            raise ContractError(f"feature {index} in {path} is not a GeoJSON Feature")
        features.append(dict(raw))
    if not features:
        raise ContractError(f"GeoJSON input must contain at least one feature: {path}")
    return features


def _scalar(value: Any, *, field: str, feature_index: int, path: Path) -> str:
    if value is None or isinstance(value, (Mapping, Sequence)) and not isinstance(value, str):
        raise ContractError(f"{field} for feature {feature_index} in {path} must be a scalar value")
    text = str(value).strip()
    if not text:
        raise ContractError(f"{field} for feature {feature_index} in {path} is empty")
    return text


def _property_value(properties: Mapping[str, Any], key: str) -> Any:
    return properties.get(key)


def _source_id(
    feature: Mapping[str, Any],
    properties: Mapping[str, Any],
    *,
    id_property: str,
    feature_index: int,
    path: Path,
) -> str:
    value = (
        None if id_property in _FEATURE_ID_SENTINELS else _property_value(properties, id_property)
    )
    if value is None:
        value = properties.get("@osmId")
    if value is None:
        value = feature.get("id")
    if value is None:
        raise ContractError(
            f"feature {feature_index} in {path} has no stable id; "
            f"set --id-property or provide Feature.id"
        )
    return _scalar(value, field="source id", feature_index=feature_index, path=path)


def _source_version(
    properties: Mapping[str, Any],
    *,
    version_property: str,
    feature_index: int,
    path: Path,
) -> int:
    value = properties.get(version_property, properties.get("@version", 0))
    if value is None:
        return 0
    if isinstance(value, bool):
        raise ContractError(f"source version for feature {feature_index} in {path} is invalid")
    if isinstance(value, float) and not value.is_integer():
        raise ContractError(f"source version for feature {feature_index} in {path} is not integral")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ContractError(
            f"source version for feature {feature_index} in {path} must be an integer"
        ) from exc
    if parsed < 0:
        raise ContractError(f"source version for feature {feature_index} in {path} is negative")
    return parsed


def _mapped_properties(
    properties: Mapping[str, Any],
    *,
    source_id: str,
    source_version: int,
    road_class_property: str,
    name_property: str,
    oneway_property: str,
    maxspeed_property: str,
    valid_from: str,
    valid_to: str,
) -> dict[str, Any]:
    mapped = {str(key): value for key, value in properties.items()}
    mapped["@osmId"] = source_id
    mapped["@version"] = source_version
    mapped["@validFrom"] = valid_from
    mapped["@validTo"] = valid_to

    aliases = {
        "highway": road_class_property,
        "name": name_property,
        "oneway": oneway_property,
        "maxspeed": maxspeed_property,
    }
    for target, source in aliases.items():
        if source and source in properties:
            mapped[target] = properties[source]
    return mapped


def _adapt_features(
    features: list[dict[str, Any]],
    *,
    path: Path,
    input_crs: str,
    output_crs: str,
    valid_from: str,
    valid_to: str,
    id_property: str,
    version_property: str,
    road_class_property: str,
    name_property: str,
    oneway_property: str,
    maxspeed_property: str,
) -> list[dict[str, Any]]:
    try:
        transformer = Transformer.from_crs(input_crs, output_crs, always_xy=True)
    except (CRSError, KeyError, ValueError) as exc:
        raise ContractError(f"invalid CRS mapping {input_crs} -> {output_crs}") from exc
    adapted: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, feature in enumerate(features):
        properties = feature.get("properties")
        geometry = feature.get("geometry")
        if not isinstance(properties, Mapping):
            raise ContractError(f"feature {index} in {path} has no object properties")
        if not isinstance(geometry, Mapping):
            raise ContractError(f"feature {index} in {path} has no geometry")
        if geometry.get("type") != "LineString":
            raise ContractError(
                f"feature {index} in {path} is {geometry.get('type')!r}; "
                "only LineString is supported by the adapter"
            )
        try:
            line = shape(geometry)
        except (GEOSException, TypeError, ValueError) as exc:
            raise ContractError(f"feature {index} in {path} has invalid geometry") from exc
        if not isinstance(line, LineString) or line.is_empty or len(line.coords) < 2:
            raise ContractError(f"feature {index} in {path} must be a non-empty LineString")
        source_id = _source_id(
            feature,
            properties,
            id_property=id_property,
            feature_index=index,
            path=path,
        )
        if source_id in seen:
            raise ContractError(f"duplicate stable id {source_id!r} in {path}")
        seen.add(source_id)
        source_version = _source_version(
            properties,
            version_property=version_property,
            feature_index=index,
            path=path,
        )
        projected = transform(transformer.transform, line)
        adapted.append(
            {
                "type": "Feature",
                "id": source_id,
                "geometry": mapping(projected),
                "properties": _mapped_properties(
                    properties,
                    source_id=source_id,
                    source_version=source_version,
                    road_class_property=road_class_property,
                    name_property=name_property,
                    oneway_property=oneway_property,
                    maxspeed_property=maxspeed_property,
                    valid_from=valid_from,
                    valid_to=valid_to,
                ),
            }
        )
    return canonical_features(adapted)


def _snapshot_metadata(
    run_dir: Path,
    snapshot: str,
    timestamp: str,
    features: list[dict[str, Any]],
) -> dict[str, Any]:
    path = run_dir / "snapshots" / f"{snapshot}.geojson"
    write_feature_collection(path, features, adapter=GEOJSON_ADAPTER_SCHEMA_VERSION)
    return {
        "timestamp": timestamp,
        "path": f"snapshots/{snapshot}.geojson",
        "feature_count": len(features),
        "file_sha256": file_sha256(str(path)),
        "canonical_sha256": canonical_sha256(features),
    }


def prepare_geojson_pair(
    baseline: Path,
    candidate: Path,
    out_dir: Path,
    *,
    config: M0Config,
    area_id: str,
    baseline_at: str | None = None,
    candidate_at: str | None = None,
    input_crs: str = "EPSG:4326",
    id_property: str = "id",
    version_property: str = "version",
    road_class_property: str = "highway",
    name_property: str = "name",
    oneway_property: str = "oneway",
    maxspeed_property: str = "maxspeed",
    input_license: str = "user-provided",
    input_attribution: str = "See the source data license before redistribution.",
    input_attribution_url: str = "",
    input_provider: str = "User-provided local GeoJSON",
) -> dict[str, Any]:
    """Adapt two local GeoJSON files into an immutable M0-compatible run."""
    if out_dir.exists():
        raise ReproducibilityError(f"output directory already exists: {out_dir}")
    area = config.area(area_id)
    if config.coordinate_reference_system != "EPSG:4326":
        raise ContractError(
            "the local GeoJSON adapter currently requires "
            "config.coordinate_reference_system=EPSG:4326"
        )
    baseline_time = _parse_timestamp(baseline_at or _iso(config.snapshots.baseline), "baseline")
    candidate_time = _parse_timestamp(candidate_at or _iso(config.snapshots.candidate), "candidate")
    if candidate_time <= baseline_time:
        raise ContractError("candidate timestamp must be after baseline timestamp")
    baseline_timestamp = _iso(baseline_time)
    candidate_timestamp = _iso(candidate_time)
    baseline_valid_to = candidate_timestamp
    candidate_valid_to = _iso(candidate_time + timedelta(seconds=1))
    baseline_features = _adapt_features(
        _load_feature_collection(baseline),
        path=baseline,
        input_crs=input_crs,
        output_crs=config.coordinate_reference_system,
        valid_from=baseline_timestamp,
        valid_to=baseline_valid_to,
        id_property=id_property,
        version_property=version_property,
        road_class_property=road_class_property,
        name_property=name_property,
        oneway_property=oneway_property,
        maxspeed_property=maxspeed_property,
    )
    candidate_features = _adapt_features(
        _load_feature_collection(candidate),
        path=candidate,
        input_crs=input_crs,
        output_crs=config.coordinate_reference_system,
        valid_from=candidate_timestamp,
        valid_to=candidate_valid_to,
        id_property=id_property,
        version_property=version_property,
        road_class_property=road_class_property,
        name_property=name_property,
        oneway_property=oneway_property,
        maxspeed_property=maxspeed_property,
    )

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    partial = out_dir.parent / f".{out_dir.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    (partial / "snapshots").mkdir(parents=True)
    try:
        baseline_meta = _snapshot_metadata(
            partial, "baseline", baseline_timestamp, baseline_features
        )
        candidate_meta = _snapshot_metadata(
            partial, "candidate", candidate_timestamp, candidate_features
        )
        manifest: dict[str, Any] = {
            "schema_version": "m0-acquisition/v1",
            "build": build_identity(),
            "run_id": out_dir.name,
            "generated_at": utc_now(),
            "area": {
                "id": area.id,
                "name": area.name,
                "bbox": list(area.bbox),
                "coordinate_reference_system": config.coordinate_reference_system,
                "analysis_crs": area.analysis_crs,
            },
            "source": {
                "kind": GEOJSON_ADAPTER_SCHEMA_VERSION,
                "input_crs": input_crs,
                "output_crs": config.coordinate_reference_system,
                "baseline_file": str(baseline),
                "candidate_file": str(candidate),
                "baseline_sha256": file_sha256(str(baseline)),
                "candidate_sha256": file_sha256(str(candidate)),
                "field_mapping": {
                    "id": id_property,
                    "version": version_property,
                    "road_class": road_class_property,
                    "name": name_property,
                    "oneway": oneway_property,
                    "maxspeed": maxspeed_property,
                },
            },
            "snapshots": {"baseline": baseline_meta, "candidate": candidate_meta},
            "license": {
                "data_license": input_license,
                "attribution_text": input_attribution,
                "attribution_url": input_attribution_url,
                "provider_text": input_provider,
            },
            "materializer": {
                "validity_rule": "synthetic snapshot interval",
                "baseline_valid_to": baseline_valid_to,
                "candidate_valid_to": candidate_valid_to,
            },
        }
        (partial / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        partial.rename(out_dir)
        return manifest
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise
