# src/repositories/user_custom_table_row_repository.py
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.client import ClientModel
from src.models.deal import DealModel
from src.models.user import UserModel
from src.models.user_custom_table import (
    UserCustomTableCellModel,
    UserCustomTableColumnModel,
    UserCustomTableRowModel,
)


class UserCustomTableRowRepository:
    """Репозиторий строк и ячеек самостоятельных таблиц. Изоляция по компании — слушатель tenant_scope;
    здесь — мягкое удаление строк."""

    def __init__(self, session: AsyncSession):
        self.session = session

    def set_audit_user(self, user_id: int | None) -> None:
        self.session.info["audit_user_id"] = user_id

    async def count_rows(self, table_id: int) -> int:
        return int(
            (
                await self.session.scalar(
                    select(func.count())
                    .select_from(UserCustomTableRowModel)
                    .where(
                        UserCustomTableRowModel.table_id == table_id,
                        UserCustomTableRowModel.not_deleted_filter(),
                    )
                )
            )
            or 0
        )

    async def list_rows(self, table_id: int, offset: int, limit: int) -> list[UserCustomTableRowModel]:
        result = await self.session.execute(
            select(UserCustomTableRowModel)
            .where(
                UserCustomTableRowModel.table_id == table_id,
                UserCustomTableRowModel.not_deleted_filter(),
            )
            .order_by(UserCustomTableRowModel.id)
            .offset(offset)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_row(self, table_id: int, row_id: int, for_update: bool = False) -> UserCustomTableRowModel | None:
        """for_update=True блокирует строку до конца транзакции (в PostgreSQL), чтобы проверка версии и запись
        не разошлись при одновременной правке; в SQLite блокировка не нужна и игнорируется.
        """
        query = select(UserCustomTableRowModel).where(
            UserCustomTableRowModel.id == row_id,
            UserCustomTableRowModel.table_id == table_id,
            UserCustomTableRowModel.not_deleted_filter(),
        )
        if for_update:
            query = query.with_for_update()
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def get_deleted_row(self, table_id: int, row_id: int) -> UserCustomTableRowModel | None:
        """Удалённая (мягко) строка таблицы: нужна для восстановления («Отменить» удаление)."""
        result = await self.session.execute(
            select(UserCustomTableRowModel).where(
                UserCustomTableRowModel.id == row_id,
                UserCustomTableRowModel.table_id == table_id,
                UserCustomTableRowModel.deleted_at.isnot(None),
            )
        )
        return result.scalar_one_or_none()

    async def restore_row(self, row: UserCustomTableRowModel) -> None:
        row.restore(self.session)
        await self.session.commit()

    async def lock_columns(self, column_ids: Sequence[int]) -> None:
        """Блокирует активные колонки с запретом повторов до конца транзакции."""
        if column_ids:
            await self.session.execute(
                select(UserCustomTableColumnModel.id)
                .where(
                    UserCustomTableColumnModel.id.in_(list(column_ids)),
                    UserCustomTableColumnModel.not_deleted_filter(),
                )
                .order_by(UserCustomTableColumnModel.id)
                .with_for_update()
            )

    async def column_values(
        self,
        table_id: int,
        column_id: int,
        value_attr: str,
        equals: object = None,
        exclude_row_id: int | None = None,
    ) -> list[tuple[int, object]]:
        """Заполненные значения колонки в живых строках: [(id строки, значение)]."""
        cell, row = UserCustomTableCellModel, UserCustomTableRowModel
        value = getattr(cell, value_attr)
        query = (
            select(row.id, value)
            .join(cell, cell.row_id == row.id)
            .where(
                row.table_id == table_id,
                row.not_deleted_filter(),
                cell.column_id == column_id,
                value.isnot(None),
            )
            .order_by(row.id)
        )
        if equals is not None:
            query = query.where(value == equals)
        if exclude_row_id is not None:
            query = query.where(row.id != exclude_row_id)
        return [(row_id, v) for row_id, v in (await self.session.execute(query)).all()]

    async def rows_without_value(self, table_id: int, column_id: int, value_attr: str) -> list[UserCustomTableRowModel]:
        """Живые строки, у которых колонка не заполнена."""
        cell, row = UserCustomTableCellModel, UserCustomTableRowModel
        filled = select(cell.row_id).where(cell.column_id == column_id, getattr(cell, value_attr).isnot(None))
        query = select(row).where(row.table_id == table_id, row.not_deleted_filter(), row.id.not_in(filled))
        return list((await self.session.execute(query.order_by(row.id))).scalars().all())

    async def link_names(self, data_type: str, ids: set[int]) -> dict[int, str]:
        """Названия связанных записей: клиент, сделка, пользователь. Удалённые клиенты и сделки не называются."""
        if not ids:
            return {}
        if data_type == "client":
            query = select(ClientModel.id, ClientModel.name).where(
                ClientModel.id.in_(ids), ClientModel.not_deleted_filter()
            )
        elif data_type == "deal":
            query = select(DealModel.id, DealModel.title).where(DealModel.id.in_(ids), DealModel.not_deleted_filter())
        else:
            query = select(UserModel.id, UserModel.username).where(UserModel.id.in_(ids))
        return {found: name for found, name in (await self.session.execute(query)).all()}

    async def list_cells(self, row_ids: Sequence[int]) -> list[UserCustomTableCellModel]:
        if not row_ids:
            return []
        result = await self.session.execute(
            select(UserCustomTableCellModel).where(UserCustomTableCellModel.row_id.in_(list(row_ids)))
        )
        return list(result.scalars().all())

    async def create_row(
        self, row: UserCustomTableRowModel, cells: list[UserCustomTableCellModel]
    ) -> UserCustomTableRowModel:
        """Строка вместе с заполненными ячейками одной транзакцией."""
        self.session.add(row)
        await self.session.flush()
        for cell in cells:
            cell.row_id = row.id
            self.session.add(cell)
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def save_row(self, row: UserCustomTableRowModel) -> UserCustomTableRowModel:
        """Фиксирует изменения строки и её ячеек (ячейки уже изменены в сессии)."""
        await self.session.commit()
        await self.session.refresh(row)
        return row

    def add_cell(self, cell: UserCustomTableCellModel) -> None:
        self.session.add(cell)

    async def soft_delete_row(self, row: UserCustomTableRowModel) -> None:
        row.soft_delete(self.session)
        await self.session.commit()
