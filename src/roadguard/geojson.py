"""Small, dependency-light GeoJSON helpers used by M0."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from roadguard.errors import ContractError


def load_feature_collection_bytes(payload: bytes) -> dict[str, Any]:
    try:
        document = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ContractError(f"source response is not valid JSON: {exc}") from exc
    return validate_feature_collection(document)


def load_feature_collection(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read GeoJSON {path}: {exc}") from exc
    return validate_feature_collection(document)


def validate_feature_collection(document: Any) -> dict[str, Any]:
    if not isinstance(document, Mapping) or document.get("type") != "FeatureCollection":
        raise ContractError("response must be a GeoJSON FeatureCollection")
    features = document.get("features")
    if not isinstance(features, list):
        raise ContractError("FeatureCollection.features must be a list")
    for index, feature in enumerate(features):
        if not isinstance(feature, Mapping) or feature.get("type") != "Feature":
            raise ContractError(f"feature {index} is not a GeoJSON Feature")
        geometry = feature.get("geometry")
        if not isinstance(geometry, Mapping) or geometry.get("type") != "LineString":
            raise ContractError(f"feature {index} is not a LineString")
        properties = feature.get("properties")
        if not isinstance(properties, Mapping) or not properties.get("@osmId"):
            raise ContractError(f"feature {index} has no @osmId")
        if not properties.get("@validFrom") or not properties.get("@validTo"):
            raise ContractError(f"feature {index} has incomplete validity metadata")
    return dict(document)


def write_feature_collection(
    path: Path, features: Sequence[Mapping[str, Any]], **metadata: Any
) -> None:
    document: dict[str, Any] = {
        "type": "FeatureCollection",
        "features": [dict(feature) for feature in features],
    }
    document.update(metadata)
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
