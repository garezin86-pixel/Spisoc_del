"""add table_cell_fills (заливка ячеек Smart Tables)

Цвет заливки ячейки таблицы: (источник, строка, колонка) → имя цвета из белого списка.
Аддитивная миграция: только новая таблица, существующие таблицы не меняются.

Revision ID: a2c3d4e5f6a7
Revises: z1b2c3d4e5f6
Create Date: 2026-12-18
"""

import sqlalchemy as sa

from alembic import op

revision = "a2c3d4e5f6a7"
down_revision = "z1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "table_cell_fills",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("row_id", sa.Integer(), nullable=False),
        sa.Column("column_key", sa.String(64), nullable=False),
        sa.Column("color", sa.String(16), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "source", "row_id", "column_key", name="uq_table_cell_fills_cell"),
    )
    op.create_index("ix_table_cell_fills_workspace_id", "table_cell_fills", ["workspace_id"])
    op.create_index("ix_table_cell_fills_source_row", "table_cell_fills", ["workspace_id", "source", "row_id"])


def downgrade() -> None:
    op.drop_index("ix_table_cell_fills_source_row", table_name="table_cell_fills")
    op.drop_index("ix_table_cell_fills_workspace_id", table_name="table_cell_fills")
    op.drop_table("table_cell_fills")
