"""Smart Tables: обязательность, значение по умолчанию, описание, длина текста и режим проверки колонки

Revision ID: d5f6a7b8c0e1
Revises: c4e5f6a7b9d0
"""

import sqlalchemy as sa

from alembic import op

revision = "d5f6a7b8c0e1"
down_revision = "c4e5f6a7b9d0"
branch_labels = None
depends_on = None

TABLE = "user_custom_table_columns"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column(TABLE, sa.Column("default_value", sa.String(2000), nullable=True))
    op.add_column(TABLE, sa.Column("description", sa.String(500), nullable=True))
    op.add_column(TABLE, sa.Column("max_length", sa.Integer(), nullable=True))
    op.add_column(TABLE, sa.Column("check_mode", sa.String(5), nullable=False, server_default="block"))


def downgrade() -> None:
    for name in ("check_mode", "max_length", "description", "default_value", "is_required"):
        op.drop_column(TABLE, name)
