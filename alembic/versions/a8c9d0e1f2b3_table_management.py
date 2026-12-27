"""Smart Tables: папки, шаблоны, архив и журнал операций

Revision ID: a8c9d0e1f2b3
Revises: f7b8c9d0e1a2
"""

import sqlalchemy as sa

from alembic import op

revision = "a8c9d0e1f2b3"
down_revision = "f7b8c9d0e1a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user_custom_tables", sa.Column("folder", sa.String(80), nullable=True))
    op.add_column(
        "user_custom_tables", sa.Column("is_template", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column("user_custom_tables", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "user_table_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("table_id", sa.Integer(), sa.ForeignKey("user_custom_tables.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_user_table_events_workspace_id", "user_table_events", ["workspace_id"])
    op.create_index("ix_user_table_events_table_id", "user_table_events", ["table_id"])


def downgrade() -> None:
    op.drop_index("ix_user_table_events_table_id", table_name="user_table_events")
    op.drop_index("ix_user_table_events_workspace_id", table_name="user_table_events")
    op.drop_table("user_table_events")
    for name in ("archived_at", "is_template", "folder"):
        op.drop_column("user_custom_tables", name)
