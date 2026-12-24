"""Smart Tables: запрет повторов и диапазон чисел у колонок, общие правила условного форматирования

Revision ID: c4e5f6a7b9d0
Revises: b3d4e5f6a7b8
"""

import sqlalchemy as sa

from alembic import op

revision = "c4e5f6a7b9d0"
down_revision = "b3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_custom_table_columns",
        sa.Column("is_unique", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("user_custom_table_columns", sa.Column("min_value", sa.Numeric(18, 4), nullable=True))
    op.add_column("user_custom_table_columns", sa.Column("max_value", sa.Numeric(18, 4), nullable=True))
    op.create_table(
        "table_rules",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "source", name="uq_table_rules_source"),
    )
    op.create_index("ix_table_rules_workspace_id", "table_rules", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_table_rules_workspace_id", table_name="table_rules")
    op.drop_table("table_rules")
    op.drop_column("user_custom_table_columns", "max_value")
    op.drop_column("user_custom_table_columns", "min_value")
    op.drop_column("user_custom_table_columns", "is_unique")
