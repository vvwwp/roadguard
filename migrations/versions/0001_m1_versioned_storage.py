"""Create M1 versioned PostGIS storage.

Revision ID: 0001_m1
Revises: None
"""

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_m1"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.create_table(
        "study_area",
        sa.Column("id", sa.String(length=100), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "bbox",
            geoalchemy2.Geometry("POLYGON", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column("source_crs", sa.String(length=32), nullable=False),
        sa.Column("analysis_srid", sa.Integer(), nullable=False),
        sa.CheckConstraint("analysis_srid > 0", name="ck_study_area_analysis_srid"),
    )
    op.create_table(
        "dataset_version",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "study_area_id",
            sa.String(length=100),
            sa.ForeignKey("study_area.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_manifest_sha256", sa.String(length=64), nullable=False),
        sa.Column("normalization_contract_sha256", sa.String(length=64), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("parquet_sha256", sa.String(length=64), nullable=False),
        sa.Column("feature_count", sa.Integer(), nullable=False),
        sa.Column("total_length_m", sa.Double(), nullable=False),
        sa.Column("road_class_counts", postgresql.JSONB(), nullable=False),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("feature_count >= 0", name="ck_dataset_version_feature_count"),
        sa.CheckConstraint("total_length_m >= 0", name="ck_dataset_version_total_length"),
        sa.UniqueConstraint(
            "study_area_id",
            "snapshot_at",
            "normalization_contract_sha256",
            "content_sha256",
            name="uq_dataset_version_identity",
        ),
    )
    op.create_index(
        "ix_dataset_version_area_snapshot",
        "dataset_version",
        ["study_area_id", "snapshot_at"],
    )
    op.create_table(
        "road_feature",
        sa.Column(
            "dataset_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dataset_version.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("normalized_id", sa.Text(), primary_key=True),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("source_version", sa.BigInteger(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=False),
        sa.Column("road_class", sa.Text(), nullable=False),
        sa.Column("name", sa.Text()),
        sa.Column("oneway_direction", sa.String(length=16), nullable=False),
        sa.Column("maxspeed_raw", sa.Text()),
        sa.Column("tags", postgresql.JSONB(), nullable=False),
        sa.Column(
            "geometry",
            geoalchemy2.Geometry("LINESTRING", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column("length_m", sa.Double(), nullable=False),
        sa.CheckConstraint("length_m >= 0", name="ck_road_feature_length"),
        sa.CheckConstraint(
            "oneway_direction IN ('forward', 'reverse', 'both', 'unknown')",
            name="ck_road_feature_oneway",
        ),
        sa.CheckConstraint("valid_to > valid_from", name="ck_road_feature_validity"),
        sa.UniqueConstraint(
            "dataset_version_id", "source_id", name="uq_road_feature_version_source"
        ),
    )
    op.create_index(
        "ix_road_feature_version_class",
        "road_feature",
        ["dataset_version_id", "road_class"],
    )
    op.create_index(
        "ix_road_feature_version_source",
        "road_feature",
        ["dataset_version_id", "source_id"],
    )
    op.create_index(
        "ix_road_feature_geometry_gist",
        "road_feature",
        ["geometry"],
        postgresql_using="gist",
    )


def downgrade() -> None:
    op.drop_table("road_feature")
    op.drop_table("dataset_version")
    op.drop_table("study_area")
