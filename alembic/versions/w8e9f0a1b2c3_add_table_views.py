"""add table_views (сохранённые виды таблиц)

Smart Tables, этап 8: именованный набор колонок, фильтров и сортировки источника; личные и общие виды.
Аддитивная миграция: только новая таблица, существующие таблицы не меняются.

Revision ID: w8e9f0a1b2c3
Revises: v7d8e9f0a1b2
Create Date: 2026-11-30
"""

import sqlalchemy as sa

from alembic import op

revision = "w8e9f0a1b2c3"
down_revision = "v7d8e9f0a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "table_views",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("visibility", sa.String(10), nullable=False, server_default="private"),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("columns", sa.JSON(), nullable=False),
        sa.Column("filters", sa.JSON(), nullable=False),
        sa.Column("sort", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_table_views_workspace_id", "table_views", ["workspace_id"])
    op.create_index("ix_table_views_source", "table_views", ["source"])
    op.create_index("ix_table_views_owner_id", "table_views", ["owner_id"])


def downgrade() -> None:
    op.drop_index("ix_table_views_owner_id", table_name="table_views")
    op.drop_index("ix_table_views_source", table_name="table_views")
    op.drop_index("ix_table_views_workspace_id", table_name="table_views")
    op.drop_table("table_views")
