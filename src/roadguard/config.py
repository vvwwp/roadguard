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


class DiffConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    geometry_tolerance_m: float = Field(default=3.0, gt=0, le=100)
    overlap_buffer_m: float = Field(default=3.0, gt=0, le=100)
    overlap_ratio: float = Field(default=0.8, gt=0, le=1)
    grid_size_m: float = Field(default=500.0, gt=0, le=100_000)


class ValidationConfig(BaseModel):
    """Frozen thresholds and semantic allow-lists for M3 rules."""

    model_config = ConfigDict(extra="forbid")

    allowed_road_classes: list[str] = Field(
        default_factory=lambda: [
            "motorway",
            "motorway_link",
            "trunk",
            "trunk_link",
            "primary",
            "primary_link",
            "secondary",
            "secondary_link",
            "tertiary",
            "tertiary_link",
            "unclassified",
            "residential",
            "living_street",
            "service",
        ],
        min_length=1,
    )
    min_length_m: float = Field(default=1.0, ge=0, le=1000)
    length_outlier_ratio: float = Field(default=5.0, gt=1, le=1000)
    coordinate_buffer_m: float = Field(default=25.0, ge=0, le=1000)
    near_miss_tolerance_m: float = Field(default=1.0, gt=0, le=100)
    duplicate_overlap_ratio: float = Field(default=0.95, gt=0, le=1)
    attribute_completeness_drop: float = Field(default=0.10, gt=0, le=1)
    component_ratio_drop: float = Field(default=0.05, ge=0, le=1)

    @field_validator("allowed_road_classes")
    @classmethod
    def unique_road_classes(cls, value: list[str]) -> list[str]:
        normalized = [item.strip().lower() for item in value if item.strip()]
        if len(set(normalized)) != len(normalized):
            raise ValueError("allowed_road_classes must be unique")
        if not normalized:
            raise ValueError("allowed_road_classes must not be empty")
        return normalized


class GraphConfig(BaseModel):
    """Frozen graph construction and network-impact thresholds for M4."""

    model_config = ConfigDict(extra="forbid")

    endpoint_snap_tolerance_m: float = Field(default=0.5, gt=0, le=100)
    min_edge_length_m: float = Field(default=1.0, ge=0, le=1000)
    sample_pair_count: int = Field(default=300, ge=1, le=100_000)
    sample_seed: int = Field(default=20260817, ge=0)
    sample_snap_tolerance_m: float = Field(default=1.0, gt=0, le=1000)
    route_stretch_ratio: float = Field(default=0.25, gt=0, le=100)
    small_edit_max_ratio: float = Field(default=0.15, gt=0, le=1)
    large_impact_pair_ratio: float = Field(default=0.02, gt=0, le=1)
    mapping_loss_warn_ratio: float = Field(default=0.05, ge=0, le=1)


class GateConfig(BaseModel):
    """Frozen aggregation policy for the M4 release gate."""

    model_config = ConfigDict(extra="forbid")

    fail_on_validation_error: bool = True
    fail_on_graph_error: bool = True
    warn_on_validation_warning: bool = True
    warn_on_graph_warning: bool = True


class FaultEvaluationConfig(BaseModel):
    """Frozen M5 fault-generation and evaluation parameters."""

    model_config = ConfigDict(extra="forbid")

    seed: int = Field(default=20260817, ge=0)
    endpoint_shift_m: float = Field(default=0.75, gt=0, le=100)
    geometry_displacement_m: float = Field(default=50_000.0, gt=0, le=1_000_000)
    invalid_road_class: str = Field(default="roadguard-invalid", min_length=1)
    include_default_combination: bool = True
    critical_sample_pair_count: int = Field(default=300, ge=1, le=100_000)


class M0Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_version: str = "0.2.0rc1"
    coordinate_reference_system: str = "EPSG:4326"
    output_dir: str = ".roadguard/runs"
    road_filter: str = Field(min_length=1)
    source: SourceConfig
    snapshots: SnapshotConfig
    license: LicenseConfig
    diff: DiffConfig = Field(default_factory=DiffConfig)
    validation: ValidationConfig = Field(default_factory=ValidationConfig)
    graph: GraphConfig = Field(default_factory=GraphConfig)
    gate: GateConfig = Field(default_factory=GateConfig)
    fault_evaluation: FaultEvaluationConfig = Field(default_factory=FaultEvaluationConfig)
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
