"""Smart Tables: администратор таблицы, доступ групп, защищённые колонки, комментарии и файлы строк

Revision ID: c0e1f2a3b4d5
Revises: b9d0e1f2a3c4
"""

import sqlalchemy as sa

from alembic import op

revision = "c0e1f2a3b4d5"
down_revision = "b9d0e1f2a3c4"
branch_labels = None
depends_on = None


def _common() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False),
    ]


def upgrade() -> None:
    op.add_column(
        "user_custom_table_members", sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column(
        "user_custom_table_columns", sa.Column("is_locked", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.create_table(
        "user_table_group_access",
        *_common(),
        sa.Column("table_id", sa.Integer(), sa.ForeignKey("user_custom_tables.id", ondelete="CASCADE"), nullable=False),
        sa.Column("group_id", sa.Integer(), sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False),
        sa.Column("can_edit", sa.Boolean(), nullable=False),
        sa.Column("is_admin", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("table_id", "group_id", name="uq_user_table_group_access"),
    )
    op.create_table(
        "user_table_comments",
        *_common(),
        sa.Column(
            "row_id", sa.Integer(), sa.ForeignKey("user_custom_table_rows.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("text", sa.String(2000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "user_table_files",
        *_common(),
        sa.Column(
            "row_id", sa.Integer(), sa.ForeignKey("user_custom_table_rows.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("storage_url", sa.String(1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    for table, column in (
        ("user_table_group_access", "workspace_id"),
        ("user_table_group_access", "group_id"),
        ("user_table_comments", "workspace_id"),
        ("user_table_comments", "row_id"),
        ("user_table_files", "workspace_id"),
        ("user_table_files", "row_id"),
    ):
        op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade() -> None:
    for table in ("user_table_files", "user_table_comments", "user_table_group_access"):
        op.drop_table(table)
    op.drop_column("user_custom_table_columns", "is_locked")
    op.drop_column("user_custom_table_members", "is_admin")
