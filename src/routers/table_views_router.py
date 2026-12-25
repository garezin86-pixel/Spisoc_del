# src/routers/table_views_router.py
"""Сохранённые виды таблиц (Smart Tables, этап 8): личные и общие наборы колонок, фильтров и сортировки."""

from fastapi import APIRouter, Depends, Query

from src.core.dependencies import get_current_user
from src.db import SessionDep
from src.models.user import UserModel
from src.repositories.table_repository import TableRepository
from src.repositories.table_view_repository import TableViewRepository
from src.schemas.table_view import TableViewCreate, TableViewDefault, TableViewSchema, TableViewUpdate
from src.services.table_query_service import TableQueryService
from src.services.table_view_service import TableViewService

router = APIRouter(prefix="/table-views", tags=["Table views"])


def get_table_view_service(session: SessionDep) -> TableViewService:
    return TableViewService(TableViewRepository(session), TableQueryService(TableRepository(session)))


@router.get(
    "",
    response_model=list[TableViewSchema],
    summary="Виды таблиц",
    description="Готовые виды (`builtin: true`, например «Продажи по менеджерам»), затем общие виды компании и "
    "личные виды пользователя. `source` — виды одного источника. Виды скрытых от пользователя источников не "
    "показываются. Открыть вид — значит запросить строки источника с его `columns`, `filters` и `sort`.",
    responses={404: {"description": "Источник не найден"}},
)
async def list_views(
    source: str | None = Query(None, max_length=64),
    service: TableViewService = Depends(get_table_view_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.list_views(current_user, source)


@router.post(
    "",
    response_model=TableViewSchema,
    status_code=201,
    summary="Сохранить вид",
    description="Новый вид источника: колонки, фильтры и сортировка проверяются по реестру таблиц так же, как в "
    "запросе строк. `visibility`: `private` (по умолчанию) — только автор; `shared` — вся компания, **только admin и "
    "manager**. Название уникально среди личных видов автора и среди общих видов источника (без учёта регистра).",
    responses={
        403: {"description": "Общие виды создают только admin и manager"},
        404: {"description": "Источник не найден"},
        409: {"description": "Вид с таким названием уже есть или достигнут лимит"},
        422: {"description": "Неверная колонка, операция или значение"},
    },
)
async def create_view(
    data: TableViewCreate,
    service: TableViewService = Depends(get_table_view_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.create_view(data, current_user)


@router.get(
    "/{view_id}",
    response_model=TableViewSchema,
    summary="Вид таблицы",
    responses={404: {"description": "Вид не найден или недоступен"}},
)
async def get_view(
    view_id: int,
    service: TableViewService = Depends(get_table_view_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.get_view(view_id, current_user)


@router.patch(
    "/{view_id}",
    response_model=TableViewSchema,
    summary="Изменить вид",
    description="Название, колонки, фильтры, сортировка, видимость. Источник не меняется. Менять вид может автор; "
    "общий — ещё admin и manager. Сделать вид общим могут только admin и manager; сделать общий вид личным — "
    "только его автор.",
    responses={
        403: {"description": "Нет прав"},
        404: {"description": "Вид не найден"},
        409: {"description": "Вид с таким названием уже есть или достигнут лимит"},
        422: {"description": "Неверная колонка, операция или значение"},
    },
)
async def update_view(
    view_id: int,
    data: TableViewUpdate,
    service: TableViewService = Depends(get_table_view_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.update_view(view_id, data, current_user)


@router.delete(
    "/{view_id}",
    summary="Удалить вид",
    description="Мягкое удаление. Удалить может автор; общий вид — ещё admin и manager.",
    responses={403: {"description": "Нет прав"}, 404: {"description": "Вид не найден"}},
)
async def delete_view(
    view_id: int,
    service: TableViewService = Depends(get_table_view_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.delete_view(view_id, current_user)


@router.put(
    "/default",
    summary="Стартовый вид",
    description="Личная настройка: какой вид источника открывать при входе. `key: null` — никакой.",
    responses={404: {"description": "Источник или вид не найден"}},
)
async def set_default_view(
    data: TableViewDefault,
    service: TableViewService = Depends(get_table_view_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.set_default(data, current_user)
