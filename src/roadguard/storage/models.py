"""SQLAlchemy models for the M1 versioned PostGIS store."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class StudyArea(Base):
    __tablename__ = "study_area"
    __table_args__ = (CheckConstraint("analysis_srid > 0", name="ck_study_area_analysis_srid"),)

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    bbox: Mapped[Any] = mapped_column(
        Geometry("POLYGON", srid=4326, spatial_index=False), nullable=False
    )
    source_crs: Mapped[str] = mapped_column(String(32), nullable=False)
    analysis_srid: Mapped[int] = mapped_column(Integer, nullable=False)


class DatasetVersion(Base):
    __tablename__ = "dataset_version"
    __table_args__ = (
        UniqueConstraint(
            "study_area_id",
            "snapshot_at",
            "normalization_contract_sha256",
            "content_sha256",
            name="uq_dataset_version_identity",
        ),
        Index("ix_dataset_version_area_snapshot", "study_area_id", "snapshot_at"),
        CheckConstraint("feature_count >= 0", name="ck_dataset_version_feature_count"),
        CheckConstraint("total_length_m >= 0", name="ck_dataset_version_total_length"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    study_area_id: Mapped[str] = mapped_column(
        ForeignKey("study_area.id", ondelete="RESTRICT"), nullable=False
    )
    snapshot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    normalization_contract_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    parquet_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    feature_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_length_m: Mapped[float] = mapped_column(Double, nullable=False)
    road_class_counts: Mapped[dict[str, int]] = mapped_column(JSONB, nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RoadFeature(Base):
    __tablename__ = "road_feature"
    __table_args__ = (
        UniqueConstraint("dataset_version_id", "source_id", name="uq_road_feature_version_source"),
        Index("ix_road_feature_version_class", "dataset_version_id", "road_class"),
        Index("ix_road_feature_version_source", "dataset_version_id", "source_id"),
        Index("ix_road_feature_geometry_gist", "geometry", postgresql_using="gist"),
        CheckConstraint("length_m >= 0", name="ck_road_feature_length"),
        CheckConstraint(
            "oneway_direction IN ('forward', 'reverse', 'both', 'unknown')",
            name="ck_road_feature_oneway",
        ),
        CheckConstraint("valid_to > valid_from", name="ck_road_feature_validity"),
    )

    dataset_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("dataset_version.id", ondelete="CASCADE"),
        primary_key=True,
    )
    normalized_id: Mapped[str] = mapped_column(Text, primary_key=True)
    source_id: Mapped[str] = mapped_column(Text, nullable=False)
    source_version: Mapped[int] = mapped_column(BigInteger, nullable=False)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_to: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    road_class: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str | None] = mapped_column(Text)
    oneway_direction: Mapped[str] = mapped_column(String(16), nullable=False)
    maxspeed_raw: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    geometry: Mapped[Any] = mapped_column(
        Geometry("LINESTRING", srid=4326, spatial_index=False), nullable=False
    )
    length_m: Mapped[float] = mapped_column(Double, nullable=False)


class DiffRun(Base):
    __tablename__ = "diff_run"
    __table_args__ = (
        UniqueConstraint(
            "baseline_version_id",
            "candidate_version_id",
            "settings_sha256",
            name="uq_diff_run_identity",
        ),
        CheckConstraint(
            "baseline_version_id <> candidate_version_id",
            name="ck_diff_run_distinct_versions",
        ),
        CheckConstraint("change_count >= 0", name="ck_diff_run_change_count"),
        Index("ix_diff_run_versions", "baseline_version_id", "candidate_version_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    baseline_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("dataset_version.id", ondelete="RESTRICT"),
        nullable=False,
    )
    candidate_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("dataset_version.id", ondelete="RESTRICT"),
        nullable=False,
    )
    settings_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    change_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ValidationRun(Base):
    __tablename__ = "validation_run"
    __table_args__ = (
        UniqueConstraint(
            "baseline_version_id",
            "candidate_version_id",
            "settings_sha256",
            name="uq_validation_run_identity",
        ),
        CheckConstraint(
            "baseline_version_id <> candidate_version_id",
            name="ck_validation_run_distinct_versions",
        ),
        CheckConstraint("issue_count >= 0", name="ck_validation_run_issue_count"),
        Index("ix_validation_run_versions", "baseline_version_id", "candidate_version_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    baseline_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("dataset_version.id", ondelete="RESTRICT"),
        nullable=False,
    )
    candidate_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("dataset_version.id", ondelete="RESTRICT"),
        nullable=False,
    )
    diff_run_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("diff_run.id", ondelete="SET NULL")
    )
    settings_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    issue_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ValidationIssue(Base):
    __tablename__ = "validation_issue"
    __table_args__ = (
        Index("ix_validation_issue_run_rule", "validation_run_id", "rule_id"),
        Index("ix_validation_issue_run_severity", "validation_run_id", "severity"),
        Index(
            "ix_validation_issue_evidence_geometry_gist",
            "evidence_geometry",
            postgresql_using="gist",
        ),
        CheckConstraint(
            "severity IN ('error', 'warning')",
            name="ck_validation_issue_severity",
        ),
        CheckConstraint(
            "rule_id IN ("
            "'RG001_REQUIRED_ID', 'RG002_GEOMETRY_VALID', 'RG003_COORDINATE_BOUNDS', "
            "'RG004_LENGTH_OUTLIER', 'RG101_ROAD_CLASS_VALID', 'RG102_ONEWAY_TRANSITION', "
            "'RG103_ATTRIBUTE_REGRESSION', 'RG201_DUPLICATE_SEGMENT', "
            "'RG202_NEAR_MISS_ENDPOINT', 'RG203_COMPONENT_REGRESSION')",
            name="ck_validation_issue_rule_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    validation_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("validation_run.id", ondelete="CASCADE"), nullable=False
    )
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    feature_source_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    actual: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    expected: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    evidence_geometry: Mapped[Any | None] = mapped_column(
        Geometry("GEOMETRY", srid=4326, spatial_index=False)
    )


class RoadChange(Base):
    __tablename__ = "road_change"
    __table_args__ = (
        Index("ix_road_change_run_type", "diff_run_id", "change_type"),
        Index("ix_road_change_run_grid", "diff_run_id", "grid_cell"),
        Index("ix_road_change_before_geometry_gist", "before_geometry", postgresql_using="gist"),
        Index("ix_road_change_after_geometry_gist", "after_geometry", postgresql_using="gist"),
        CheckConstraint(
            "change_type IN ('added', 'removed', 'geometry_changed', 'attribute_changed', "
            "'geometry_and_attribute_changed', 'split', 'merge', 'unchanged')",
            name="ck_road_change_type",
        ),
        CheckConstraint(
            "match_level IN ('id_match', 'geometry_overlap', 'unmatched')",
            name="ck_road_change_match_level",
        ),
        CheckConstraint(
            "match_direction IN ('one_to_one', 'one_to_many', 'many_to_one', "
            "'baseline_only', 'candidate_only')",
            name="ck_road_change_match_direction",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    diff_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("diff_run.id", ondelete="CASCADE"),
        nullable=False,
    )
    match_group_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    change_type: Mapped[str] = mapped_column(String(48), nullable=False)
    match_level: Mapped[str] = mapped_column(String(24), nullable=False)
    match_direction: Mapped[str] = mapped_column(String(24), nullable=False)
    baseline_source_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    candidate_source_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    changed_fields: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    hausdorff_distance_m: Mapped[float | None] = mapped_column(Double)
    length_change_ratio: Mapped[float | None] = mapped_column(Double)
    grid_cell: Mapped[str] = mapped_column(Text, nullable=False)
    before_geometry: Mapped[Any | None] = mapped_column(
        Geometry("MULTILINESTRING", srid=4326, spatial_index=False)
    )
    after_geometry: Mapped[Any | None] = mapped_column(
        Geometry("MULTILINESTRING", srid=4326, spatial_index=False)
    )
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class GraphRun(Base):
    __tablename__ = "graph_run"
    __table_args__ = (
        UniqueConstraint(
            "baseline_version_id",
            "candidate_version_id",
            "settings_sha256",
            name="uq_graph_run_identity",
        ),
        CheckConstraint(
            "baseline_version_id <> candidate_version_id",
            name="ck_graph_run_distinct_versions",
        ),
        CheckConstraint("issue_count >= 0", name="ck_graph_run_issue_count"),
        Index("ix_graph_run_versions", "baseline_version_id", "candidate_version_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    baseline_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("dataset_version.id", ondelete="RESTRICT"),
        nullable=False,
    )
    candidate_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("dataset_version.id", ondelete="RESTRICT"),
        nullable=False,
    )
    diff_run_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("diff_run.id", ondelete="SET NULL")
    )
    settings_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    issue_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GraphIssue(Base):
    __tablename__ = "graph_issue"
    __table_args__ = (
        Index("ix_graph_issue_run_rule", "graph_run_id", "rule_id"),
        Index("ix_graph_issue_run_severity", "graph_run_id", "severity"),
        Index(
            "ix_graph_issue_evidence_geometry_gist",
            "evidence_geometry",
            postgresql_using="gist",
        ),
        CheckConstraint(
            "severity IN ('error', 'warning')",
            name="ck_graph_issue_severity",
        ),
        CheckConstraint(
            "rule_id IN ('RG301_REACHABILITY_LOSS', 'RG302_ROUTE_STRETCH', "
            "'RG303_SMALL_EDIT_LARGE_IMPACT', 'RG304_SAMPLE_MAPPING_LOSS')",
            name="ck_graph_issue_rule_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    graph_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("graph_run.id", ondelete="CASCADE"), nullable=False
    )
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    feature_source_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    actual: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    expected: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    evidence_geometry: Mapped[Any | None] = mapped_column(
        Geometry("GEOMETRY", srid=4326, spatial_index=False)
    )


class MetricResult(Base):
    __tablename__ = "metric_result"
    __table_args__ = (
        UniqueConstraint("graph_run_id", "metric_name", name="uq_metric_result_run_name"),
        Index("ix_metric_result_run", "graph_run_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    graph_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("graph_run.id", ondelete="CASCADE"), nullable=False
    )
    metric_name: Mapped[str] = mapped_column(String(100), nullable=False)
    dimensions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    value: Mapped[float] = mapped_column(Double, nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class GateResult(Base):
    __tablename__ = "gate_result"
    __table_args__ = (
        UniqueConstraint(
            "validation_run_id",
            "graph_run_id",
            "settings_sha256",
            name="uq_gate_result_identity",
        ),
        CheckConstraint("status IN ('PASS', 'WARN', 'FAIL')", name="ck_gate_result_status"),
        Index("ix_gate_result_status", "status"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    validation_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("validation_run.id", ondelete="RESTRICT"),
        nullable=False,
    )
    graph_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("graph_run.id", ondelete="RESTRICT"), nullable=False
    )
    settings_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    triggered_rules: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
