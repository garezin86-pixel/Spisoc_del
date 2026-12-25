# src/routers/tables_router.py
"""Smart Tables: таблицы как живые запросы к данным CRM (этап 1) и правка ячеек (этап 5).

Чтение — GET (а не POST), чтобы read-only токены (PAT) тоже могли читать таблицы: мутирующими считаются
только POST/PUT/PATCH/DELETE. Фильтры и сортировка передаются JSON-строкой в query-параметре.
Правка ячейки — PATCH: одна ячейка за запрос, запись идёт через те же сервисы, что и в карточках.
"""

import json
from typing import Any, Literal, Union

import structlog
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
    CellHistory,
    CellUpdate,
    CellUpdateResult,
    FillRequest,
    FillResult,
    FilterSpec,
    PasteRequest,
    PasteResult,
    SourceSchema,
    TableGroupsSchema,
    TableMetaSchema,
    TableReportSchema,
    TableRowsSchema,
    TableRules,
    TableRulesResult,
    TableSort,
    TableTotalsSchema,
)
from src.services.client_service import ClientService
from src.services.crm_export_service import (
    csv_response,
    report_csv,
    report_xlsx,
    require_table_export,
    table_csv,
    table_xlsx,
    xlsx_response,
)
from src.services.custom_field_service import CustomFieldService
from src.services.deal_item_service import DealItemService
from src.services.deal_service import DealService
from src.services.table_cell_service import TableCellService
from src.services.table_fill_service import TableFillService
from src.services.table_group_service import TableGroupService
from src.services.table_history_service import TableHistoryService
from src.services.table_query_service import TableQueryService
from src.services.table_rule_service import TableRuleService
from src.services.user_custom_table_row_service import UserCustomTableRowService
from src.services.user_custom_table_service import UserCustomTableService

router = APIRouter(prefix="/tables", tags=["Tables"])
logger = structlog.get_logger()

_FILTERS: TypeAdapter[FilterSpec] = TypeAdapter(FilterSpec)
_PATH = TypeAdapter(list[Union[None, bool, int, float, str]])
_SORTS = TypeAdapter(list[TableSort])


def get_table_service(session: SessionDep) -> TableQueryService:
    return TableQueryService(TableRepository(session))


def get_history_service(session: SessionDep) -> TableHistoryService:
    user_repo = UserRepository(session)
    table_service = UserCustomTableService(UserCustomTableRepository(session), user_repo)
    row_service = UserCustomTableRowService(
        UserCustomTableRowRepository(session),
        table_service,
        ClientRepository(session),
        DealRepository(session),
        user_repo,
    )
    return TableHistoryService(session, TableQueryService(TableRepository(session)), row_service)


def get_fill_service(session: SessionDep) -> TableFillService:
    repo = TableRepository(session)
    return TableFillService(repo, TableQueryService(repo))


def get_rule_service(session: SessionDep) -> TableRuleService:
    return TableRuleService(get_fill_service(session))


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


def _parse_json_list(raw: str | None, adapter: TypeAdapter, name: str) -> Any:
    if not raw:
        return []
    try:
        return adapter.validate_python(json.loads(raw))
    except (json.JSONDecodeError, ValidationError, RecursionError) as exc:
        raise HTTPException(422, f"Параметр «{name}» должен быть корректным JSON нужной формы") from exc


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
    filters: str | None = Query(None, max_length=10000, description="JSON: список условий или дерево {op, items}"),
    sort: str | None = Query(None, max_length=1000, description="JSON-список ключей сортировки"),
    search: str | None = Query(None, max_length=100, description="Поиск подстроки в текстовых колонках"),
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=200),
    group_by: str | None = Query(None, max_length=200, description="Вместе с group_path: строки одной группы"),
    group_path: str | None = Query(None, max_length=1000, description="JSON-список ключей группы"),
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
        search,
        group_by,
        _parse_json_list(group_path, _PATH, "group_path"),
    )


@router.get(
    "/{source}/totals",
    response_model=TableTotalsSchema,
    summary="Итоги числовых колонок",
    description=(
        "Количество, сумма, среднее, минимум и максимум числовых колонок из `columns` по **всем** строкам, "
        "подходящим под `filters` и `search` (не только по странице). Идентификаторы не считаются. Деньги разных "
        "валют не складываются: колонка суммы источника (`measure` из `/meta`) идёт отдельно по каждой валюте в "
        "`currencies`, остальные числовые колонки — в `columns`."
    ),
    responses={
        404: {"description": "Источник не найден"},
        422: {"description": "Неверная колонка, операция или значение"},
    },
)
async def table_totals(
    source: str,
    columns: str | None = Query(None, max_length=1000, description="Колонки через запятую"),
    filters: str | None = Query(None, max_length=10000, description="JSON: список условий или дерево {op, items}"),
    search: str | None = Query(None, max_length=100, description="Поиск подстроки в текстовых колонках"),
    service: TableQueryService = Depends(get_table_service),
    current_user: UserModel = Depends(get_current_user),
):
    keys = [c.strip() for c in columns.split(",") if c.strip()] if columns else None
    return await service.totals(source, current_user, keys, _parse_json_list(filters, _FILTERS, "filters"), search)


@router.get(
    "/{source}/report",
    response_model=TableReportSchema,
    summary="Сводка по группам",
    description=(
        "Строки источника по условиям `filters`, сгруппированные по колонке `group_by` (в `/meta` у таких колонок "
        "`groupable: true`): количество и суммы **отдельно по каждой валюте** (суммы в разных валютах не складываются) "
        "у каждой группы и в итоге. Группы идут по алфавиту, «не указан» (`label: null`) в конце; в ответе не больше "
        "200 групп (`truncated`), итог считается по всем. Денежную сумму считают сделки (`amount`) и оборудование "
        "(`price`); у остальных источников только количество. Условия `filters` — как у `/rows`."
    ),
    responses={
        404: {"description": "Источник не найден"},
        422: {"description": "Неверная колонка группировки, операция или значение"},
    },
)
async def table_report(
    source: str,
    group_by: str = Query(..., min_length=1, max_length=64, description="Ключ колонки группировки"),
    filters: str | None = Query(None, max_length=10000, description="JSON: список условий или дерево {op, items}"),
    service: TableQueryService = Depends(get_table_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.report(source, current_user, group_by, _parse_json_list(filters, _FILTERS, "filters"))


@router.get(
    "/{source}/export",
    summary="Выгрузка таблицы в CSV или XLSX",
    description=(
        "Все строки по условиям, как на экране: `columns`, `filters`, `sort` и `search` — как у `/rows`. "
        "`format=csv` (по умолчанию): формат Excel с русской локалью (UTF-8 с BOM, разделитель «;»), ячейки "
        "защищены от формул. `format=xlsx`: книга Excel, числа и даты — настоящие числа и даты, текст всегда "
        "строкой (формулой не станет), шапка закреплена, включён автофильтр. Таблицы CRM выгружают admin и "
        "manager, самостоятельные таблицы — те, кто их видит. Больше 50000 строк — 409: сузьте условия."
    ),
    responses={
        403: {"description": "Таблицы CRM выгружают только admin и manager"},
        404: {"description": "Источник не найден"},
        409: {"description": "Слишком много строк"},
        422: {"description": "Неверная колонка, операция или значение"},
    },
)
async def table_export(
    source: str,
    columns: str | None = Query(None, max_length=1000, description="Колонки через запятую"),
    filters: str | None = Query(None, max_length=10000, description="JSON: список условий или дерево {op, items}"),
    sort: str | None = Query(None, max_length=1000, description="JSON-список ключей сортировки"),
    search: str | None = Query(None, max_length=100, description="Поиск подстроки в текстовых колонках"),
    format: Literal["csv", "xlsx"] = Query("csv", description="Формат файла"),
    service: TableQueryService = Depends(get_table_service),
    current_user: UserModel = Depends(get_current_user),
):
    require_table_export(current_user, source)
    keys = [c.strip() for c in columns.split(",") if c.strip()] if columns else None
    definition, selected, items = await service.export_rows(
        source,
        current_user,
        keys,
        _parse_json_list(filters, _FILTERS, "filters"),
        _parse_json_list(sort, _SORTS, "sort"),
        search,
    )
    await logger.ainfo("table_exported", source=source, rows=len(items), format=format, user_id=current_user.id)
    if format == "xlsx":
        return xlsx_response(table_xlsx(definition, selected, items), f"table_{source}")
    return csv_response(table_csv(definition, selected, items), f"table_{source}")


@router.get(
    "/{source}/report/export",
    summary="Выгрузка сводки в CSV или XLSX",
    description=(
        "Сводка `/report` в CSV или XLSX (`format`): группа, количество и отдельная колонка суммы на каждую валюту, "
        "последняя строка — итог. В XLSX суммы — числа. Права — как у выгрузки таблицы."
    ),
    responses={
        403: {"description": "Таблицы CRM выгружают только admin и manager"},
        404: {"description": "Источник не найден"},
        422: {"description": "Неверная колонка группировки, операция или значение"},
    },
)
async def table_report_export(
    source: str,
    group_by: str = Query(..., min_length=1, max_length=64, description="Ключ колонки группировки"),
    filters: str | None = Query(None, max_length=10000, description="JSON: список условий или дерево {op, items}"),
    format: Literal["csv", "xlsx"] = Query("csv", description="Формат файла"),
    service: TableQueryService = Depends(get_table_service),
    current_user: UserModel = Depends(get_current_user),
):
    require_table_export(current_user, source)
    report = await service.report(source, current_user, group_by, _parse_json_list(filters, _FILTERS, "filters"))
    await logger.ainfo("table_report_exported", source=source, groups=report.total_groups, user_id=current_user.id)
    if format == "xlsx":
        return xlsx_response(report_xlsx(report), f"report_{source}")
    return csv_response(report_csv(report), f"report_{source}")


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


@router.post(
    "/{source}/paste",
    response_model=PasteResult,
    summary="Вставить диапазон ячеек",
    description=(
        "Применяет значения ячеек многих строк **одной транзакцией**: все или ни одной. Тело: `rows` — до 500 строк "
        "(`row_id`, `version` — `_version` строки из последнего ответа таблицы, `values` — ключ колонки → значение), "
        "всего не больше 5000 ячеек; `dry_run: true` — только проверить (запись откатывается, аудит и события не "
        "остаются). Каждая ячейка проходит через те же сервисы, что и правка одной ячейки, поэтому права по ролям, "
        "проверки, аудит и версии строк те же; колонки только для чтения отклоняются. Ошибки возвращаются **по "
        "ячейкам** (`errors`: строка, колонка, код `invalid` / `forbidden` / `not_found` / `conflict`, сообщение) "
        "вместе с ответом 200: есть хоть одна, и не записано ничего (`applied: false`). Версию строки проверяет первая "
        "её ячейка; строка, которой нет или которую уже изменили, помечается целиком. Подписчики получают одно событие "
        "`rows_changed` на всю вставку."
    ),
    responses={
        404: {"description": "Источник не найден"},
        422: {"description": "Слишком много строк или ячеек, повтор строки, неверный формат"},
    },
)
async def paste_cells(
    source: str,
    data: PasteRequest,
    service: TableCellService = Depends(get_cell_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.paste(source, data, current_user)


@router.get(
    "/{source}/{row_id}/history",
    response_model=CellHistory,
    summary="История изменений ячейки",
    description=(
        "Кто, когда и как менял ячейку: `field` — ключ колонки, записи от новых к старым (до `limit`, не больше 200). "
        "Есть у ячеек самостоятельных таблиц, своих полей клиентов и сделок и простых полей клиентов, сделок и "
        "позиций; у вычисляемых колонок (формула, имя ответственного, стадия по названию) `supported=false` "
        "с причиной. "
        "Историю своей таблицы видят те, кто видит таблицу; историю таблиц CRM — admin и manager."
    ),
    responses={
        403: {"description": "История таблиц CRM доступна только admin и manager"},
        404: {"description": "Источник, таблица или строка не найдены"},
        422: {"description": "Неизвестная колонка"},
    },
)
async def cell_history(
    source: str,
    row_id: int,
    field: str = Query(..., min_length=1, max_length=64, description="Ключ колонки"),
    limit: int = Query(50, ge=1, le=200, description="Сколько последних изменений вернуть"),
    service: TableHistoryService = Depends(get_history_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.cell_history(source, row_id, field, current_user, limit)


@router.put(
    "/{source}/fills",
    response_model=FillResult,
    summary="Залить ячейки цветом",
    description=(
        "Ставит или снимает заливку у ячеек (`cells`: `row_id`, `field` — ключ колонки, `color` — yellow, green, "
        "blue, red, orange, purple, gray; `null` снимает заливку), до 5000 ячеек за запрос, одной транзакцией. "
        "Заливка видна всем, кто видит таблицу, и приходит в ответе `/rows` полем `fills`. Ставят её те, кто вправе "
        "править строки: в таблицах CRM — admin и manager, в самостоятельных — владелец, admin, manager и участники "
        "с правом правки."
    ),
    responses={
        403: {"description": "Нет права менять заливку этой таблицы"},
        404: {"description": "Источник или строка не найдены"},
        422: {"description": "Неизвестная колонка, цвет вне списка или ячейка указана дважды"},
    },
)
async def set_fills(
    source: str,
    data: FillRequest,
    service: TableFillService = Depends(get_fill_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.set_fills(source, data, current_user)


@router.get("/{source}/rules", response_model=TableRulesResult, summary="Общие правила форматирования")
async def get_rules(
    source: str,
    service: TableRuleService = Depends(get_rule_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.get_rules(source, current_user)


@router.put(
    "/{source}/rules",
    response_model=TableRulesResult,
    summary="Сохранить общие правила форматирования",
    description="Заменяет список целиком (до 20 правил). Права как у заливки ячеек.",
    responses={403: {"description": "Нет права"}, 404: {"description": "Источник не найден"}},
)
async def set_rules(
    source: str,
    data: TableRules,
    service: TableRuleService = Depends(get_rule_service),
    current_user: UserModel = Depends(get_current_user),
):
    return await service.set_rules(source, data, current_user)


@router.get(
    "/{source}/groups",
    response_model=TableGroupsSchema,
    summary="Группы строк с агрегатами",
    description=(
        "`group_by` — 1–3 колонки через запятую, для дат `колонка:day|month|year`. `path` — ключи родительских "
        "групп (JSON). `columns`, `filters`, `search` — как у `/rows`. Страница — до 100 групп."
    ),
    responses={404: {"description": "Источник не найден"}, 422: {"description": "Неверная группировка"}},
)
async def table_groups(
    source: str,
    group_by: str = Query(..., max_length=200),
    path: str | None = Query(None, max_length=1000),
    columns: str | None = Query(None, max_length=1000),
    filters: str | None = Query(None, max_length=10000),
    search: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    service: TableQueryService = Depends(get_table_service),
    current_user: UserModel = Depends(get_current_user),
):
    keys = [c.strip() for c in columns.split(",") if c.strip()] if columns else None
    return await TableGroupService(service).groups(
        source,
        current_user,
        group_by,
        _parse_json_list(path, _PATH, "path"),
        keys,
        _parse_json_list(filters, _FILTERS, "filters"),
        search,
        page,
    )
