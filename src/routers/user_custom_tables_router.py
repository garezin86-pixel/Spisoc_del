# src/routers/user_custom_tables_router.py
"""Самостоятельные таблицы пользователей (Smart Tables, этап 4.1): таблицы и колонки."""

import json
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import TypeAdapter, ValidationError

from src.core.dependencies import get_current_user
from src.db import SessionDep
from src.models.user import UserModel
from src.repositories.client_repository import ClientRepository
from src.repositories.deal_repository import DealRepository
from src.repositories.table_repository import TableRepository
from src.repositories.user_custom_table_repository import UserCustomTableRepository
from src.repositories.user_custom_table_row_repository import UserCustomTableRowRepository
from src.repositories.users_repository import UserRepository
from src.schemas.user_custom_table import (
    ColumnConvert,
    ColumnConvertReport,
    DuplicatesReport,
    LinkedRecord,
    RowCommentCreate,
    RowDiscussion,
    RowLinks,
    TableCopy,
    TableEventSchema,
    TableFromSelection,
    TableFromTemplate,
    TableTemplateItem,
    UserTableColumnCreate,
    UserTableColumnSchema,
    UserTableColumnUpdate,
    UserTableCreate,
    UserTableGroupSchema,
    UserTableGroupsUpdate,
    UserTableListItem,
    UserTableMemberSchema,
    UserTableMembersUpdate,
    UserTableRowCreate,
    UserTableRowSchema,
    UserTableRowsPage,
    UserTableRowUpdate,
    UserTableSchema,
    UserTableUpdate,
)
from src.schemas.user_table_import import ImportFileColumns, TableImportColumnSpec, TableImportReport
from src.services.active_storage import storage
from src.services.table_column_convert import TableColumnConverter
from src.services.table_discussion_service import TableDiscussionService
from src.services.table_management_service import TableManagementService
from src.services.table_query_service import TableQueryService
from src.services.table_relation_service import TableRelationService
from src.services.user_custom_table_row_service import UserCustomTableRowService
from src.services.user_custom_table_service import UserCustomTableService
from src.services.user_table_import_service import UserTableImportService, describe_file

router = APIRouter(prefix="/user-custom-tables", tags=["User custom tables"])


def get_user_table_service(session: SessionDep) -> UserCustomTableService:
    return UserCustomTableService(UserCustomTableRepository(session), UserRepository(session))


def get_user_table_row_service(session: SessionDep) -> UserCustomTableRowService:
    return UserCustomTableRowService(
        UserCustomTableRowRepository(session),
        get_user_table_service(session),
        ClientRepository(session),
        DealRepository(session),
        UserRepository(session),
    )


def get_user_table_import_service(session: SessionDep) -> UserTableImportService:
    return UserTableImportService(get_user_table_service(session), UserCustomTableRowRepository(session))


_SPECS = TypeAdapter(list[TableImportColumnSpec])


def _parse_mapping(raw: str) -> dict[str, int]:
    """`{"c12": 0, "c13": 2}` — колонка таблицы → номер колонки файла (с 0)."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict) or any(not isinstance(v, int) or isinstance(v, bool) for v in data.values()):
        raise HTTPException(422, "Сопоставление должно быть JSON-объектом {ключ колонки таблицы: номер колонки файла}")
    return data


def _parse_specs(raw: str | None) -> list[TableImportColumnSpec] | None:
    if raw is None or not raw.strip():
        return None
    try:
        return _SPECS.validate_python(json.loads(raw))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(
            422, 'Колонки должны быть JSON-списком [{"index": 0, "name": "...", "data_type": "text"}]'
        ) from exc


@router.get(
    "",
    response_model=list[UserTableListItem],
    summary="Самостоятельные таблицы",
    description="Таблицы, которые видит пользователь: общие и свои личные (admin и manager видят все).",
)
async def list_tables(
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_service(session).list_tables(current_user)


@router.post(
    "",
    response_model=UserTableSchema,
    status_code=201,
    summary="Создать таблицу",
    description="Таблица со своими колонками (можно сразу передать `columns`, до 50). Типы колонок: text, number, "
    "date, boolean, select. `visibility`: private — владелец, admin и manager; shared — вся компания. "
    "Создать может любой пользователь, владелец — создатель. До 100 таблиц на компанию.",
    responses={409: {"description": "Достигнут лимит таблиц"}},
)
async def create_table(
    data: UserTableCreate,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_service(session).create_table(data, current_user)


# Маршруты импорта стоят до `/{table_id}`: иначе «from-file» принимался бы за номер таблицы.
@router.post(
    "/from-file/columns",
    response_model=ImportFileColumns,
    summary="Создание таблицы из файла: колонки файла",
    description="Читает .csv/.xlsx и возвращает колонки с примерами значений и подсказанным типом (text, number, "
    "date, boolean). Числа с ведущим нулём и длинные цифровые значения (телефон, ЛС) остаются текстом. "
    "Ничего не создаёт. Доступно любому пользователю.",
    responses={422: {"description": "Файл не удалось прочитать"}},
)
async def from_file_columns(
    file: UploadFile = File(...),
    current_user: UserModel = Depends(get_current_user),
):
    return describe_file(file.filename or "", await file.read())


@router.post(
    "/from-file",
    response_model=TableImportReport,
    summary="Создать таблицу из CSV/Excel",
    description="Создаёт таблицу `name` из файла: колонки и их типы берутся из заголовков и значений. "
    '`columns` (необязательно) — JSON `[{"index": 0, "name": "Название", "data_type": "text"}]`: какие колонки '
    "файла брать и каким типом (text, number, date, boolean, select с `options`); без него берутся все колонки "
    "(до 50) с подсказанными типами. Неверное значение ячейки остаётся пустым, в отчёте есть предупреждение с номером "
    "строки. `dry_run=true` ничего не создаёт и возвращает тот же отчёт — предпросмотр. Таблица и строки создаются "
    "одной транзакцией; владелец — тот, кто импортирует. До 5000 строк и 5 МБ за раз. Доступно любому пользователю.",
    responses={
        409: {"description": "Достигнут лимит таблиц или строк"},
        422: {"description": "Файл, название или колонки не подходят"},
    },
)
async def create_table_from_file(
    session: SessionDep,
    file: UploadFile = File(...),
    name: str = Form(..., max_length=200),
    visibility: str = Form("shared"),
    columns: str | None = Form(None),
    dry_run: bool = Form(False),
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_import_service(session).create_from_file(
        filename=file.filename or "",
        content=await file.read(),
        name=name,
        visibility=visibility,
        specs=_parse_specs(columns),
        user=current_user,
        dry_run=dry_run,
    )


@router.post(
    "/{table_id}/import/columns",
    response_model=ImportFileColumns,
    summary="Импорт в таблицу: колонки файла",
    description="Колонки файла с примерами значений и подсказкой, какая колонка таблицы к какой колонке файла "
    "подходит (по совпадению названий без учёта регистра). Колонки-связи (client, deal, user) помечены "
    "`importable: false`. Ничего не создаёт. Доступно тем, кто может менять строки таблицы.",
    responses={
        403: {"description": "В этой таблице только чтение"},
        404: {"description": "Таблица не найдена"},
        422: {"description": "Файл не удалось прочитать"},
    },
)
async def import_columns(
    table_id: int,
    session: SessionDep,
    file: UploadFile = File(...),
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_import_service(session).describe_for_table(
        table_id, file.filename or "", await file.read(), current_user
    )


@router.post(
    "/{table_id}/import",
    response_model=TableImportReport,
    summary="Импорт строк из CSV/Excel в таблицу",
    description="Добавляет строки из файла по сопоставлению `mapping` (JSON `{ключ колонки таблицы: номер колонки "
    "файла}`, номера с 0). Значения приводятся к типам колонок: числа с запятой и пробелами («1 234,50»), даты "
    "«ДД.ММ.ГГГГ», да/нет, значения списка без учёта регистра. Неверное значение остаётся пустым, в отчёте есть "
    "предупреждение с номером строки; строка без единого значения пропускается. `dry_run=true` ничего не пишет и "
    "возвращает тот же отчёт — предпросмотр. Все строки добавляются одной транзакцией. Колонки-связи из файла не "
    "заполняются. До 5000 строк и 5 МБ за раз, в таблице не больше 50 000 строк. Доступно тем, кто может менять "
    "строки таблицы (участник только для чтения — 403).",
    responses={
        403: {"description": "В этой таблице только чтение"},
        404: {"description": "Таблица не найдена"},
        409: {"description": "Достигнут лимит строк"},
        422: {"description": "Файл или сопоставление не подходят"},
    },
)
async def import_rows(
    table_id: int,
    session: SessionDep,
    file: UploadFile = File(...),
    mapping: str = Form(...),
    dry_run: bool = Form(False),
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_import_service(session).import_rows(
        table_id,
        filename=file.filename or "",
        content=await file.read(),
        mapping=_parse_mapping(mapping),
        user=current_user,
        dry_run=dry_run,
    )


def get_management_service(session: SessionDep) -> TableManagementService:
    return TableManagementService(get_user_table_service(session))


@router.get("/templates", response_model=list[TableTemplateItem], summary="Шаблоны таблиц")
async def list_templates(session: SessionDep, current_user: UserModel = Depends(get_current_user)):
    return await get_management_service(session).templates(current_user)


@router.post("/from-template", response_model=UserTableSchema, status_code=201, summary="Таблица из шаблона")
async def create_from_template(
    data: TableFromTemplate, session: SessionDep, current_user: UserModel = Depends(get_current_user)
):
    return await get_management_service(session).from_template(data, current_user)


@router.post(
    "/from-selection",
    response_model=UserTableSchema,
    status_code=201,
    summary="Таблица из выборки CRM",
    description="Строки — ссылки на клиентов или сделки по тем же фильтрам и поиску, что в таблице CRM.",
)
async def create_from_selection(
    data: TableFromSelection, session: SessionDep, current_user: UserModel = Depends(get_current_user)
):
    query_service = TableQueryService(TableRepository(session))
    return await get_management_service(session).from_selection(data, query_service, current_user)


@router.get(
    "/{table_id}",
    response_model=UserTableSchema,
    summary="Таблица и её колонки",
    responses={404: {"description": "Таблица не найдена (или чужая личная)"}},
)
async def get_table(
    table_id: int,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_service(session).get_table(table_id, current_user)


@router.patch(
    "/{table_id}",
    response_model=UserTableSchema,
    summary="Изменить настройки таблицы",
    description="Название, описание, иконка, видимость (private, shared, restricted) — владелец, admin, manager. "
    "`owner_id` (передать другого владельца) — только admin и manager.",
    responses={
        403: {"description": "Нет прав на изменение таблицы"},
        404: {"description": "Таблица или пользователь не найдены"},
    },
)
async def update_table(
    table_id: int,
    data: UserTableUpdate,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_service(session).update_table(table_id, data, current_user)


@router.delete(
    "/{table_id}",
    summary="Удалить таблицу",
    description="Мягкое удаление: таблица исчезает, данные остаются в базе. Владелец, admin, manager.",
    responses={403: {"description": "Нет прав на удаление"}, 404: {"description": "Таблица не найдена"}},
)
async def delete_table(
    table_id: int,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_service(session).delete_table(table_id, current_user)


@router.post(
    "/{table_id}/columns",
    response_model=UserTableColumnSchema,
    status_code=201,
    summary="Добавить колонку",
    description="Тип после создания не меняется. Типы: text, number, date, boolean, select и связи client, deal, user "
    "(одна связь на ячейку; значение — id записи, существование проверяется при записи). Название уникально в "
    "таблице (без учёта регистра). До 50 колонок. Ключ колонки `c<id>` не меняется при переименовании. "
    "Владелец, admin, manager.",
    responses={
        403: {"description": "Нет прав на изменение таблицы"},
        404: {"description": "Таблица не найдена"},
        409: {"description": "Колонка с таким названием уже есть или достигнут лимит"},
    },
)
async def add_column(
    table_id: int,
    data: UserTableColumnCreate,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_service(session).add_column(table_id, data, current_user)


@router.patch(
    "/{table_id}/columns/{column_id}",
    response_model=UserTableColumnSchema,
    summary="Изменить колонку",
    description="Название, значения списка (только select), порядок (`position`). Тип и ключ не меняются.",
    responses={
        403: {"description": "Нет прав на изменение таблицы"},
        404: {"description": "Таблица или колонка не найдены"},
        409: {"description": "Колонка с таким названием уже есть"},
    },
)
async def update_column(
    table_id: int,
    column_id: int,
    data: UserTableColumnUpdate,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_service(session).update_column(table_id, column_id, data, current_user)


@router.delete(
    "/{table_id}/columns/{column_id}",
    summary="Удалить колонку",
    description="Мягкое удаление: колонка исчезает, введённые значения остаются в базе.",
    responses={
        403: {"description": "Нет прав на изменение таблицы"},
        404: {"description": "Таблица или колонка не найдены"},
    },
)
async def delete_column(
    table_id: int,
    column_id: int,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_service(session).delete_column(table_id, column_id, current_user)


@router.get(
    "/{table_id}/members",
    response_model=list[UserTableMemberSchema],
    summary="Участники таблицы",
    description="Пользователи, которым дан доступ к таблице с видимостью `restricted`, и право менять строки. "
    "Видят только владелец, admin и manager.",
    responses={403: {"description": "Нет прав на управление таблицей"}, 404: {"description": "Таблица не найдена"}},
)
async def list_members(
    table_id: int,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_service(session).list_members(table_id, current_user)


@router.put(
    "/{table_id}/members",
    response_model=list[UserTableMemberSchema],
    summary="Задать участников таблицы",
    description="Заменяет список целиком: кого нет в списке, теряет доступ. `can_edit: false` — участник только "
    "читает. Доступ участники получают при видимости `restricted` (список можно подготовить заранее). "
    "До 100 участников, каждый — пользователь этой компании. Владелец, admin и manager видят таблицу всегда. "
    "Менять список могут только владелец, admin и manager.",
    responses={
        403: {"description": "Нет прав на управление таблицей"},
        404: {"description": "Таблица не найдена"},
        422: {"description": "Пользователь не найден"},
    },
)
async def set_members(
    table_id: int,
    data: UserTableMembersUpdate,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_service(session).set_members(table_id, data, current_user)


@router.get(
    "/{table_id}/rows",
    response_model=UserTableRowsPage,
    summary="Строки таблицы",
    description="Строки по порядку добавления. В каждой строке `values` содержит все живые колонки (ключ c<id>), "
    "пустое значение — null. Фильтры и сортировка по строкам — через общие таблицы (этап 4.3).",
    responses={404: {"description": "Таблица не найдена (или чужая личная)"}},
)
async def list_rows(
    table_id: int,
    session: SessionDep,
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=200),
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_row_service(session).list_rows(table_id, page, size, current_user)


@router.post(
    "/{table_id}/rows",
    response_model=UserTableRowSchema,
    status_code=201,
    summary="Добавить строку",
    description="`values` — значения по ключам колонок (`c<id>`); тип проверяется по типу колонки: text и select — "
    "строка (select — из списка), number — число (до 4 знаков после запятой), date — «ГГГГ-ММ-ДД», boolean — "
    "true/false; client, deal, user — id существующего клиента, сделки или пользователя (одна связь на ячейку). "
    "Пустая строка допустима. Добавлять может любой, кто видит таблицу (в общей — вся компания). "
    "До 50 000 строк в таблице.",
    responses={
        404: {"description": "Таблица не найдена (или чужая личная)"},
        409: {"description": "Достигнут лимит строк"},
        422: {"description": "Неизвестная колонка или значение не подходит к типу"},
    },
)
async def create_row(
    table_id: int,
    data: UserTableRowCreate,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_row_service(session).create_row(table_id, data, current_user)


@router.patch(
    "/{table_id}/rows/{row_id}",
    response_model=UserTableRowSchema,
    summary="Изменить строку",
    description="Меняются только переданные колонки; `null` или пустая строка очищает значение. `version` — "
    "`updated_at` из последнего ответа: если строку с тех пор меняли, ответ 409 (обновите данные и повторите). "
    "Без `version` правка применяется как есть. Менять может любой, кто видит таблицу.",
    responses={
        404: {"description": "Таблица или строка не найдены"},
        409: {"description": "Строку уже изменили"},
        422: {"description": "Неизвестная колонка, неверная версия или значение не подходит к типу"},
    },
)
async def update_row(
    table_id: int,
    row_id: int,
    data: UserTableRowUpdate,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_row_service(session).update_row(table_id, row_id, data, current_user)


@router.post(
    "/{table_id}/rows/{row_id}/restore",
    response_model=UserTableRowSchema,
    summary="Вернуть удалённую строку",
    description="Отмена удаления (и повтор добавления) в таблице: строка возвращается с теми же значениями и номером. "
    "Строка, которая уже на месте, возвращается без изменений. Права — как у удаления.",
    responses={
        404: {"description": "Таблица или строка не найдены"},
        409: {"description": "В таблице уже максимум строк"},
    },
)
async def restore_row(
    table_id: int,
    row_id: int,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_row_service(session).restore_row(table_id, row_id, current_user)


@router.delete(
    "/{table_id}/rows/{row_id}",
    summary="Удалить строку",
    description="Мягкое удаление (запись остаётся в аудите). Удалять может любой, кто видит таблицу.",
    responses={404: {"description": "Таблица или строка не найдены"}},
)
async def delete_row(
    table_id: int,
    row_id: int,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_row_service(session).delete_row(table_id, row_id, current_user)


@router.get(
    "/{table_id}/duplicates",
    response_model=DuplicatesReport,
    summary="Поиск дубликатов",
    description="Группы строк с одинаковым набором значений в колонках `columns` (ключи `c<id>` через запятую). "
    "Регистр не различается, строки без единого значения не считаются. Показываются до 200 групп.",
    responses={404: {"description": "Таблица не найдена"}, 422: {"description": "Колонка не подходит"}},
)
async def find_duplicates(
    table_id: int,
    session: SessionDep,
    columns: str = Query(..., max_length=1000),
    current_user: UserModel = Depends(get_current_user),
):
    keys = [k.strip() for k in columns.split(",") if k.strip()]
    return await get_user_table_row_service(session).find_duplicates(table_id, keys, current_user)


@router.post(
    "/{table_id}/rows/{row_id}/duplicate",
    response_model=UserTableRowSchema,
    status_code=201,
    summary="Дублировать строку",
    description="Значения колонок с запретом повторов не копируются. `values` заменяют скопированные значения.",
    responses={404: {"description": "Строка не найдена"}, 422: {"description": "Не заполнены обязательные колонки"}},
)
async def duplicate_row(
    table_id: int,
    row_id: int,
    session: SessionDep,
    data: UserTableRowCreate | None = None,
    current_user: UserModel = Depends(get_current_user),
):
    service = get_user_table_row_service(session)
    return await service.duplicate_row(table_id, row_id, data or UserTableRowCreate(), current_user)


@router.post(
    "/{table_id}/columns/{column_id}/convert",
    response_model=ColumnConvertReport,
    summary="Сменить тип колонки",
    description="`dry_run` (по умолчанию) только сообщает, что не преобразуется. Очистка значений — с `confirm_loss`.",
    responses={
        409: {"description": "Нужно подтверждение или смена невозможна"},
        422: {"description": "Тип не меняется"},
    },
)
async def convert_column(
    table_id: int,
    column_id: int,
    data: ColumnConvert,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    converter = TableColumnConverter(get_user_table_service(session))
    return await converter.convert(table_id, column_id, data, current_user)


@router.post("/{table_id}/copy", response_model=UserTableSchema, status_code=201, summary="Копия таблицы")
async def copy_table(
    table_id: int, data: TableCopy, session: SessionDep, current_user: UserModel = Depends(get_current_user)
):
    return await get_management_service(session).copy(table_id, data, current_user)


@router.post("/{table_id}/archive", response_model=UserTableSchema, summary="В архив")
async def archive_table(table_id: int, session: SessionDep, current_user: UserModel = Depends(get_current_user)):
    return await get_management_service(session).set_archived(table_id, True, current_user)


@router.post("/{table_id}/unarchive", response_model=UserTableSchema, summary="Из архива")
async def unarchive_table(table_id: int, session: SessionDep, current_user: UserModel = Depends(get_current_user)):
    return await get_management_service(session).set_archived(table_id, False, current_user)


@router.get("/{table_id}/journal", response_model=list[TableEventSchema], summary="Журнал операций")
async def table_journal(table_id: int, session: SessionDep, current_user: UserModel = Depends(get_current_user)):
    return await get_management_service(session).journal(table_id, current_user)


@router.get(
    "/{table_id}/columns/{column_id}/options",
    response_model=list[LinkedRecord],
    summary="Записи для выбора в связи",
)
async def relation_options(
    table_id: int,
    column_id: int,
    session: SessionDep,
    search: str | None = Query(None, max_length=100),
    current_user: UserModel = Depends(get_current_user),
):
    service = TableRelationService(get_user_table_service(session))
    return await service.options(table_id, column_id, search, current_user)


@router.get("/{table_id}/rows/{row_id}/links", response_model=RowLinks, summary="Связи строки")
async def row_links(
    table_id: int, row_id: int, session: SessionDep, current_user: UserModel = Depends(get_current_user)
):
    return await TableRelationService(get_user_table_service(session)).row_links(table_id, row_id, current_user)


@router.get("/{table_id}/groups", response_model=list[UserTableGroupSchema], summary="Группы с доступом")
async def list_table_groups(table_id: int, session: SessionDep, current_user: UserModel = Depends(get_current_user)):
    return await get_user_table_service(session).list_groups(table_id, current_user)


@router.put("/{table_id}/groups", response_model=list[UserTableGroupSchema], summary="Задать доступ групп")
async def set_table_groups(
    table_id: int,
    data: UserTableGroupsUpdate,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    return await get_user_table_service(session).set_groups(table_id, data, current_user)


def get_discussion_service(session: SessionDep) -> TableDiscussionService:
    return TableDiscussionService(get_user_table_service(session))


@router.get("/{table_id}/rows/{row_id}/discussion", response_model=RowDiscussion, summary="Комментарии и файлы строки")
async def row_discussion(
    table_id: int, row_id: int, session: SessionDep, current_user: UserModel = Depends(get_current_user)
):
    return await get_discussion_service(session).get(table_id, row_id, current_user)


@router.post("/{table_id}/rows/{row_id}/comments", status_code=201, summary="Добавить комментарий")
async def add_comment(
    table_id: int,
    row_id: int,
    data: RowCommentCreate,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    await get_discussion_service(session).add_comment(table_id, row_id, data.text, current_user)
    return {"ok": True}


@router.delete("/{table_id}/rows/{row_id}/comments/{comment_id}", summary="Удалить комментарий")
async def delete_comment(
    table_id: int,
    row_id: int,
    comment_id: int,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    await get_discussion_service(session).delete_comment(table_id, row_id, comment_id, current_user)
    return {"ok": True}


@router.post("/{table_id}/rows/{row_id}/files", status_code=201, summary="Прикрепить файл")
async def upload_file(
    table_id: int,
    row_id: int,
    session: SessionDep,
    file: UploadFile = File(...),
    current_user: UserModel = Depends(get_current_user),
):
    await get_discussion_service(session).upload(table_id, row_id, file, current_user)
    return {"ok": True}


@router.get("/{table_id}/rows/{row_id}/files/{file_id}", summary="Скачать файл")
async def download_file(
    table_id: int,
    row_id: int,
    file_id: int,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    found = await get_discussion_service(session).file(table_id, row_id, file_id, current_user)
    if found.storage_url and found.storage_url.startswith("http"):
        return RedirectResponse(url=await storage.get_presigned_url(found.storage_key, expires_in=60))
    base = Path(storage.base_path).resolve()
    path = (base / found.storage_key).resolve()
    if not path.is_relative_to(base) or not path.exists():
        raise HTTPException(404, "Файл на диске не найден")
    # всегда как вложение и без угадывания типа: чужой HTML не должен открыться в браузере
    return FileResponse(str(path), filename=found.filename, media_type="application/octet-stream")


@router.delete("/{table_id}/rows/{row_id}/files/{file_id}", summary="Удалить файл")
async def delete_file(
    table_id: int,
    row_id: int,
    file_id: int,
    session: SessionDep,
    current_user: UserModel = Depends(get_current_user),
):
    await get_discussion_service(session).delete_file(table_id, row_id, file_id, current_user)
    return {"ok": True}
