# src/routers/tables_router.py
"""Smart Tables: таблицы как живые запросы к данным CRM (этап 1) и правка ячеек (этап 5).

Чтение — GET (а не POST), чтобы read-only токены (PAT) тоже могли читать таблицы: мутирующими считаются
только POST/PUT/PATCH/DELETE. Фильтры и сортировка передаются JSON-строкой в query-параметре.
Правка ячейки — PATCH: одна ячейка за запрос, запись идёт через те же сервисы, что и в карточках.
"""

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import TypeAdapter, ValidationError

from src.core.dependencies import get_current_user
from src.db import SessionDep
from src.models.user import UserModel
from src.repositories.client_repository import ClientRepository
from src.repositories.custom_field_repository import CustomFieldRepository
from src.repositories.deal_item_repository import DealItemRepository
from src.repositories.deal_repository import DealRepository
from src.repositories.table_repository import TableRepository
from src.repositories.user_custom_table_repository import UserCustomTableRepository
from src.repositories.user_custom_table_row_repository import UserCustomTableRowRepository
from src.repositories.users_repository import UserRepository
from src.schemas.tables import (
    CellUpdate,
    CellUpdateResult,
    SourceSchema,
    TableFilter,
    TableMetaSchema,
    TableRowsSchema,
    TableSort,
)
from src.services.client_service import ClientService
from src.services.custom_field_service import CustomFieldService
from src.services.deal_item_service import DealItemService
from src.services.deal_service import DealService
from src.services.table_cell_service import TableCellService
from src.services.table_query_service import TableQueryService
from src.services.user_custom_table_row_service import UserCustomTableRowService
from src.services.user_custom_table_service import UserCustomTableService

router = APIRouter(prefix="/tables", tags=["Tables"])

_FILTERS = TypeAdapter(list[TableFilter])
_SORTS = TypeAdapter(list[TableSort])


def get_table_service(session: SessionDep) -> TableQueryService:
    return TableQueryService(TableRepository(session))


def get_cell_service(session: SessionDep) -> TableCellService:
    client_repo, deal_repo, user_repo = ClientRepository(session), DealRepository(session), UserRepository(session)
    item_repo, field_repo = DealItemRepository(session), CustomFieldRepository(session)
    table_service = UserCustomTableService(UserCustomTableRepository(session), user_repo)
    return TableCellService(
        session,
        TableQueryService(TableRepository(session)),
        ClientService(client_repo, user_repo),
        DealService(deal_repo, client_repo, user_repo),
        DealItemService(item_repo, deal_repo),
        item_repo,
        CustomFieldService(field_repo, client_repo, deal_repo),
        field_repo,
        UserCustomTableRowService(
            UserCustomTableRowRepository(session), table_service, client_repo, deal_repo, user_repo
        ),
    )


def _parse_json_list(raw: str | None, adapter: TypeAdapter, name: str) -> list:
    if not raw:
        return []
    try:
        return adapter.validate_python(json.loads(raw))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(422, f"Параметр «{name}» должен быть корректным JSON-списком") from exc


@router.get(
    "",
    response_model=list[SourceSchema],
    summary="Источники таблиц",
    description="Список источников данных, из которых можно собирать таблицы: клиенты, сделки, оборудование и "
    "самостоятельные таблицы пользователей (`uct_<id>`), которые видит пользователь.",
)
async def list_sources(
    service: TableQueryService = Depends(get_table_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.list_sources(current_user)


@router.get(
    "/{source}/meta",
    response_model=TableMetaSchema,
    summary="Колонки источника",
    description="Колонки источника: тип, допустимые операции фильтра, значения списков, можно ли править ячейку. "
    "Интерфейс строит по этому описанию выбор колонок и фильтров.",
    responses={404: {"description": "Источник не найден"}},
)
async def table_meta(
    source: str,
    service: TableQueryService = Depends(get_table_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.meta(source, current_user)


@router.get(
    "/{source}/rows",
    response_model=TableRowsSchema,
    summary="Строки таблицы",
    description=(
        "Строки источника. `columns` — ключи колонок через запятую (по умолчанию набор источника). "
        '`filters` — JSON: `[{"field":"stage_kind","op":"eq","value":"won"}]`. '
        '`sort` — JSON: `[{"field":"amount","direction":"desc"}]`. '
        "Данные читаются из тех же таблиц, что и обычные списки CRM, и только своей компании. "
        "В каждой строке есть служебные `_id` и `_version` (updated_at)."
    ),
    responses={
        404: {"description": "Источник не найден"},
        422: {"description": "Неверная колонка, операция или значение"},
    },
)
async def table_rows(
    source: str,
    columns: str | None = Query(None, max_length=1000, description="Колонки через запятую"),
    filters: str | None = Query(None, max_length=10000, description="JSON-список условий"),
    sort: str | None = Query(None, max_length=1000, description="JSON-список ключей сортировки"),
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=200),
    service: TableQueryService = Depends(get_table_service),
    current_user: UserModel = Depends(get_current_user),
):
    keys = [c.strip() for c in columns.split(",") if c.strip()] if columns else None
    return await service.query(
        source,
        current_user,
        keys,
        _parse_json_list(filters, _FILTERS, "filters"),
        _parse_json_list(sort, _SORTS, "sort"),
        page,
        size,
    )


@router.patch(
    "/{source}/{row_id}/cells",
    response_model=CellUpdateResult,
    summary="Изменить ячейку",
    description=(
        "Правит одну ячейку строки с id `row_id` (`_id` из ответа таблицы). Тело: `field` — ключ колонки из `/meta`, "
        "`value` — новое значение (`null` очищает необязательное поле), `version` — `_version` строки из последнего "
        "ответа таблицы. Запись идёт через те же сервисы, что и правка в карточке (клиент, сделка, оборудование, "
        "свои поля, строка самостоятельной таблицы), поэтому права, проверки и аудит те же; процессные поля сделки и "
        "ответственный — только admin и manager. Править можно колонки с `editable: true` и `linked: false`; "
        "связанные и расчётные — только чтение (422). **Версия:** если строку с момента загрузки меняли, ответ 409 — "
        "обновите данные и повторите; без `version` правка применяется как есть. Правка, которая ничего не меняет, "
        "версию не меняет. В ответе — новая версия и обновлённая строка (с колонками-подписями, например owner_name)."
    ),
    responses={
        403: {"description": "Нет прав на правку этой записи"},
        404: {"description": "Источник или строка не найдены"},
        409: {"description": "Строку уже изменили"},
        422: {"description": "Колонка только для чтения, неизвестна или значение не подходит"},
    },
)
async def update_cell(
    source: str,
    row_id: int,
    data: CellUpdate,
    service: TableCellService = Depends(get_cell_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.update_cell(source, row_id, data, current_user)
