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
