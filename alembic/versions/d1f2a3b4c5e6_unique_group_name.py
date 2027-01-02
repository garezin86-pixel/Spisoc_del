"""Уникальное имя группы в пределах компании

Revision ID: d1f2a3b4c5e6
Revises: c0e1f2a3b4d5
Create Date: 2027-01-02
"""

from alembic import op

revision = "d1f2a3b4c5e6"
down_revision = "c0e1f2a3b4d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Уже существующие одноимённые группы: первая сохраняет имя, к остальным добавляется « (№ id)»
    op.execute(
        """
        UPDATE groups SET name = name || ' (№ ' || id || ')'
        WHERE EXISTS (
            SELECT 1 FROM groups AS g
            WHERE g.workspace_id = groups.workspace_id AND g.name = groups.name AND g.id < groups.id
        )
        """
    )
    op.create_unique_constraint("uq_groups_workspace_name", "groups", ["workspace_id", "name"])


def downgrade() -> None:
    op.drop_constraint("uq_groups_workspace_name", "groups", type_="unique")
