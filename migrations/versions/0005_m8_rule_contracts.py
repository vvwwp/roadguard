"""Add the M8 graph mapping-loss rule contract.

Revision ID: 0005_m8
Revises: 0004_m4
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_m8"
down_revision: str | None = "0004_m4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_graph_issue_rule_id", "graph_issue", type_="check")
    op.create_check_constraint(
        "ck_graph_issue_rule_id",
        "graph_issue",
        "rule_id IN ('RG301_REACHABILITY_LOSS', 'RG302_ROUTE_STRETCH', "
        "'RG303_SMALL_EDIT_LARGE_IMPACT', 'RG304_SAMPLE_MAPPING_LOSS')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_graph_issue_rule_id", "graph_issue", type_="check")
    op.create_check_constraint(
        "ck_graph_issue_rule_id",
        "graph_issue",
        "rule_id IN ('RG301_REACHABILITY_LOSS', 'RG302_ROUTE_STRETCH', "
        "'RG303_SMALL_EDIT_LARGE_IMPACT')",
    )
