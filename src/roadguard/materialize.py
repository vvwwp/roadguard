"""Materialize point-in-time snapshots from an ohsome FullHistory response."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from roadguard.errors import ContractError


def _timestamp(properties: Mapping[str, Any], key: str) -> datetime:
    value = properties.get(key)
    if not isinstance(value, str):
        raise ContractError(f"feature is missing {key}")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractError(f"invalid timestamp in {key}: {value}") from exc


def _version(properties: Mapping[str, Any]) -> int:
    value = properties.get("@version", 0)
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def materialize(features: Sequence[Mapping[str, Any]], at: datetime) -> list[dict[str, Any]]:
    """Select one valid feature per OSM id at ``at``.

    FullHistory uses half-open validity intervals: ``validFrom <= at < validTo``.
    """
    selected: dict[str, tuple[datetime, int, dict[str, Any]]] = {}
    for feature in features:
        properties = feature.get("properties")
        if not isinstance(properties, Mapping):
            raise ContractError("feature properties must be an object")
        osm_id = properties.get("@osmId")
        if not isinstance(osm_id, str) or not osm_id:
            raise ContractError("feature has no string @osmId")
        valid_from = _timestamp(properties, "@validFrom")
        valid_to = _timestamp(properties, "@validTo")
        if valid_from <= at < valid_to:
            candidate = (valid_from, _version(properties), dict(feature))
            previous = selected.get(osm_id)
            if previous is None or candidate[:2] > previous[:2]:
                selected[osm_id] = candidate
    return [selected[osm_id][2] for osm_id in sorted(selected)]
