"""индекс по spisok_del.project_id

Счётчики задач проекта, права «исполнитель задачи видит проект» и ON DELETE SET NULL при удалении проекта ищут задачи
по project_id, а PostgreSQL индекс на внешний ключ сам не создаёт: на 100 000 задач это полный просмотр таблицы
на каждый такой запрос. Индекс частичный (project_id IS NOT NULL): большинство задач вне проектов.

Revision ID: y0a1b2c3d4e5
Revises: x9f0a1b2c3d4
Create Date: 2026-12-06
"""

import sqlalchemy as sa

from alembic import op

revision = "y0a1b2c3d4e5"
down_revision = "x9f0a1b2c3d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_spisok_del_project_id",
        "spisok_del",
        ["project_id"],
        postgresql_where=sa.text("project_id IS NOT NULL"),
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("ix_spisok_del_project_id", table_name="spisok_del", if_exists=True)
