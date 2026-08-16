"""M0 configuration loading and validation."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from roadguard.errors import ConfigError


class AreaConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1)
    bbox: tuple[float, float, float, float]
    analysis_crs: str = Field(default="EPSG:3857", pattern=r"^EPSG:[0-9]+$")

    @field_validator("bbox")
    @classmethod
    def validate_bbox(
        cls, value: tuple[float, float, float, float]
    ) -> tuple[float, float, float, float]:
        min_lon, min_lat, max_lon, max_lat = value
        if not (-180 <= min_lon < max_lon <= 180 and -90 <= min_lat < max_lat <= 90):
            raise ValueError("bbox must be [min_lon, min_lat, max_lon, max_lat]")
        return value


class SourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str = Field(min_length=1)
    history_endpoint: str = "/elementsFullHistory/geometry"
    timeout_seconds: float = Field(default=600, gt=0, le=3600)
    properties: str = "tags,metadata"
    clip_geometry: bool = False


class SnapshotConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baseline: datetime
    candidate: datetime
    history_query_end: datetime

    @field_validator("baseline", "candidate", "history_query_end")
    @classmethod
    def require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("snapshot timestamps must include a UTC offset")
        return value.astimezone(UTC)

    @field_validator("candidate")
    @classmethod
    def candidate_after_baseline(cls, value: datetime, info: Any) -> datetime:
        baseline = info.data.get("baseline")
        if baseline is not None and value <= baseline:
            raise ValueError("candidate must be after baseline")
        return value

    @field_validator("history_query_end")
    @classmethod
    def query_end_after_candidate(cls, value: datetime, info: Any) -> datetime:
        candidate = info.data.get("candidate")
        if candidate is not None and value <= candidate:
            raise ValueError("history_query_end must be after candidate")
        return value


class LicenseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_license: str
    attribution_text: str
    attribution_url: str
    provider_text: str


class M0Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_version: str = "0.1.0"
    coordinate_reference_system: str = "EPSG:4326"
    output_dir: str = ".roadguard/runs"
    road_filter: str = Field(min_length=1)
    source: SourceConfig
    snapshots: SnapshotConfig
    license: LicenseConfig
    areas: list[AreaConfig] = Field(min_length=1)

    @field_validator("areas")
    @classmethod
    def unique_area_ids(cls, value: list[AreaConfig]) -> list[AreaConfig]:
        ids = [area.id for area in value]
        if len(set(ids)) != len(ids):
            raise ValueError("area ids must be unique")
        return value

    def area(self, area_id: str) -> AreaConfig:
        for area in self.areas:
            if area.id == area_id:
                return area
        raise ConfigError(f"unknown area: {area_id}")


def load_config(path: Path) -> M0Config:
    """Load and validate a YAML M0 configuration."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ConfigError("configuration root must be a mapping")
        return M0Config.model_validate(raw)
    except FileNotFoundError as exc:
        raise ConfigError(f"configuration file does not exist: {path}") from exc
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"invalid configuration {path}: {exc}") from exc
