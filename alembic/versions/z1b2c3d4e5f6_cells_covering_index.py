"""покрывающий индекс по ячейкам самостоятельных таблиц

Значение ячейки при сортировке, фильтре и сводке берётся коррелированным подзапросом по паре (строка, колонка).
Индекс (row_id, column_id) INCLUDE (значения) позволяет читать значение прямо из индекса (index-only scan) без
обращения к таблице. На 100 000 строк × 5 колонок: сортировка по числу 272 → 129 мс, фильтр «содержит» 342 → 169 мс.
Цена: около 23 МБ на 500 000 ячеек и чуть более дорогая запись ячейки.

Revision ID: z1b2c3d4e5f6
Revises: y0a1b2c3d4e5
Create Date: 2026-12-06
"""

from alembic import op

revision = "z1b2c3d4e5f6"
down_revision = "y0a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_user_custom_table_cells_cover",
        "user_custom_table_cells",
        ["row_id", "column_id"],
        postgresql_include=["workspace_id", "value_text", "value_number", "value_date", "value_bool", "value_ref"],
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("ix_user_custom_table_cells_cover", table_name="user_custom_table_cells", if_exists=True)
