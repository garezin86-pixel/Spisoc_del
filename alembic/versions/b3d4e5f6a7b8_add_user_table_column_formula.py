"""add user_custom_table_columns.formula (вычисляемые колонки Smart Tables)

Текст формулы для колонок типа formula (ссылки на колонки — ключи c<id>). Аддитивная миграция: одна необязательная
колонка, существующие данные не меняются.

Revision ID: b3d4e5f6a7b8
Revises: a2c3d4e5f6a7
Create Date: 2026-12-18
"""

import sqlalchemy as sa

from alembic import op

revision = "b3d4e5f6a7b8"
down_revision = "a2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user_custom_table_columns", sa.Column("formula", sa.String(500), nullable=True))


def downgrade() -> None:
    op.drop_column("user_custom_table_columns", "formula")
