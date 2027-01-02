# src/services/table_management_service.py
"""Управление своими таблицами: копия, шаблоны, таблица из выборки CRM, архив и журнал."""

from datetime import datetime, timezone
from typing import Any

import structlog
from fastapi import HTTPException
from sqlalchemy import select

from src.models.table_rule import TableRuleSetModel
from src.models.user import UserModel
from src.models.user_custom_table import (
    UserCustomTableCellModel,
    UserCustomTableColumnModel,
    UserCustomTableModel,
    UserCustomTableRowModel,
    UserTableEventModel,
)
from src.schemas.user_custom_table import (
    TableCopy,
    TableEventSchema,
    TableFromSelection,
    TableFromTemplate,
    TableTemplateItem,
    UserTableColumnCreate,
    UserTableCreate,
    UserTableSchema,
)
from src.services.table_formula import tokenize
from src.services.table_query_service import TableQueryService
from src.services.table_templates import BUILTIN_TEMPLATES
from src.services.user_custom_table_service import MAX_TABLES_PER_WORKSPACE, UserCustomTableService

logger = structlog.get_logger()

MAX_COPY_ROWS = 10_000
MAX_SELECTION_ROWS = 5_000
JOURNAL_LIMIT = 200
_VALUES = ("value_text", "value_number", "value_date", "value_bool", "value_ref", "value_datetime", "value_links")
_SETTINGS = (
    "name", "data_type", "options", "currency", "position", "is_unique", "min_value", "max_value",
    "is_required", "default_value", "description", "max_length", "check_mode", "config", "is_locked",
)  # fmt: skip


def remap_formula(formula: str, keys: dict[str, str]) -> str:
    """Ключи колонок в формуле копии. Текст в кавычках не трогается."""
    for token in reversed(tokenize(formula)):
        if token.kind == "ref":
            key = keys.get(token.text[1:-1].strip())
            if key is not None:
                formula = f"{formula[: token.pos]}{{{key}}}{formula[token.end :]}"
    return formula


class TableManagementService:
    def __init__(self, tables: UserCustomTableService):
        self.tables = tables
        self.repo = tables.repo
        self.session = tables.repo.session

    async def _require_room(self) -> None:
        if await self.repo.count_tables() >= MAX_TABLES_PER_WORKSPACE:
            raise HTTPException(409, f"В компании не больше {MAX_TABLES_PER_WORKSPACE} самостоятельных таблиц")

    # ── копия и шаблоны ──────────────────────────────────────────────────────
    async def copy(
        self, table_id: int, data: TableCopy, user: UserModel, visibility: str = "private"
    ) -> UserTableSchema:
        """Копия становится таблицей того, кто копирует. Виды, заливка и участники не копируются."""
        source = await self.tables.get_visible_table(table_id, user)
        await self._require_room()
        columns = await self.repo.list_columns(source.id)
        rows: list[UserCustomTableRowModel] = []
        new_rows: dict[int, UserCustomTableRowModel] = {}
        if data.with_data:
            row = UserCustomTableRowModel
            query = select(row).where(row.table_id == source.id, row.not_deleted_filter())
            rows = list((await self.session.execute(query.order_by(row.id).limit(MAX_COPY_ROWS + 1))).scalars())
            if len(rows) > MAX_COPY_ROWS:
                raise HTTPException(409, f"С данными копируются таблицы до {MAX_COPY_ROWS} строк")

        self.repo.set_audit_user(user.id)
        copy = UserCustomTableModel(
            name=data.name, description=source.description, icon=source.icon, visibility=visibility, owner_id=user.id
        )
        self.session.add(copy)
        await self.session.flush()
        copies = {
            c.id: UserCustomTableColumnModel(table_id=copy.id, **{name: getattr(c, name) for name in _SETTINGS})
            for c in columns
        }
        self.session.add_all(copies.values())
        await self.session.flush()
        keys = {c.key: copies[c.id].key for c in columns}
        for column in columns:
            if column.formula:
                copies[column.id].formula = remap_formula(column.formula, keys)

        if rows:
            new_rows = {r.id: UserCustomTableRowModel(table_id=copy.id) for r in rows}
            self.session.add_all(new_rows.values())
            await self.session.flush()
            cell = UserCustomTableCellModel
            # подзапросом, а не списком id: у базы есть предел числа параметров
            live = select(UserCustomTableRowModel.id).where(
                UserCustomTableRowModel.table_id == source.id, UserCustomTableRowModel.not_deleted_filter()
            )
            query = select(cell).where(cell.row_id.in_(live), cell.column_id.in_(list(copies)))
            for old in (await self.session.execute(query)).scalars():
                self.session.add(
                    UserCustomTableCellModel(
                        row_id=new_rows[old.row_id].id,
                        column_id=copies[old.column_id].id,
                        **{name: getattr(old, name) for name in _VALUES},
                    )
                )
        self._remap_relations(source.id, copy.id, columns, copies, rows, new_rows)
        await self._copy_rules(source.id, copy.id, keys, user)
        what = "с данными" if data.with_data else "только структура"
        self.repo.add_event(copy.id, user, "copy", f"Копия таблицы «{source.name}» ({what}), строк: {len(rows)}")
        await self.repo.commit()
        return await self.tables.get_table(copy.id, user)

    def _remap_relations(
        self, source_id: int, copy_id: int, columns: list, copies: dict, rows: list, new_rows: dict
    ) -> None:
        """В копии «из связанной» считает по своей связи, а связь таблицы с самой собой ведёт внутрь копии."""
        inner: set[int] = set()
        for column in columns:
            config = dict(column.config or {})
            if column.data_type == "lookup" and config.get("relation_column_id") in copies:
                config["relation_column_id"] = copies[config["relation_column_id"]].id
            elif column.data_type == "relation" and config.get("table_id") == source_id:
                config["table_id"] = copy_id
                if config.get("label_column_id") in copies:
                    config["label_column_id"] = copies[config["label_column_id"]].id
                inner.add(copies[column.id].id)
            else:
                continue
            copies[column.id].config = config
        if not inner or not rows:
            return
        ids = {old: new.id for old, new in new_rows.items()}
        for cell in list(self.session.new):
            if isinstance(cell, UserCustomTableCellModel) and cell.column_id in inner and cell.value_links:
                kept = [str(ids[int(v)]) for v in cell.value_links.split("\n") if v and int(v) in ids]
                cell.value_links = "\n" + "\n".join(kept) + "\n" if kept else None

    async def _copy_rules(self, source_id: int, copy_id: int, keys: dict[str, str], user: UserModel) -> None:
        query = select(TableRuleSetModel).where(TableRuleSetModel.source == f"uct_{source_id}")
        stored = (await self.session.execute(query)).scalar_one_or_none()
        if stored is None:
            return
        rules = [{**r, "column": keys[r["column"]]} for r in stored.rules if r.get("column") in keys]
        self.session.add(
            TableRuleSetModel(workspace_id=user.workspace_id, source=f"uct_{copy_id}", rules=rules, updated_by=user.id)
        )

    async def templates(self, user: UserModel) -> list[TableTemplateItem]:
        items = [
            TableTemplateItem(
                key=f"builtin:{key}",
                name=spec["name"],
                description=spec["description"],
                columns=[c["name"] for c in spec["columns"]],
            )
            for key, spec in BUILTIN_TEMPLATES.items()
        ]
        for table in await self.tables.list_tables(user):
            if table.is_template and not table.archived:
                columns = await self.repo.list_columns(table.id)
                items.append(
                    TableTemplateItem(
                        key=f"table:{table.id}",
                        name=table.name,
                        description=table.description,
                        columns=[c.name for c in columns],
                    )
                )
        return items

    async def from_template(self, data: TableFromTemplate, user: UserModel) -> UserTableSchema:
        kind, _, value = data.template.partition(":")
        if kind == "builtin" and value in BUILTIN_TEMPLATES:
            spec = BUILTIN_TEMPLATES[value]
            return await self.tables.create_table(
                UserTableCreate(
                    name=data.name,
                    description=spec["description"],
                    icon=None,
                    visibility=data.visibility,
                    columns=[UserTableColumnCreate(**c) for c in spec["columns"]],
                ),
                user,
            )
        if kind == "table" and value.isdigit():
            source = await self.tables.get_visible_table(int(value), user)
            if source.is_template:
                return await self.copy(source.id, TableCopy(name=data.name), user, visibility=data.visibility)
        raise HTTPException(404, "Шаблон не найден")

    # ── таблица из выборки CRM ───────────────────────────────────────────────
    async def from_selection(
        self, data: TableFromSelection, query_service: TableQueryService, user: UserModel
    ) -> UserTableSchema:
        """Строки — ссылки на клиентов или сделки; поля записей не копируются. Права и фильтры — как в таблице CRM."""
        query_service._check_limits(data.filters, [])
        source, available = await query_service.resolve(data.source, user)
        selected = query_service._select_columns(source, available, data.columns)
        conditions = query_service._conditions(source, available, user.workspace_id, data.filters)
        searched = query_service._search_condition(available, selected, data.search)
        if searched is not None:
            conditions.append(searched)
        query = source.joins(select(source.model.id.label("_id"))).where(*conditions)
        query = query.order_by(source.model.id).limit(MAX_SELECTION_ROWS + 1)
        ids = [r["_id"] for r in await query_service.repo.rows(query)]
        if not ids:
            raise HTTPException(422, "В выборке нет ни одной записи")
        if len(ids) > MAX_SELECTION_ROWS:
            raise HTTPException(409, f"В выборке больше {MAX_SELECTION_ROWS} записей: уточните фильтры")

        link, label = ("client", "Клиент") if data.source == "clients" else ("deal", "Сделка")
        await self._require_room()
        self.repo.set_audit_user(user.id)
        # одной транзакцией: не получится вставить строки — не останется и пустой таблицы
        table = UserCustomTableModel(name=data.name, visibility=data.visibility, owner_id=user.id)
        self.session.add(table)
        await self.session.flush()
        column = UserCustomTableColumnModel(table_id=table.id, name=label, data_type=link, position=0)
        rows = [UserCustomTableRowModel(table_id=table.id) for _ in ids]
        self.session.add_all([column, *rows])
        await self.session.flush()
        self.session.add_all(
            UserCustomTableCellModel(row_id=row.id, column_id=column.id, value_ref=found)
            for row, found in zip(rows, ids, strict=True)
        )
        self.repo.add_event(table.id, user, "selection", f"Создана из выборки «{source.label}»: {len(ids)} записей")
        await self.repo.commit()
        return await self.tables.get_table(table.id, user)

    # ── архив и журнал ───────────────────────────────────────────────────────
    async def set_archived(self, table_id: int, archived: bool, user: UserModel) -> UserTableSchema:
        table = await self.tables._managed_table_or_error(table_id, user, allow_archived=True)
        if (table.archived_at is not None) != archived:
            self.repo.set_audit_user(user.id)
            table.archived_at = datetime.now(timezone.utc) if archived else None
            action = "archive" if archived else "restore"
            self.repo.add_event(table.id, user, action, "Отправлена в архив" if archived else "Возвращена из архива")
            await self.repo.update_table(table)
        return await self.tables.get_table(table.id, user)

    async def journal(self, table_id: int, user: UserModel) -> list[TableEventSchema]:
        await self.tables._managed_table_or_error(table_id, user, allow_archived=True)
        event = UserTableEventModel
        query = (
            select(event, UserModel.username)
            .outerjoin(UserModel, UserModel.id == event.user_id)
            .where(event.table_id == table_id)
            .order_by(event.id.desc())
            .limit(JOURNAL_LIMIT)
        )
        found: list[Any] = list((await self.session.execute(query)).all())
        return [
            TableEventSchema(id=e.id, action=e.action, summary=e.summary, username=name, created_at=e.created_at)
            for e, name in found
        ]
