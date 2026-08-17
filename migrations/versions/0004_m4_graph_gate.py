"""Create M4 graph analysis, metrics, issues, and gate results.

Revision ID: 0004_m4
Revises: 0003_m3
"""

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_m4"
down_revision: str | None = "0003_m3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "graph_run",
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
        sa.Column("issue_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "baseline_version_id <> candidate_version_id",
            name="ck_graph_run_distinct_versions",
        ),
        sa.CheckConstraint("issue_count >= 0", name="ck_graph_run_issue_count"),
        sa.UniqueConstraint(
            "baseline_version_id",
            "candidate_version_id",
            "settings_sha256",
            name="uq_graph_run_identity",
        ),
    )
    op.create_index(
        "ix_graph_run_versions", "graph_run", ["baseline_version_id", "candidate_version_id"]
    )
    op.create_table(
        "graph_issue",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "graph_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("graph_run.id", ondelete="CASCADE"),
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
        sa.CheckConstraint("severity IN ('error', 'warning')", name="ck_graph_issue_severity"),
        sa.CheckConstraint(
            "rule_id IN ('RG301_REACHABILITY_LOSS', 'RG302_ROUTE_STRETCH', "
            "'RG303_SMALL_EDIT_LARGE_IMPACT')",
            name="ck_graph_issue_rule_id",
        ),
    )
    op.create_index("ix_graph_issue_run_rule", "graph_issue", ["graph_run_id", "rule_id"])
    op.create_index("ix_graph_issue_run_severity", "graph_issue", ["graph_run_id", "severity"])
    op.create_index(
        "ix_graph_issue_evidence_geometry_gist",
        "graph_issue",
        ["evidence_geometry"],
        postgresql_using="gist",
    )
    op.create_table(
        "metric_result",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "graph_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("graph_run.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("metric_name", sa.String(length=100), nullable=False),
        sa.Column("dimensions", postgresql.JSONB(), nullable=False),
        sa.Column("value", sa.Double(), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("parameters", postgresql.JSONB(), nullable=False),
        sa.UniqueConstraint("graph_run_id", "metric_name", name="uq_metric_result_run_name"),
    )
    op.create_index("ix_metric_result_run", "metric_result", ["graph_run_id"])
    op.create_table(
        "gate_result",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "validation_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("validation_run.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "graph_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("graph_run.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("settings_sha256", sa.String(length=64), nullable=False),
        sa.Column("settings", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("triggered_rules", postgresql.JSONB(), nullable=False),
        sa.Column("summary", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("status IN ('PASS', 'WARN', 'FAIL')", name="ck_gate_result_status"),
        sa.UniqueConstraint(
            "validation_run_id",
            "graph_run_id",
            "settings_sha256",
            name="uq_gate_result_identity",
        ),
    )
    op.create_index("ix_gate_result_status", "gate_result", ["status"])


def downgrade() -> None:
    op.drop_table("gate_result")
    op.drop_table("metric_result")
    op.drop_table("graph_issue")
    op.drop_table("graph_run")
