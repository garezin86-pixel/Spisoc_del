# src/services/table_cell_service.py
"""Правка одной ячейки таблицы (Smart Tables, этап 5): один способ для всех источников.

Запись всегда идёт через существующие сервисы (ClientService, DealService, DealItemService, CustomFieldService,
UserCustomTableRowService), поэтому проверки, права по ролям, проверка связей и аудит те же, что при правке в карточке:
через таблицу обойти защиту CRM нельзя.

Версия строки (`_version` из ответа таблицы) защищает от затирания чужой правки: если строку с тех пор меняли — 409.
Строка блокируется (FOR UPDATE в PostgreSQL) на время «проверил версию → записал», поэтому две одновременные правки
не пройдут обе. Правка, которая ничего не меняет, версию не трогает.

Какие колонки правятся: только `editable` и не `linked` (см. /meta). Связанные колонки (клиент в таблице сделок,
менеджер по имени) и расчётные — только чтение (422). Свои поля клиента и сделки не меняют саму запись, поэтому при
реальной смене значения версия записи обновляется явно — иначе токен строки не защищал бы свои поля.
"""

from typing import Any

import structlog
from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.client import ClientModel
from src.models.deal import DealModel
from src.models.user import UserModel
from src.repositories.custom_field_repository import CustomFieldRepository
from src.repositories.deal_item_repository import DealItemRepository
from src.schemas.client import ClientUpdate
from src.schemas.deal import DealUpdate
from src.schemas.deal_item import DealItemUpdate
from src.schemas.tables import CellUpdate, CellUpdateResult, TableFilter
from src.schemas.user_custom_table import UserTableRowUpdate
from src.services.client_service import ClientService
from src.services.custom_field_service import CustomFieldService
from src.services.deal_item_service import DealItemService
from src.services.deal_service import DealService
from src.services.row_version import require_current_version
from src.services.table_query_service import TableQueryService
from src.services.table_registry import ColumnDef, parse_user_table_source_key
from src.services.user_custom_table_row_service import UserCustomTableRowService

logger = structlog.get_logger()

_CUSTOM_ENTITY_BY_SOURCE = {"clients": "client", "deals": "deal"}


def _validated(schema: type[BaseModel], column: ColumnDef, value: Any) -> BaseModel:
    """Значение ячейки → схема обновления сервиса. Ошибка проверки — 422 с названием колонки."""
    if column.key not in schema.model_fields:
        raise HTTPException(422, f"Колонку «{column.label}» нельзя править")
    try:
        return schema(**{column.key: value})
    except ValidationError as exc:
        message = str(exc.errors()[0].get("msg", "неверное значение")).removeprefix("Value error, ")
        raise HTTPException(422, f"Колонка «{column.label}»: {message}") from exc


class TableCellService:
    def __init__(
        self,
        session: AsyncSession,
        query_service: TableQueryService,
        client_service: ClientService,
        deal_service: DealService,
        item_service: DealItemService,
        item_repo: DealItemRepository,
        field_service: CustomFieldService,
        field_repo: CustomFieldRepository,
        row_service: UserCustomTableRowService,
    ):
        self.session = session
        self.query_service = query_service
        self.client_service = client_service
        self.deal_service = deal_service
        self.item_service = item_service
        self.item_repo = item_repo
        self.field_service = field_service
        self.field_repo = field_repo
        self.row_service = row_service

    async def _lock(self, model: type[ClientModel] | type[DealModel], row_id: int, what: str):
        """Живая запись под блокировкой до конца транзакции (своя компания — через tenant_scope)."""
        result = await self.session.execute(
            select(model).where(model.id == row_id, model.not_deleted_filter()).with_for_update()
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            raise HTTPException(404, f"{what} не найден")
        return obj

    # ── вход ─────────────────────────────────────────────────────────────────
    async def update_cell(self, source_key: str, row_id: int, data: CellUpdate, user: UserModel) -> CellUpdateResult:
        _, columns = await self.query_service.resolve(source_key, user)
        column = columns.get(data.field)
        if column is None:
            raise HTTPException(422, f"Неизвестная колонка «{data.field}»")
        if column.linked or not column.editable:
            raise HTTPException(422, f"Колонка «{column.label}» только для чтения")

        table_id = parse_user_table_source_key(source_key)
        if table_id is not None:
            await self._update_user_table_cell(table_id, row_id, column, data, user)
        elif column.key.startswith("cf_"):
            await self._update_custom_field(source_key, row_id, column, data, user)
        elif source_key == "clients":
            client = await self._lock(ClientModel, row_id, "Клиент")
            require_current_version(client.updated_at, data.version)
            await self.client_service.update_client(row_id, _validated(ClientUpdate, column, data.value), user)  # type: ignore[arg-type]
        elif source_key == "deals":
            deal = await self._lock(DealModel, row_id, "Сделка")
            require_current_version(deal.updated_at, data.version)
            await self.deal_service.update_deal(row_id, _validated(DealUpdate, column, data.value), user)  # type: ignore[arg-type]
        elif source_key == "deal_items":
            item = await self.item_repo.get_by_id(row_id, for_update=True)
            if item is None:
                raise HTTPException(404, "Позиция не найдена")
            require_current_version(item.updated_at, data.version)
            await self.item_service.update_item(
                item.deal_id,
                item.id,
                _validated(DealItemUpdate, column, data.value),  # type: ignore[arg-type]
                user,
            )
        else:
            raise HTTPException(422, "В этом источнике правка ячеек не поддерживается")

        await logger.ainfo("table_cell_updated", source=source_key, row_id=row_id, field=column.key, user_id=user.id)
        return await self._result(source_key, row_id, column, user)

    # ── виды ячеек ───────────────────────────────────────────────────────────
    async def _update_user_table_cell(
        self, table_id: int, row_id: int, column: ColumnDef, data: CellUpdate, user: UserModel
    ) -> None:
        """Ячейка самостоятельной таблицы: права, типы, связи и версия проверяются сервисом строк."""
        await self.row_service.update_row(
            table_id,
            row_id,
            UserTableRowUpdate(values={column.key: data.value}, version=data.version),
            user,
        )

    async def _update_custom_field(
        self, source_key: str, row_id: int, column: ColumnDef, data: CellUpdate, user: UserModel
    ) -> None:
        field_id = int(column.key.removeprefix("cf_"))
        field = await self.field_repo.get_field(field_id)
        if field is None or field.entity_type != _CUSTOM_ENTITY_BY_SOURCE.get(source_key):
            raise HTTPException(422, f"Неизвестная колонка «{data.field}»")
        model, what = (ClientModel, "Клиент") if field.entity_type == "client" else (DealModel, "Сделка")
        entity = await self._lock(model, row_id, what)
        require_current_version(entity.updated_at, data.version)

        # Версию записи при реальной смене значения обновляет сам CustomFieldService.set_value (в той же транзакции)
        await self.field_service.set_value(field_id, row_id, data.value, user)

    async def _result(self, source_key: str, row_id: int, column: ColumnDef, user: UserModel) -> CellUpdateResult:
        page = await self.query_service.query(
            source_key,
            user,
            [column.key, *column.companions],
            [TableFilter(field="id", op="eq", value=row_id)],
            [],
            1,
            1,
        )
        if not page.items:
            raise HTTPException(404, "Строка не найдена")
        row = page.items[0]
        return CellUpdateResult(source=source_key, id=row["_id"], field=column.key, version=row["_version"], row=row)
