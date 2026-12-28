"""Smart Tables: связи между своими таблицами

Revision ID: b9d0e1f2a3c4
Revises: a8c9d0e1f2b3
"""

import sqlalchemy as sa

from alembic import op

revision = "b9d0e1f2a3c4"
down_revision = "a8c9d0e1f2b3"
branch_labels = None
depends_on = None

LINKS = "user_custom_table_links"


def upgrade() -> None:
    op.add_column("user_custom_table_cells", sa.Column("value_links", sa.Text(), nullable=True))
    op.add_column("user_custom_table_columns", sa.Column("config", sa.JSON(none_as_null=True), nullable=True))
    op.create_table(
        LINKS,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False),
        sa.Column(
            "column_id", sa.Integer(), sa.ForeignKey("user_custom_table_columns.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "row_id", sa.Integer(), sa.ForeignKey("user_custom_table_rows.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "target_row_id",
            sa.Integer(),
            sa.ForeignKey("user_custom_table_rows.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index("ix_user_custom_table_links_workspace_id", LINKS, ["workspace_id"])
    op.create_index("ix_user_custom_table_links_row", LINKS, ["row_id", "column_id"])
    op.create_index("ix_user_custom_table_links_target", LINKS, ["target_row_id"])


def downgrade() -> None:
    for name in ("target", "row", "workspace_id"):
        op.drop_index(f"ix_user_custom_table_links_{name}", table_name=LINKS)
    op.drop_table(LINKS)
    op.drop_column("user_custom_table_columns", "config")
    op.drop_column("user_custom_table_cells", "value_links")
