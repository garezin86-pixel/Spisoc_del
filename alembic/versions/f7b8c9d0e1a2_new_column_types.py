"""Smart Tables: новые типы колонок

Revision ID: f7b8c9d0e1a2
Revises: e6a7b8c9d0f1

value_text больше не входит в покрывающий индекс: значение длиннее ~2700 байт (например, 1500 русских букв без
повторов) не помещалось в запись индекса и не сохранялось.
"""

import sqlalchemy as sa

from alembic import op

revision = "f7b8c9d0e1a2"
down_revision = "e6a7b8c9d0f1"
branch_labels = None
depends_on = None

CELLS = "user_custom_table_cells"
COLUMNS = "user_custom_table_columns"
INDEX = "ix_user_custom_table_cells_cover"


def _index(include: list[str]) -> None:
    op.create_index(INDEX, CELLS, ["row_id", "column_id"], postgresql_include=include)


def upgrade() -> None:
    op.drop_index(INDEX, table_name=CELLS)
    with op.batch_alter_table(CELLS) as batch:
        batch.alter_column("value_text", type_=sa.Text(), existing_type=sa.String(2000), existing_nullable=True)
        batch.add_column(sa.Column("value_datetime", sa.DateTime(timezone=True), nullable=True))
    _index(["workspace_id", "value_number", "value_date", "value_bool", "value_ref", "value_datetime"])
    with op.batch_alter_table(COLUMNS) as batch:
        batch.alter_column("data_type", type_=sa.String(16), existing_type=sa.String(10), existing_nullable=False)
        batch.add_column(sa.Column("currency", sa.String(3), nullable=True))


def downgrade() -> None:
    # Откат возможен, только пока нет колонок новых типов и длинных значений: иначе данные пришлось бы терять
    bind = op.get_bind()
    used = bind.execute(
        sa.text(
            "SELECT count(*) FROM user_custom_table_columns WHERE data_type NOT IN "
            "('text','number','date','boolean','select','client','deal','user','formula')"
        )
    ).scalar()
    if used:
        raise RuntimeError(f"Есть колонки новых типов ({used}): сначала смените их тип или удалите из базы")
    op.drop_index(INDEX, table_name=CELLS)
    with op.batch_alter_table(CELLS) as batch:
        batch.drop_column("value_datetime")
        batch.alter_column("value_text", type_=sa.String(2000), existing_type=sa.Text(), existing_nullable=True)
    _index(["workspace_id", "value_text", "value_number", "value_date", "value_bool", "value_ref"])
    with op.batch_alter_table(COLUMNS) as batch:
        batch.drop_column("currency")
        batch.alter_column("data_type", type_=sa.String(10), existing_type=sa.String(16), existing_nullable=False)
