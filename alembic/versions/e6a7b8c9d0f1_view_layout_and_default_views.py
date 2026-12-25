"""Smart Tables: оформление и группировка в виде, стартовый вид пользователя

Revision ID: e6a7b8c9d0f1
Revises: d5f6a7b8c0e1
"""

import sqlalchemy as sa

from alembic import op

revision = "e6a7b8c9d0f1"
down_revision = "d5f6a7b8c0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("table_views", sa.Column("layout", sa.JSON(none_as_null=True), nullable=True))
    op.create_table(
        "table_view_defaults",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("view_key", sa.String(64), nullable=False),
        sa.UniqueConstraint("user_id", "source", name="uq_table_view_defaults_user_source"),
    )
    op.create_index("ix_table_view_defaults_workspace_id", "table_view_defaults", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_table_view_defaults_workspace_id", table_name="table_view_defaults")
    op.drop_table("table_view_defaults")
    op.drop_column("table_views", "layout")
