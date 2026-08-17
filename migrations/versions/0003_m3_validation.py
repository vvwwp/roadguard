"""Create M3 validation runs and structured issues.

Revision ID: 0003_m3
Revises: 0002_m2
"""

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_m3"
down_revision: str | None = "0002_m2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "validation_run",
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
        sa.Column(
            "diff_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("diff_run.id", ondelete="SET NULL"),
        ),
        sa.Column("settings_sha256", sa.String(length=64), nullable=False),
        sa.Column("settings", postgresql.JSONB(), nullable=False),
        sa.Column("summary", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("issue_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "baseline_version_id <> candidate_version_id",
            name="ck_validation_run_distinct_versions",
        ),
        sa.CheckConstraint("issue_count >= 0", name="ck_validation_run_issue_count"),
        sa.UniqueConstraint(
            "baseline_version_id",
            "candidate_version_id",
            "settings_sha256",
            name="uq_validation_run_identity",
        ),
    )
    op.create_index(
        "ix_validation_run_versions",
        "validation_run",
        ["baseline_version_id", "candidate_version_id"],
    )
    op.create_table(
        "validation_issue",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "validation_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("validation_run.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("feature_source_ids", postgresql.JSONB(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("actual", postgresql.JSONB(), nullable=False),
        sa.Column("expected", postgresql.JSONB(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
        sa.Column(
            "evidence_geometry",
            geoalchemy2.Geometry("GEOMETRY", srid=4326, spatial_index=False),
        ),
        sa.CheckConstraint("severity IN ('error', 'warning')", name="ck_validation_issue_severity"),
        sa.CheckConstraint(
            "rule_id IN ("
            "'RG001_REQUIRED_ID', 'RG002_GEOMETRY_VALID', 'RG003_COORDINATE_BOUNDS', "
            "'RG004_LENGTH_OUTLIER', 'RG101_ROAD_CLASS_VALID', 'RG102_ONEWAY_TRANSITION', "
            "'RG103_ATTRIBUTE_REGRESSION', 'RG201_DUPLICATE_SEGMENT', "
            "'RG202_NEAR_MISS_ENDPOINT', 'RG203_COMPONENT_REGRESSION')",
            name="ck_validation_issue_rule_id",
        ),
    )
    op.create_index(
        "ix_validation_issue_run_rule", "validation_issue", ["validation_run_id", "rule_id"]
    )
    op.create_index(
        "ix_validation_issue_run_severity", "validation_issue", ["validation_run_id", "severity"]
    )
    op.create_index(
        "ix_validation_issue_evidence_geometry_gist",
        "validation_issue",
        ["evidence_geometry"],
        postgresql_using="gist",
    )


def downgrade() -> None:
    op.drop_table("validation_issue")
    op.drop_table("validation_run")
