# src/services/table_cell_service.py
"""Правка одной ячейки таблицы (Smart Tables, этап 5): один способ для всех источников.

Запись всегда идёт через существующие сервисы (ClientService, DealService, DealItemService, CustomFieldService,
UserCustomTableRowService), поэтому проверки, права по ролям, проверка связей и аудит те же, что при правке в карточке:
через таблицу обойти защиту CRM нельзя.

Вставка диапазона (`paste`, этап 10) применяет много ячеек теми же путями, но одной транзакцией: «всё или ничего».
Сервисы коммитят сами, поэтому на время вставки `commit()` сессии превращается во `flush()` (`deferred_commit`), а
настоящий коммит или откат делает `paste` в конце. Запись идёт только через ORM-объекты сервисов, поэтому аудит,
версии строк и события `rows_changed` срабатывают так же, как при правке одной ячейки (массовый UPDATE они бы не
увидели).
Ошибки собираются по ячейкам, а не по первой; есть хоть одна — откатывается всё. `dry_run` записывает и откатывает.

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

from src.db.deferred_commit import deferred_commit
from src.models.client import ClientModel
from src.models.deal import DealModel
from src.models.user import UserModel
from src.repositories.custom_field_repository import CustomFieldRepository
from src.repositories.deal_item_repository import DealItemRepository
from src.schemas.client import ClientUpdate
from src.schemas.deal import DealUpdate
from src.schemas.deal_item import DealItemUpdate
from src.schemas.tables import (
    CellUpdate,
    CellUpdateResult,
    PasteCode,
    PasteError,
    PasteRequest,
    PasteResult,
    PasteRow,
    TableFilter,
)
from src.schemas.user_custom_table import UserTableRowUpdate
from src.services.client_service import ClientService
from src.services.custom_field_service import CustomFieldService
from src.services.deal_item_service import DealItemService
from src.services.deal_service import DealService
from src.services.row_version import require_current_version
from src.services.table_query_service import TableQueryService
from src.services.table_registry import ColumnDef, parse_user_table_source_key
from src.services.table_task_writer import TableTaskWriter
from src.services.user_custom_table_row_service import UserCustomTableRowService

logger = structlog.get_logger()

_CUSTOM_ENTITY_BY_SOURCE = {"clients": "client", "deals": "deal"}

# Код ошибки вставки по статусу сервиса. Ошибка строки целиком (нет строки, её уже изменили) относится ко всем её
# ячейкам.
_PASTE_CODES: dict[int, PasteCode] = {
    400: "invalid",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    422: "invalid",
}
_PASTE_WHOLE_ROW = (404, 409)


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
        self.tasks = TableTaskWriter(session)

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
    @staticmethod
    def _editable_column(columns: dict[str, ColumnDef], field: str) -> ColumnDef:
        column = columns.get(field)
        if column is None:
            raise HTTPException(422, f"Неизвестная колонка «{field}»")
        if column.linked or not column.editable:
            raise HTTPException(422, f"Колонка «{column.label}» только для чтения")
        return column

    async def update_cell(self, source_key: str, row_id: int, data: CellUpdate, user: UserModel) -> CellUpdateResult:
        _, columns = await self.query_service.resolve(source_key, user)
        column = self._editable_column(columns, data.field)
        await self._apply(source_key, row_id, column, data, user)
        await self.session.commit()  # правка без изменений ничего не коммитит сама: снять блокировку строки
        await self.tasks.flush_effects()
        await logger.ainfo("table_cell_updated", source=source_key, row_id=row_id, field=column.key, user_id=user.id)
        result = await self._result(source_key, row_id, column, user)
        return result.model_copy(update={"warnings": list(self.row_service.warnings)})

    async def _apply(self, source_key: str, row_id: int, column: ColumnDef, data: CellUpdate, user: UserModel) -> None:
        """Записать значение ячейки через сервис её вида (права, проверки, версия, аудит — как в карточке)."""
        table_id = parse_user_table_source_key(source_key)
        if source_key == "tasks":
            await self.tasks.apply(row_id, column, data.value, data.version, user)
        elif table_id is not None:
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

    # ── вставка диапазона (этап 10) ──────────────────────────────────────────
    async def paste(self, source_key: str, data: PasteRequest, user: UserModel) -> PasteResult:
        """Применяет значения ячеек многих строк одной транзакцией. Ошибки — по ячейкам; есть хоть одна, и все записи
        откатываются. `dry_run` проверяет так же и откатывает всегда: запись, аудит и события не остаются."""
        _, columns = await self.query_service.resolve(source_key, user)
        user_id = user.id  # после rollback() объекты сессии устарели: читать их атрибуты уже нельзя
        errors: list[PasteError] = []
        try:
            async with deferred_commit(self.session):
                for row in data.rows:
                    errors.extend(await self._paste_row(source_key, columns, row, user))
        except BaseException:
            await self.session.rollback()
            self.tasks.discard()
            raise
        cells = sum(len(r.values) for r in data.rows)
        if errors or data.dry_run:
            await self.session.rollback()
            self.tasks.discard()
        else:
            await self.session.commit()
            await self.tasks.flush_effects()
        applied = not errors and not data.dry_run
        await logger.ainfo(
            "table_pasted",
            source=source_key,
            rows=len(data.rows),
            cells=cells,
            errors=len(errors),
            applied=applied,
            dry_run=data.dry_run,
            user_id=user_id,
        )
        return PasteResult(
            source=source_key,
            dry_run=data.dry_run,
            valid=not errors,
            applied=applied,
            rows=len(data.rows),
            cells=cells,
            errors=errors,
            warnings=list(dict.fromkeys(self.row_service.warnings))[:50],
        )

    async def _paste_row(
        self, source_key: str, columns: dict[str, ColumnDef], row: PasteRow, user: UserModel
    ) -> list[PasteError]:
        """Ячейки одной строки по порядку. Версию проверяет только первая записанная ячейка: после неё строка уже
        изменена нами самими. Нет строки или её уже изменили — ошибка у каждой ячейки строки, остальные не пробуем."""
        errors: list[PasteError] = []
        version = row.version
        fields = list(row.values)
        for index, field in enumerate(fields):
            try:
                column = self._editable_column(columns, field)
                await self._apply(
                    source_key,
                    row.row_id,
                    column,
                    CellUpdate(field=field, value=row.values[field], version=version),
                    user,
                )
            except HTTPException as exc:
                code = _PASTE_CODES.get(exc.status_code)
                if code is None:
                    raise
                failed = fields[index:] if exc.status_code in _PASTE_WHOLE_ROW else [field]
                errors.extend(
                    PasteError(row_id=row.row_id, field=f, code=code, message=str(exc.detail)) for f in failed
                )  # type: ignore[arg-type]
                if exc.status_code in _PASTE_WHOLE_ROW:
                    break
            else:
                version = None
        return errors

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
