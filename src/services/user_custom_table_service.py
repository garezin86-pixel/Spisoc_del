# src/services/user_custom_table_service.py
"""Самостоятельные таблицы пользователей (Smart Tables, этапы 4.1 и 4.5): таблицы, колонки, участники.

Права:
  * создать таблицу может любой пользователь компании (владелец — создатель); лимит таблиц на компанию;
  * видимость: private — владелец, admin, manager; shared — вся компания; restricted — они же плюс участники
    (выбранные пользователи). Недоступную таблицу не видно совсем (404);
  * строки: в shared читает вся компания, а правят владелец, admin и manager (остальным 403); в restricted — они же
    и участник с can_edit (остальные участники только читают, без права на правку — 403); в private — владелец,
    admin, manager. Чтобы дать правку конкретным людям, таблицу делают restricted и добавляют их участниками;
  * менять настройки, структуру (колонки), участников и удалять таблицу — владелец, admin, manager (не делегируется);
  * сменить владельца — только admin и manager (новый владелец должен быть пользователем этой компании).
Таблица принадлежит компании, а не человеку: при удалении владельца `owner_id` обнуляется, данные остаются.
Тип колонки после создания не меняется. Удаление таблиц и колонок мягкое.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import structlog
from fastapi import HTTPException
from sqlalchemy import select

from src.models.group import GroupModel
from src.models.user import UserModel, UserRole
from src.models.user_custom_table import (
    CELL_VALUE_COLUMN_BY_TYPE,
    UserCustomTableCellModel,
    UserCustomTableColumnModel,
    UserCustomTableMemberModel,
    UserCustomTableModel,
    UserTableGroupAccessModel,
    UserTableVisibility,
)
from src.repositories.user_custom_table_repository import UserCustomTableRepository
from src.repositories.user_custom_table_row_repository import UserCustomTableRowRepository
from src.repositories.users_repository import UserRepository
from src.schemas.user_custom_table import (
    MAX_COLUMNS_PER_TABLE,
    MAX_TABLE_MEMBERS,
    UserTableColumnCreate,
    UserTableColumnSchema,
    UserTableColumnUpdate,
    UserTableCreate,
    UserTableGroupSchema,
    UserTableGroupsUpdate,
    UserTableListItem,
    UserTableMemberSchema,
    UserTableMembersUpdate,
    UserTableSchema,
    UserTableUpdate,
    check_column_rules,
)
from src.services.column_rules import default_of, normalize, plain_number, value_error
from src.services.column_types import NUMERIC_TYPES, OPTION_TYPES
from src.services.table_access import MemberAccess
from src.services.table_formula import FormulaError, formulas_using
from src.services.table_formula import canonicalize as canonicalize_formula
from src.services.table_formula import display as formula_display

logger = structlog.get_logger()

MAX_TABLES_PER_WORKSPACE = 100


def _is_manager(user: UserModel) -> bool:
    return user.role in (UserRole.admin, UserRole.manager)


def can_delete_table(table: UserCustomTableModel, user: UserModel) -> bool:
    """Удаление: владелец, admin, manager (администратору таблицы не делегируется)."""
    return _is_manager(user) or table.owner_id == user.id


def can_manage_table(table: UserCustomTableModel, user: UserModel, member: MemberAccess | None = None) -> bool:
    """Настройки, колонки, участники: владелец, admin, manager и администратор таблицы (только restricted)."""
    if can_delete_table(table, user):
        return True
    return table.visibility == UserTableVisibility.restricted.value and member is not None and member.is_admin


def can_view_table(table: UserCustomTableModel, user: UserModel, member: MemberAccess | None = None) -> bool:
    """Общую таблицу видит вся компания; личную — владелец, admin, manager; с ограниченным доступом — они же и
    участники. `member` — None, если пользователь не участник."""
    if can_manage_table(table, user, member) or table.visibility == UserTableVisibility.shared.value:
        return True
    return table.visibility == UserTableVisibility.restricted.value and member is not None


def can_edit_table_rows(table: UserCustomTableModel, user: UserModel, member: MemberAccess | None = None) -> bool:
    """Строки правят владелец, admin и manager; в таблице с ограниченным доступом — ещё участники с can_edit.
    В общей таблице (shared) остальные только читают."""
    if not can_view_table(table, user, member):
        return False
    if can_manage_table(table, user, member):
        return True
    return table.visibility == UserTableVisibility.restricted.value and member is not None and member.can_edit


class UserCustomTableService:
    def __init__(self, repo: UserCustomTableRepository, user_repo: UserRepository):
        self.repo = repo
        self.user_repo = user_repo

    # ── доступ ───────────────────────────────────────────────────────────────
    async def _member(self, table: UserCustomTableModel, user: UserModel) -> MemberAccess | None:
        """None — не участник (или участие не нужно: таблица не restricted, владелец, admin, manager)."""
        if table.visibility != UserTableVisibility.restricted.value or can_delete_table(table, user):
            return None
        return (await self.repo.member_access(user.id)).get(table.id)

    async def can_manage(self, table: UserCustomTableModel, user: UserModel) -> bool:
        return can_manage_table(table, user, await self._member(table, user))

    async def _visible_table_or_404(self, table_id: int, user: UserModel) -> UserCustomTableModel:
        table = await self.repo.get_table(table_id)
        # скрытая таблица неотличима от несуществующей
        if table is None or not can_view_table(table, user, await self._member(table, user)):
            raise HTTPException(404, "Таблица не найдена")
        return table

    async def get_visible_table(self, table_id: int, user: UserModel) -> UserCustomTableModel:
        """Таблица, которую пользователь видит (иначе 404). Читает строки тот, кто видит таблицу."""
        return await self._visible_table_or_404(table_id, user)

    async def get_table_for_row_edit(self, table_id: int, user: UserModel) -> UserCustomTableModel:
        """Таблица, в строках которой пользователь может писать: 404, если не видит; 403, если только читает."""
        table = await self._visible_table_or_404(table_id, user)
        if not can_edit_table_rows(table, user, await self._member(table, user)):
            raise HTTPException(403, "В этой таблице у вас доступ только на чтение")
        self._require_active(table)
        return table

    async def list_columns(self, table_id: int) -> list[UserCustomTableColumnModel]:
        return await self.repo.list_columns(table_id)

    @staticmethod
    def _require_active(table: UserCustomTableModel) -> None:
        if table.archived_at is not None:
            raise HTTPException(409, "Таблица в архиве: сначала верните её из архива")

    async def _managed_table_or_error(
        self, table_id: int, user: UserModel, allow_archived: bool = False
    ) -> UserCustomTableModel:
        table = await self._visible_table_or_404(table_id, user)
        if not await self.can_manage(table, user):
            raise HTTPException(403, "Менять таблицу может владелец, admin или manager")
        if not allow_archived:
            self._require_active(table)
        return table

    @staticmethod
    def _column_schema(
        column: UserCustomTableColumnModel, columns: list[UserCustomTableColumnModel]
    ) -> UserTableColumnSchema:
        """Колонка для API; у формулы вместо ключей (`{c12}`) показываются названия колонок."""
        schema = UserTableColumnSchema.model_validate(column)
        if column.data_type == "formula":
            schema = schema.model_copy(update={"formula": formula_display(column.formula, columns)})
        return schema

    @staticmethod
    def _canonical_formula(text: str, columns: list[UserCustomTableColumnModel], own_id: int | None = None) -> str:
        try:
            return canonicalize_formula(text, columns, own_id)
        except FormulaError as e:
            raise HTTPException(422, str(e)) from None

    async def _schema(self, table: UserCustomTableModel, user: UserModel) -> UserTableSchema:
        columns = await self.repo.list_columns(table.id)
        member = await self._member(table, user)
        return UserTableSchema(
            id=table.id,
            name=table.name,
            description=table.description,
            icon=table.icon,
            visibility=table.visibility,
            owner_id=table.owner_id,
            can_edit_rows=table.archived_at is None and can_edit_table_rows(table, user, member),
            folder=table.folder,
            is_template=table.is_template,
            archived=table.archived_at is not None,
            can_manage=can_manage_table(table, user, member),
            columns=[self._column_schema(c, columns) for c in columns],
            created_at=table.created_at,
            updated_at=table.updated_at,
        )

    # ── таблицы ──────────────────────────────────────────────────────────────
    async def list_tables(self, user: UserModel) -> list[UserTableListItem]:
        tables = await self.repo.list_tables(None if _is_manager(user) else user.id)
        counts = await self.repo.columns_count_by_table([t.id for t in tables])
        member_access = await self.repo.member_access(user.id)
        return [
            UserTableListItem(
                id=t.id,
                name=t.name,
                description=t.description,
                icon=t.icon,
                visibility=t.visibility,
                owner_id=t.owner_id,
                columns_count=counts.get(t.id, 0),
                can_edit_rows=t.archived_at is None and can_edit_table_rows(t, user, member_access.get(t.id)),
                folder=t.folder,
                is_template=t.is_template,
                archived=t.archived_at is not None,
                can_manage=can_manage_table(t, user, member_access.get(t.id)),
                created_at=t.created_at,
                updated_at=t.updated_at,
            )
            for t in tables
        ]

    async def get_table(self, table_id: int, user: UserModel) -> UserTableSchema:
        return await self._schema(await self._visible_table_or_404(table_id, user), user)

    async def create_table(self, data: UserTableCreate, user: UserModel) -> UserTableSchema:
        for c in data.columns:
            self._require_good_default(c)
        if await self.repo.count_tables() >= MAX_TABLES_PER_WORKSPACE:
            raise HTTPException(409, f"В компании не больше {MAX_TABLES_PER_WORKSPACE} самостоятельных таблиц")
        if any(c.data_type == "formula" for c in data.columns):
            # Формула ссылается на колонки по названиям, а колонок ещё нет: добавьте её отдельно после создания таблицы
            raise HTTPException(422, "Колонку-формулу добавьте после создания таблицы: сначала нужны числовые колонки")
        self.repo.set_audit_user(user.id)
        table = UserCustomTableModel(
            name=data.name,
            description=data.description,
            icon=data.icon,
            visibility=data.visibility,
            owner_id=user.id,
        )
        configs = [await self._relation_config(None, c, user) for c in data.columns]
        columns = [
            UserCustomTableColumnModel(
                name=c.name,
                data_type=c.data_type,
                options=c.options,
                currency=c.currency,
                position=i,
                is_unique=c.is_unique,
                is_locked=c.is_locked,
                min_value=c.min_value,
                max_value=c.max_value,
                is_required=c.is_required,
                default_value=c.default_value,
                description=c.description,
                max_length=c.max_length,
                check_mode=c.check_mode,
                config=configs[i],
            )
            for i, c in enumerate(data.columns)
        ]
        created = await self.repo.create_table(
            table, columns, event=(user, "create", f"Таблица создана, колонок: {len(columns)}")
        )
        await logger.ainfo("user_table_created", table_id=created.id, columns=len(columns))
        return await self._schema(created, user)

    async def update_table(self, table_id: int, data: UserTableUpdate, user: UserModel) -> UserTableSchema:
        table = await self._managed_table_or_error(table_id, user)
        changes = data.model_dump(exclude_unset=True)
        if "owner_id" in changes:
            if not _is_manager(user):
                raise HTTPException(403, "Сменить владельца таблицы может только admin или manager")
            # get_by_id идёт через scoped-сессию: пользователь другой компании → None
            if await self.user_repo.get_by_id(changes["owner_id"]) is None:
                raise HTTPException(404, "Пользователь не найден")
        self.repo.set_audit_user(user.id)
        for key, value in changes.items():
            setattr(table, key, value)
        self.repo.add_event(table_id, user, "settings", "Изменены настройки: " + ", ".join(sorted(changes)))
        updated = await self.repo.update_table(table)
        await logger.ainfo("user_table_updated", table_id=table_id)
        return await self._schema(updated, user)

    async def delete_table(self, table_id: int, user: UserModel) -> dict:
        table = await self._managed_table_or_error(table_id, user, allow_archived=True)
        if not can_delete_table(table, user):
            raise HTTPException(403, "Удалить таблицу может владелец, admin или manager")
        self.repo.set_audit_user(user.id)
        await self.repo.soft_delete_table(table)
        await logger.ainfo("user_table_deleted", table_id=table_id)
        return {"message": f"User table {table_id} deleted"}

    # ── колонки ──────────────────────────────────────────────────────────────
    async def _column_or_404(self, table_id: int, column_id: int) -> UserCustomTableColumnModel:
        column = await self.repo.get_column(table_id, column_id)
        if column is None:
            raise HTTPException(404, "Колонка не найдена")
        return column

    async def _require_unique_column_name(self, table_id: int, name: str, exclude_id: int | None = None) -> None:
        key = name.casefold()
        for other in await self.repo.list_columns(table_id):
            if other.id != exclude_id and other.name.casefold() == key:
                raise HTTPException(409, f"Колонка «{other.name}» уже есть")

    @staticmethod
    def _require_good_default(column: Any) -> None:
        """Значение по умолчанию должно подходить колонке по типу, списку, диапазону и длине."""
        problem = value_error(column, default_of(column))
        if problem:
            raise HTTPException(422, f"Значение по умолчанию: {problem}")

    async def _check_new_rules(self, column: UserCustomTableColumnModel, changes: dict, user: UserModel) -> None:
        """Нельзя включить запрет, который уже нарушен: сначала данные исправляют. Обязательность с непустым значением
        по умолчанию заполняет пустые ячейки."""
        rules = ("is_unique", "min_value", "max_value", "is_required", "default_value", "max_length", "check_mode")
        if not {*rules, "options"} & changes.keys():
            return
        after = SimpleNamespace(
            name=column.name,
            data_type=column.data_type,
            options=changes.get("options", column.options),
            **{k: changes.get(k, getattr(column, k)) for k in rules},
        )
        low = None if after.min_value is None else float(after.min_value)
        high = None if after.max_value is None else float(after.max_value)
        try:
            check_column_rules(
                column.data_type, after.is_unique, low, high, after.is_required, after.default_value, after.max_length
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        self._require_good_default(after)
        attr = CELL_VALUE_COLUMN_BY_TYPE.get(column.data_type)
        if attr is None:
            return
        blocking = after.check_mode == "block"
        became_blocking = blocking and column.check_mode != "block"
        check_unique = blocking and after.is_unique and (became_blocking or not column.is_unique)
        limits = {"min_value", "max_value", "max_length"} & changes.keys()
        check_values = blocking and (became_blocking or bool(limits))
        if check_unique or check_values:
            values = await self.repo.column_values(column.table_id, column.id, attr)
            if check_values:
                bad = [v for v in values if value_error(after, v)]
                if bad:
                    shown = plain_number(bad[0]) if column.data_type in NUMERIC_TYPES else str(bad[0])[:60]
                    raise HTTPException(
                        409,
                        f"Правило нарушают уже {len(bad)} значений, например {shown}. Исправьте их или выберите "
                        "режим «предупреждение»",
                    )
            if check_unique and len({normalize(v) for v in values}) != len(values):
                raise HTTPException(
                    409, f"В колонке «{column.name}» уже есть повторы. Найдите их через «Поиск дубликатов» и исправьте"
                )
        if after.is_required and not column.is_required:
            await self._fill_required(column, default_of(after), user)

    async def _fill_required(self, column: UserCustomTableColumnModel, value: Any, user: UserModel) -> None:
        """Пустые ячейки обязательной колонки заполняются значением по умолчанию через ORM (аудит и события)."""
        rows = UserCustomTableRowRepository(self.repo.session)
        empty = await rows.rows_without_value(column.table_id, column.id, CELL_VALUE_COLUMN_BY_TYPE[column.data_type])
        if not empty:
            return
        if value is None:
            raise HTTPException(
                409, f"Пустых значений: {len(empty)}. Задайте значение по умолчанию — им будут заполнены пустые ячейки"
            )
        rows.set_audit_user(user.id)
        cells = {c.row_id: c for c in await rows.list_cells([r.id for r in empty]) if c.column_id == column.id}
        for row in empty:
            cell = cells.get(row.id)
            if cell is None:
                cell = UserCustomTableCellModel(row_id=row.id, column_id=column.id)
                rows.add_cell(cell)
            setattr(cell, CELL_VALUE_COLUMN_BY_TYPE[column.data_type], value)
            row.updated_at = datetime.now(timezone.utc)  # новая версия строки

    async def _relation_config(self, table_id: int | None, data: UserTableColumnCreate, user: UserModel) -> dict | None:
        from src.services.table_relation_service import TableRelationService  # импорт здесь: сервисы взаимно связаны

        return await TableRelationService(self).column_config(table_id, data, user)

    async def add_column(self, table_id: int, data: UserTableColumnCreate, user: UserModel) -> UserTableColumnSchema:
        table = await self._managed_table_or_error(table_id, user)
        if len(await self.repo.list_columns(table.id)) >= MAX_COLUMNS_PER_TABLE:
            raise HTTPException(409, f"В таблице не больше {MAX_COLUMNS_PER_TABLE} колонок")
        await self._require_unique_column_name(table.id, data.name)
        existing = await self.repo.list_columns(table.id)
        formula = (
            self._canonical_formula(data.formula, existing) if data.data_type == "formula" and data.formula else None
        )
        config = await self._relation_config(table.id, data, user)
        self.repo.set_audit_user(user.id)
        column = UserCustomTableColumnModel(
            config=config,
            table_id=table.id,
            name=data.name,
            data_type=data.data_type,
            options=data.options,
            currency=data.currency,
            formula=formula,
            is_unique=data.is_unique,
            is_locked=data.is_locked,
            min_value=data.min_value,
            max_value=data.max_value,
            is_required=data.is_required,
            default_value=data.default_value,
            description=data.description,
            max_length=data.max_length,
            check_mode=data.check_mode,
            position=await self.repo.max_column_position(table.id) + 1,
        )
        self._require_good_default(data)
        if data.is_required and data.default_value is None:
            if await UserCustomTableRowRepository(self.repo.session).count_rows(table.id):
                raise HTTPException(409, "В таблице уже есть строки: задайте значение по умолчанию")
        self.repo.add_event(table.id, user, "column_add", f"Добавлена колонка «{data.name}»")
        created = await self.repo.create_column(column)
        if created.is_required:
            await self._fill_required(created, default_of(created), user)
            await self.repo.update_column(created)  # фиксирует заполнение
        await logger.ainfo("user_table_column_created", table_id=table.id, column_id=created.id)
        return self._column_schema(created, [*existing, created])

    async def update_column(
        self, table_id: int, column_id: int, data: UserTableColumnUpdate, user: UserModel
    ) -> UserTableColumnSchema:
        table = await self._managed_table_or_error(table_id, user)
        column = await self._column_or_404(table.id, column_id)
        changes = data.model_dump(exclude_unset=True)
        if "options" in changes and column.data_type not in OPTION_TYPES:
            raise HTTPException(422, "Значения списка есть только у колонки типа select или multiselect")
        if "currency" in changes and column.data_type != "money":
            raise HTTPException(422, "Валюта есть только у денежной колонки")
        if "formula" in changes and column.data_type != "formula":
            raise HTTPException(422, "Формула есть только у колонки типа formula")
        if "name" in changes:
            await self._require_unique_column_name(table.id, changes["name"], exclude_id=column.id)
        existing = await self.repo.list_columns(table.id)
        if "formula" in changes:
            changes["formula"] = self._canonical_formula(changes["formula"], existing, own_id=column.id)
        await self._check_new_rules(column, changes, user)
        self.repo.set_audit_user(user.id)
        for key, value in changes.items():
            setattr(column, key, value)
        self.repo.add_event(
            table.id, user, "column_edit", f"Изменена колонка «{column.name}»: " + ", ".join(sorted(changes))
        )
        updated = await self.repo.update_column(column)
        await logger.ainfo("user_table_column_updated", table_id=table.id, column_id=column_id)
        return self._column_schema(updated, existing)

    async def delete_column(self, table_id: int, column_id: int, user: UserModel) -> dict:
        table = await self._managed_table_or_error(table_id, user)
        column = await self._column_or_404(table.id, column_id)
        used_by = formulas_using(column, await self.repo.list_columns(table.id))
        if used_by:
            names = ", ".join(f"«{n}»" for n in used_by)
            raise HTTPException(
                409, f"Колонка «{column.name}» используется в формулах: {names}. Сначала измените или удалите их"
            )
        self.repo.set_audit_user(user.id)
        used = [
            c.name
            for c in await self.repo.list_columns(table.id)
            if c.data_type == "lookup" and (c.config or {}).get("relation_column_id") == column.id
        ]
        if used:
            raise HTTPException(409, "По этой связи считают колонки: " + ", ".join(f"«{n}»" for n in used))
        self.repo.add_event(table.id, user, "column_delete", f"Удалена колонка «{column.name}»")
        await self.repo.soft_delete_column(column)
        await logger.ainfo("user_table_column_deleted", table_id=table.id, column_id=column_id)
        return {"message": f"Column {column_id} deleted"}

    # ── участники (ограниченный доступ) ──────────────────────────────────────
    async def _member_schemas(self, table_id: int) -> list[UserTableMemberSchema]:
        result = []
        for member in await self.repo.list_members(table_id):
            account = await self.user_repo.get_by_id(member.user_id)
            result.append(
                UserTableMemberSchema(
                    user_id=member.user_id,
                    username=account.username if account else None,
                    can_edit=member.can_edit,
                    is_admin=member.is_admin,
                )
            )
        return result

    async def list_groups(self, table_id: int, user: UserModel) -> list[UserTableGroupSchema]:
        table = await self._managed_table_or_error(table_id, user)
        return await self._group_schemas(table.id)

    async def set_groups(
        self, table_id: int, data: UserTableGroupsUpdate, user: UserModel
    ) -> list[UserTableGroupSchema]:
        """Заменяет список групп с доступом. Группа должна быть из этой компании."""
        table = await self._managed_table_or_error(table_id, user)
        wanted = {g.group_id: (g.can_edit or g.is_admin, g.is_admin) for g in data.groups}
        session = self.repo.session
        if wanted:
            found = await session.execute(select(GroupModel.id).where(GroupModel.id.in_(wanted)))
            if len(found.scalars().all()) != len(wanted):
                raise HTTPException(422, "Такой группы нет")
        model = UserTableGroupAccessModel
        existing = {
            g.group_id: g for g in (await session.execute(select(model).where(model.table_id == table.id))).scalars()
        }
        for group_id, (can_edit, is_admin) in wanted.items():
            grant = existing.pop(group_id, None)
            if grant is None:
                session.add(
                    model(
                        workspace_id=user.workspace_id,
                        table_id=table.id,
                        group_id=group_id,
                        can_edit=can_edit,
                        is_admin=is_admin,
                    )
                )
            else:
                grant.can_edit, grant.is_admin = can_edit, is_admin
        for grant in existing.values():
            await session.delete(grant)
        self.repo.add_event(table.id, user, "members", f"Изменён доступ групп: {len(wanted)}")
        await self.repo.commit()
        return await self._group_schemas(table.id)

    async def _group_schemas(self, table_id: int) -> list[UserTableGroupSchema]:
        model = UserTableGroupAccessModel
        query = (
            select(model, GroupModel.name)
            .join(GroupModel, GroupModel.id == model.group_id)
            .where(model.table_id == table_id)
            .order_by(GroupModel.name)
        )
        return [
            UserTableGroupSchema(group_id=g.group_id, name=name, can_edit=g.can_edit, is_admin=g.is_admin)
            for g, name in (await self.repo.session.execute(query)).all()
        ]

    async def list_members(self, table_id: int, user: UserModel) -> list[UserTableMemberSchema]:
        """Список участников видят только те, кто управляет таблицей (владелец, admin, manager)."""
        table = await self._managed_table_or_error(table_id, user)
        return await self._member_schemas(table.id)

    async def set_members(
        self, table_id: int, data: UserTableMembersUpdate, user: UserModel
    ) -> list[UserTableMemberSchema]:
        """Заменяет список участников целиком. Доступ получают только при видимости restricted; список можно
        подготовить заранее. Каждый участник должен быть пользователем этой компании."""
        table = await self._managed_table_or_error(table_id, user)
        if len(data.members) > MAX_TABLE_MEMBERS:
            raise HTTPException(409, f"Не больше {MAX_TABLE_MEMBERS} участников")
        for item in data.members:
            if await self.user_repo.get_by_id(item.user_id) is None:  # scoped: чужая компания → None
                raise HTTPException(422, f"Пользователь с id {item.user_id} не найден")

        self.repo.set_audit_user(user.id)
        existing = {m.user_id: m for m in await self.repo.list_members(table.id, include_deleted=True)}
        wanted = {item.user_id: (item.can_edit or item.is_admin, item.is_admin) for item in data.members}
        for user_id, (can_edit, is_admin) in wanted.items():
            member = existing.get(user_id)
            if member is None:
                self.repo.add_member(
                    UserCustomTableMemberModel(table_id=table.id, user_id=user_id, can_edit=can_edit, is_admin=is_admin)
                )
                continue
            if member.is_deleted:
                member.restore(self.repo.session)
            if (member.can_edit, member.is_admin) != (can_edit, is_admin):
                member.can_edit, member.is_admin = can_edit, is_admin
        for user_id, member in existing.items():
            if user_id not in wanted and not member.is_deleted:
                member.soft_delete(self.repo.session)
        self.repo.add_event(table.id, user, "members", f"Изменён список участников: {len(wanted)}")
        await self.repo.commit()
        await logger.ainfo("user_table_members_set", table_id=table.id, members=len(wanted))
        return await self._member_schemas(table.id)
