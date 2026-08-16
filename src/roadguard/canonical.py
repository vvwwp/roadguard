"""Canonical GeoJSON hashing and deterministic feature ordering."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any


def _property(feature: Mapping[str, Any], key: str, default: str = "") -> str:
    properties = feature.get("properties")
    if not isinstance(properties, Mapping):
        return default
    value = properties.get(key, default)
    return str(value) if value is not None else default


def feature_sort_key(feature: Mapping[str, Any]) -> tuple[str, str, str, int]:
    version_text = _property(feature, "@version", "0")
    try:
        version = int(version_text)
    except ValueError:
        version = 0
    return (
        _property(feature, "@osmId"),
        _property(feature, "@validFrom"),
        _property(feature, "@validTo"),
        version,
    )


def canonical_features(features: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Return a sorted, JSON-compatible copy of features."""
    copied = [json.loads(json.dumps(feature, ensure_ascii=False)) for feature in features]
    return sorted(copied, key=feature_sort_key)


def canonical_bytes(features: Iterable[Mapping[str, Any]]) -> bytes:
    payload = {
        "type": "FeatureCollection",
        "features": canonical_features(features),
    }
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def canonical_sha256(features: Iterable[Mapping[str, Any]]) -> str:
    return hashlib.sha256(canonical_bytes(features)).hexdigest()


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
