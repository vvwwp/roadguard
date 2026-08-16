"""ohsome HTTP client for M0 probing and immutable history acquisition."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx

from roadguard.config import AreaConfig, M0Config
from roadguard.errors import ContractError, SourceError
from roadguard.geojson import load_feature_collection_bytes


class OhsomeClient:
    def __init__(self, config: M0Config) -> None:
        self.config = config
        self.client = httpx.Client(
            base_url=config.source.base_url.rstrip("/"),
            timeout=config.source.timeout_seconds,
            headers={"User-Agent": f"RoadGuard/{config.project_version}"},
        )

    def __enter__(self) -> OhsomeClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.client.close()

    def metadata(self) -> dict[str, Any]:
        return self._json_request("GET", "/metadata")

    def aggregate(self, endpoint: str, area: AreaConfig, time: str) -> dict[str, Any]:
        return self._json_request(
            "POST",
            f"/elements/{endpoint}",
            data={
                "bboxes": ",".join(str(value) for value in area.bbox),
                "time": time,
                "filter": self.config.road_filter,
                "format": "json",
                "showMetadata": "true",
            },
        )

    def contributions(self, area: AreaConfig) -> dict[str, Any]:
        return self._json_request(
            "POST",
            "/contributions/count",
            data={
                "bboxes": ",".join(str(value) for value in area.bbox),
                "time": (
                    f"{self.config.snapshots.baseline.isoformat().replace('+00:00', 'Z')},"
                    f"{self.config.snapshots.candidate.isoformat().replace('+00:00', 'Z')}"
                ),
                "filter": self.config.road_filter,
                "showMetadata": "true",
            },
        )

    def full_history(self, area: AreaConfig) -> tuple[bytes, dict[str, Any]]:
        start = self.config.snapshots.baseline.isoformat().replace("+00:00", "Z")
        end = self.config.snapshots.history_query_end.isoformat().replace("+00:00", "Z")
        endpoint = self.config.source.history_endpoint
        data = {
            "bboxes": ",".join(str(value) for value in area.bbox),
            "time": f"{start},{end}",
            "filter": self.config.road_filter,
            "properties": self.config.source.properties,
            "clipGeometry": str(self.config.source.clip_geometry).lower(),
        }
        try:
            response = self.client.post(endpoint, data=data)
        except httpx.HTTPError as exc:
            raise SourceError(f"ohsome request failed: {exc}") from exc
        if response.status_code >= 400:
            detail = response.text[:500].replace("\n", " ")
            raise SourceError(f"ohsome returned HTTP {response.status_code}: {detail}")
        payload = response.content
        document = load_feature_collection_bytes(payload)
        return payload, document

    def _json_request(self, method: str, endpoint: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = self.client.request(method, endpoint, **kwargs)
        except httpx.HTTPError as exc:
            raise SourceError(f"ohsome request failed: {exc}") from exc
        if response.status_code >= 400:
            detail = response.text[:500].replace("\n", " ")
            raise SourceError(f"ohsome returned HTTP {response.status_code}: {detail}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ContractError(f"ohsome response is not JSON for {endpoint}") from exc
        if not isinstance(payload, dict):
            raise ContractError(f"ohsome response must be an object for {endpoint}")
        return payload


def aggregate_value(payload: Mapping[str, Any], index: int = 0) -> float:
    result = payload.get("result")
    if not isinstance(result, list) or len(result) <= index:
        raise ContractError("ohsome aggregation response has no result value")
    item = result[index]
    if not isinstance(item, Mapping) or not isinstance(item.get("value"), (int, float)):
        raise ContractError("ohsome aggregation result value is invalid")
    return float(item["value"])
