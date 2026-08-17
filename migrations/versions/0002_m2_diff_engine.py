"""Create M2 diff run and road change storage.

Revision ID: 0002_m2
Revises: 0001_m1
"""

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_m2"
down_revision: str | None = "0001_m1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "diff_run",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "baseline_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dataset_version.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "candidate_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dataset_version.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("settings_sha256", sa.String(length=64), nullable=False),
        sa.Column("settings", postgresql.JSONB(), nullable=False),
        sa.Column("summary", postgresql.JSONB(), nullable=False),
        sa.Column("change_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "baseline_version_id <> candidate_version_id",
            name="ck_diff_run_distinct_versions",
        ),
        sa.CheckConstraint("change_count >= 0", name="ck_diff_run_change_count"),
        sa.UniqueConstraint(
            "baseline_version_id",
            "candidate_version_id",
            "settings_sha256",
            name="uq_diff_run_identity",
        ),
    )
    op.create_index(
        "ix_diff_run_versions",
        "diff_run",
        ["baseline_version_id", "candidate_version_id"],
    )
    op.create_table(
        "road_change",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "diff_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("diff_run.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("match_group_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("change_type", sa.String(length=48), nullable=False),
        sa.Column("match_level", sa.String(length=24), nullable=False),
        sa.Column("match_direction", sa.String(length=24), nullable=False),
        sa.Column("baseline_source_ids", postgresql.JSONB(), nullable=False),
        sa.Column("candidate_source_ids", postgresql.JSONB(), nullable=False),
        sa.Column("changed_fields", postgresql.JSONB(), nullable=False),
        sa.Column("hausdorff_distance_m", sa.Double()),
        sa.Column("length_change_ratio", sa.Double()),
        sa.Column("grid_cell", sa.Text(), nullable=False),
        sa.Column(
            "before_geometry",
            geoalchemy2.Geometry("MULTILINESTRING", srid=4326, spatial_index=False),
        ),
        sa.Column(
            "after_geometry",
            geoalchemy2.Geometry("MULTILINESTRING", srid=4326, spatial_index=False),
        ),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
        sa.CheckConstraint(
            "change_type IN ('added', 'removed', 'geometry_changed', 'attribute_changed', "
            "'geometry_and_attribute_changed', 'split', 'merge', 'unchanged')",
            name="ck_road_change_type",
        ),
        sa.CheckConstraint(
            "match_level IN ('id_match', 'geometry_overlap', 'unmatched')",
            name="ck_road_change_match_level",
        ),
        sa.CheckConstraint(
            "match_direction IN ('one_to_one', 'one_to_many', 'many_to_one', "
            "'baseline_only', 'candidate_only')",
            name="ck_road_change_match_direction",
        ),
    )
    op.create_index("ix_road_change_run_type", "road_change", ["diff_run_id", "change_type"])
    op.create_index("ix_road_change_run_grid", "road_change", ["diff_run_id", "grid_cell"])
    op.create_index(
        "ix_road_change_before_geometry_gist",
        "road_change",
        ["before_geometry"],
        postgresql_using="gist",
    )
    op.create_index(
        "ix_road_change_after_geometry_gist",
        "road_change",
        ["after_geometry"],
        postgresql_using="gist",
    )


def downgrade() -> None:
    op.drop_table("road_change")
    op.drop_table("diff_run")
