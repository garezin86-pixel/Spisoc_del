# src/services/user_custom_table_row_service.py
"""Строки самостоятельных таблиц (Smart Tables, этап 4.2).

Права: читать строки может каждый, кто видит таблицу; добавлять, править и удалять — владелец таблицы, admin и
manager, а в таблице с ограниченным доступом ещё участники с правом правки (остальные получают 403). В общей таблице
остальная компания только читает; в личной таблице чужой ничего не видит вовсе (404).
Структуру таблицы и участников меняют только владелец, admin и manager (UserCustomTableService).

Значения проверяются по типам колонок (value_coercion — те же правила, что у своих полей). Строка хранит версию
(`updated_at`), которая меняется при записи любой её ячейки; правка с устаревшей версией — 409.
"""

import math
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

import structlog
from fastapi import HTTPException

from src.models.user import UserModel
from src.models.user_custom_table import (
    CELL_VALUE_COLUMN_BY_TYPE,
    LINK_COLUMN_TYPES,
    UserCustomTableCellModel,
    UserCustomTableColumnModel,
    UserCustomTableRowModel,
)
from src.repositories.client_repository import ClientRepository
from src.repositories.deal_repository import DealRepository
from src.repositories.user_custom_table_row_repository import UserCustomTableRowRepository
from src.repositories.users_repository import UserRepository
from src.schemas.user_custom_table import (
    DuplicateGroup,
    DuplicatesReport,
    UserTableRowCreate,
    UserTableRowSchema,
    UserTableRowsPage,
    UserTableRowUpdate,
)
from src.services.column_rules import default_of, normalize, value_error
from src.services.column_types import unpack_multi
from src.services.row_version import require_current_version
from src.services.table_relation_service import TableRelationService
from src.services.user_custom_table_service import UserCustomTableService
from src.services.value_coercion import coerce_value

logger = structlog.get_logger()

MAX_ROWS_PER_TABLE = 50_000
MAX_DUPLICATE_GROUPS = 200


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UserCustomTableRowService:
    def __init__(
        self,
        row_repo: UserCustomTableRowRepository,
        table_service: UserCustomTableService,
        client_repo: ClientRepository,
        deal_repo: DealRepository,
        user_repo: UserRepository,
    ):
        self.warnings: list[str] = []  # нарушения в режиме «предупреждение» за этот запрос
        self._locked: set[str] = set()  # защищённые колонки, которые этот пользователь менять не вправе
        self.row_repo = row_repo
        self.table_service = table_service
        self.client_repo = client_repo
        self.deal_repo = deal_repo
        self.user_repo = user_repo

    async def _verify_link(self, column: UserCustomTableColumnModel, ref_id: int) -> None:
        """Связь должна вести на существующую запись своей компании (клиент и сделка — не удалённую).
        Читать клиентов и сделки могут все пользователи компании, поэтому отдельной проверки доступа не требуется."""
        if column.data_type == "client":
            found, what = await self.client_repo.get_by_id(ref_id), "Клиент"
        elif column.data_type == "deal":
            found, what = await self.deal_repo.get_deal(ref_id), "Сделка"
        else:
            found, what = await self.user_repo.get_by_id(ref_id), "Пользователь"
        if found is None:
            raise HTTPException(422, f"Колонка «{column.name}»: {what} с id {ref_id} не найден")

    def _require_unlocked(self, column: UserCustomTableColumnModel) -> None:
        if column.key in self._locked:
            raise HTTPException(403, f"Колонка «{column.name}» защищена: менять её могут управляющие таблицей")

    async def _verify_relation(
        self, column: UserCustomTableColumnModel, value: str, current: str | None, user: UserModel
    ) -> None:
        await TableRelationService(self.table_service).verify_targets(column, value, current, user)

    async def _require_valid(
        self, table_id: int, column: UserCustomTableColumnModel, value: Any, exclude_row_id: int | None = None
    ) -> None:
        """Диапазон (422) и запрет повторов (409) для нового значения ячейки."""
        if value is None:
            return
        problem = value_error(column, value)
        if problem:
            self._violation(column, 422, problem)
        if not column.is_unique:
            return
        attr = CELL_VALUE_COLUMN_BY_TYPE[column.data_type]
        is_text = isinstance(value, str)
        found = await self.row_repo.column_values(
            table_id, column.id, attr, equals=None if is_text else value, exclude_row_id=exclude_row_id
        )
        wanted = normalize(value)
        for row_id, other in found:
            if not is_text or normalize(other) == wanted:
                self._violation(column, 409, f"такое значение уже есть (строка № {row_id})")
                return

    def _violation(self, column: UserCustomTableColumnModel, status: int, problem: str) -> None:
        message = f"Колонка «{column.name}»: {problem}"
        if column.check_mode != "warn":
            raise HTTPException(status, message)
        self.warnings.append(message)

    async def _lock_unique(self, columns: dict[str, UserCustomTableColumnModel], keys: Any) -> None:
        await self.row_repo.lock_columns([columns[k].id for k in keys if k in columns and columns[k].is_unique])

    async def find_duplicates(self, table_id: int, keys: list[str], user: UserModel) -> DuplicatesReport:
        """Строки с одинаковым набором значений в колонках `keys`. Полностью пустые наборы не считаются."""
        columns = await self._columns_by_key(table_id, user)
        keys = list(dict.fromkeys(keys))
        if not keys:
            raise HTTPException(422, "Выберите хотя бы одну колонку")
        for key in keys:
            if key not in columns or columns[key].data_type in ("formula", "lookup", "relation"):
                raise HTTPException(422, f"По колонке «{key}» искать дубликаты нельзя")
        by_row: dict[int, dict[str, Any]] = {}
        for key in keys:
            column = columns[key]
            attr = CELL_VALUE_COLUMN_BY_TYPE[column.data_type]
            for row_id, value in await self.row_repo.column_values(table_id, column.id, attr):
                by_row.setdefault(row_id, {})[key] = value
        groups: dict[tuple, list[int]] = {}
        for row_id in sorted(by_row):
            signature = tuple(normalize(by_row[row_id].get(k)) for k in keys)
            groups.setdefault(signature, []).append(row_id)
        repeated = sorted((ids for ids in groups.values() if len(ids) > 1), key=lambda ids: (-len(ids), ids[0]))

        def shown(value: Any) -> Any:
            if isinstance(value, str) and value.startswith("\n"):
                return ", ".join(unpack_multi(value))
            if isinstance(value, Decimal):
                return float(value)
            return value.isoformat() if isinstance(value, date) else value

        shown_ids = repeated[:MAX_DUPLICATE_GROUPS]
        names: dict[str, dict[int, str]] = {}
        for key in keys:
            data_type = columns[key].data_type
            if data_type in LINK_COLUMN_TYPES:
                wanted = {by_row[ids[0]][key] for ids in shown_ids if by_row[ids[0]].get(key) is not None}
                names[key] = await self.row_repo.link_names(data_type, wanted)
        return DuplicatesReport(
            columns=keys,
            groups=[
                DuplicateGroup(
                    values={k: shown(by_row[ids[0]].get(k)) for k in keys},
                    labels={
                        k: found[by_row[ids[0]][k]] for k, found in names.items() if by_row[ids[0]].get(k) in found
                    },
                    row_ids=ids,
                )
                for ids in shown_ids
            ],
            total_groups=len(repeated),
            total_rows=sum(len(ids) for ids in repeated),
            truncated=len(repeated) > MAX_DUPLICATE_GROUPS,
        )

    async def _columns_by_key(
        self, table_id: int, user: UserModel, edit: bool = False
    ) -> dict[str, UserCustomTableColumnModel]:
        """Таблица должна быть видна пользователю (иначе 404), а для записи ещё и доступна на правку строк
        (участник только для чтения — 403). Возвращает живые колонки таблицы по ключам c<id>."""
        if edit:
            table = await self.table_service.get_table_for_row_edit(table_id, user)
        else:
            table = await self.table_service.get_visible_table(table_id, user)
        columns = {c.key: c for c in await self.table_service.list_columns(table.id)}
        if edit:
            manage = await self.table_service.can_manage(table, user)
            self._locked = set() if manage else {key for key, c in columns.items() if c.is_locked}
        return columns

    @staticmethod
    def _coerce_values(columns: dict[str, UserCustomTableColumnModel], values: dict[str, Any]) -> dict[str, Any]:
        coerced: dict[str, Any] = {}
        for key, raw in values.items():
            column = columns.get(key)
            if column is None:
                raise HTTPException(422, f"Неизвестная колонка «{key}»")
            if column.data_type == "formula":
                raise HTTPException(422, f"Колонка «{column.name}» вычисляется по формуле и не редактируется")
            if column.data_type == "lookup":
                raise HTTPException(422, f"Колонка «{column.name}» берётся из связанной записи и не редактируется")
            coerced[key] = coerce_value(column.name, column.data_type, column.options, raw, noun="Колонка")
        return coerced

    @staticmethod
    def _schema(
        row: UserCustomTableRowModel,
        columns: dict[str, UserCustomTableColumnModel],
        cells_by_column: dict[int, UserCustomTableCellModel],
    ) -> UserTableRowSchema:
        values: dict[str, Any] = {}
        for key, column in columns.items():
            cell = cells_by_column.get(column.id)
            # У формулы нет сохранённых значений: её считает запрос таблицы (/tables/uct_N/rows)
            values[key] = (
                cell.value_for(column.data_type)
                if cell is not None and column.data_type not in ("formula", "lookup")
                else None
            )
        return UserTableRowSchema(
            id=row.id,
            values=values,
            created_by_id=row.created_by_id,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def _row_or_404(self, table_id: int, row_id: int, for_update: bool = False) -> UserCustomTableRowModel:
        row = await self.row_repo.get_row(table_id, row_id, for_update=for_update)
        if row is None:
            raise HTTPException(404, "Строка не найдена")
        return row

    async def list_rows(self, table_id: int, page: int, size: int, user: UserModel) -> UserTableRowsPage:
        columns = await self._columns_by_key(table_id, user)
        total = await self.row_repo.count_rows(table_id)
        rows = await self.row_repo.list_rows(table_id, (page - 1) * size, size)
        cells: dict[int, dict[int, UserCustomTableCellModel]] = {}
        for cell in await self.row_repo.list_cells([r.id for r in rows]):
            cells.setdefault(cell.row_id, {})[cell.column_id] = cell
        return UserTableRowsPage(
            items=[self._schema(r, columns, cells.get(r.id, {})) for r in rows],
            total=total,
            page=page,
            size=size,
            pages=math.ceil(total / size) if size else 0,
        )

    async def create_row(self, table_id: int, data: UserTableRowCreate, user: UserModel) -> UserTableRowSchema:
        columns = await self._columns_by_key(table_id, user, edit=True)
        coerced = self._coerce_values(columns, data.values)
        for key, value in coerced.items():
            if value is not None:
                self._require_unlocked(columns[key])
        for key, column in columns.items():
            if key not in data.values and column.default_value is not None:
                coerced[key] = default_of(column)  # явный null в запросе значением по умолчанию не заменяется
        missing = [c.name for k, c in columns.items() if c.is_required and coerced.get(k) is None]
        if missing:
            raise HTTPException(422, "Заполните обязательные колонки: " + ", ".join(f"«{n}»" for n in missing))
        for key, value in coerced.items():
            if value is not None and columns[key].data_type in LINK_COLUMN_TYPES:
                await self._verify_link(columns[key], value)
        if await self.row_repo.count_rows(table_id) >= MAX_ROWS_PER_TABLE:
            raise HTTPException(409, f"В таблице не больше {MAX_ROWS_PER_TABLE} строк")
        for key, value in coerced.items():
            if value is not None and columns[key].data_type == "relation":
                await self._verify_relation(columns[key], value, None, user)
        await self._lock_unique(columns, coerced)
        for key, value in coerced.items():
            await self._require_valid(table_id, columns[key], value)
        self.row_repo.set_audit_user(user.id)
        cells = []
        for key, value in coerced.items():
            if value is None:
                continue  # пустое значение ячейкой не хранится
            column = columns[key]
            cell = UserCustomTableCellModel(column_id=column.id)
            setattr(cell, CELL_VALUE_COLUMN_BY_TYPE[column.data_type], value)
            cells.append(cell)
        row = await self.row_repo.create_row(UserCustomTableRowModel(table_id=table_id, created_by_id=user.id), cells)
        await logger.ainfo("user_table_row_created", table_id=table_id, row_id=row.id)
        by_column = {cell.column_id: cell for cell in cells}
        return self._with_warnings(self._schema(row, columns, by_column))

    def _with_warnings(self, row: UserTableRowSchema) -> UserTableRowSchema:
        return row.model_copy(update={"warnings": list(self.warnings)})

    async def duplicate_row(
        self, table_id: int, row_id: int, data: UserTableRowCreate, user: UserModel
    ) -> UserTableRowSchema:
        """Копия строки. Значения колонок с запретом повторов не копируются; `data.values` заменяют скопированное."""
        columns = await self._columns_by_key(table_id, user, edit=True)
        source = await self._row_or_404(table_id, row_id)
        cells = {c.column_id: c for c in await self.row_repo.list_cells([source.id])}
        values: dict[str, Any] = {}
        skipped: list[str] = []
        for key, column in columns.items():
            if column.data_type in ("formula", "lookup") or column.is_unique or column.key in self._locked:
                continue
            cell = cells.get(column.id)
            value = None if cell is None else getattr(cell, CELL_VALUE_COLUMN_BY_TYPE[column.data_type])
            if value is not None and column.data_type in LINK_COLUMN_TYPES and key not in data.values:
                try:
                    await self._verify_link(column, value)
                except HTTPException:
                    value = None
                    skipped.append(f"Колонка «{column.name}»: связанная запись недоступна и не скопирована")
            if value is not None and column.data_type == "relation" and key not in data.values:
                try:
                    await self._verify_relation(column, str(value), None, user)
                except HTTPException:
                    value = None
                    skipped.append(f"Колонка «{column.name}»: связанные записи недоступны и не скопированы")
            if isinstance(value, Decimal):
                value = format(value, "f")
            elif isinstance(value, date):
                value = value.isoformat()
            if column.data_type == "multiselect" and value is not None:
                value = unpack_multi(str(value))
            elif column.data_type == "relation" and value is not None:
                value = [int(v) for v in str(value).split("\n") if v]
            values[key] = value
        self.warnings.extend(skipped)
        return await self.create_row(table_id, UserTableRowCreate(values={**values, **data.values}), user)

    async def update_row(
        self, table_id: int, row_id: int, data: UserTableRowUpdate, user: UserModel
    ) -> UserTableRowSchema:
        columns = await self._columns_by_key(table_id, user, edit=True)
        await self._lock_unique(columns, data.values)  # до блокировки строки: единый порядок блокировок
        row = await self._row_or_404(table_id, row_id, for_update=True)
        require_current_version(row.updated_at, data.version)
        coerced = self._coerce_values(columns, data.values)

        self.row_repo.set_audit_user(user.id)
        cells = {c.column_id: c for c in await self.row_repo.list_cells([row.id])}
        changed = False
        for key, value in coerced.items():
            column = columns[key]
            attr = CELL_VALUE_COLUMN_BY_TYPE[column.data_type]
            cell = cells.get(column.id)
            current = getattr(cell, attr) if cell is not None else None
            if isinstance(current, datetime) and current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)  # SQLite отдаёт время без пояса
            if current == value:
                continue  # значение не изменилось — ничего не пишем (и связь не перепроверяем)
            self._require_unlocked(column)
            if value is None and column.is_required:
                raise HTTPException(422, f"Колонка «{column.name}» обязательна: очистить нельзя")
            await self._require_valid(table_id, column, value, exclude_row_id=row.id)
            if value is not None and column.data_type == "relation":
                await self._verify_relation(column, value, None if current is None else str(current), user)
            if value is not None and column.data_type in LINK_COLUMN_TYPES:
                await self._verify_link(column, value)
            if cell is None:
                cell = UserCustomTableCellModel(row_id=row.id, column_id=column.id)
                cells[column.id] = cell
                self.row_repo.add_cell(cell)
            setattr(cell, attr, value)
            changed = True
        if changed:
            row.updated_at = _utcnow()  # новая версия строки
        saved = await self.row_repo.save_row(row)
        if changed:
            await logger.ainfo("user_table_row_updated", table_id=table_id, row_id=row_id)
        return self._with_warnings(self._schema(saved, columns, cells))

    async def restore_row(self, table_id: int, row_id: int, user: UserModel) -> UserTableRowSchema:
        """Вернуть удалённую строку (отмена удаления, повтор добавления). Строка, которая уже на месте,
        возвращается как есть: повторный запрос ничего не ломает."""
        columns = await self._columns_by_key(table_id, user, edit=True)
        row = await self.row_repo.get_row(table_id, row_id)
        if row is None:
            row = await self.row_repo.get_deleted_row(table_id, row_id)
            if row is None:
                raise HTTPException(404, "Строка не найдена")
            if await self.row_repo.count_rows(table_id) >= MAX_ROWS_PER_TABLE:
                raise HTTPException(409, f"В таблице не больше {MAX_ROWS_PER_TABLE} строк")
            # пока строка была удалена, её значение могли занять
            await self._lock_unique(columns, columns)
            old = {c.column_id: c for c in await self.row_repo.list_cells([row.id])}
            fill = []  # (колонка, значение по умолчанию) для пустых обязательных
            for column in columns.values():
                if column.data_type in ("formula", "lookup"):
                    continue
                cell = old.get(column.id)
                value = None if cell is None else getattr(cell, CELL_VALUE_COLUMN_BY_TYPE[column.data_type])
                if value is None and column.is_required:
                    # колонку сделали обязательной, пока строка была удалена
                    value = default_of(column)
                    if value is None:
                        raise HTTPException(409, f"Строку не восстановить: не заполнена колонка «{column.name}»")
                    fill.append((column, value))
                if column.is_unique:
                    await self._require_valid(table_id, column, value, exclude_row_id=row.id)
            self.row_repo.set_audit_user(user.id)
            for column, value in fill:
                cell = old.get(column.id)
                if cell is None:
                    cell = UserCustomTableCellModel(row_id=row.id, column_id=column.id)
                    self.row_repo.add_cell(cell)
                setattr(cell, CELL_VALUE_COLUMN_BY_TYPE[column.data_type], value)
            await self.row_repo.restore_row(row)
            await logger.ainfo("user_table_row_restored", table_id=table_id, row_id=row_id)
        cells = {c.column_id: c for c in await self.row_repo.list_cells([row.id])}
        return self._schema(row, columns, cells)

    async def delete_row(self, table_id: int, row_id: int, user: UserModel) -> dict:
        await self._columns_by_key(table_id, user, edit=True)
        row = await self._row_or_404(table_id, row_id)
        self.row_repo.set_audit_user(user.id)
        await self.row_repo.soft_delete_row(row)
        await logger.ainfo("user_table_row_deleted", table_id=table_id, row_id=row_id)
        return {"message": f"Row {row_id} deleted"}
