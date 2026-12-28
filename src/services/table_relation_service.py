# src/services/table_relation_service.py
"""Связи между своими таблицами: проверка настроек колонок, выбор записей и переходы по связям.

Правило одно: связь не раскрывает записи таблицы, которую пользователь не видит."""

from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select

from src.models.user import UserModel
from src.models.user_custom_table import (
    UserCustomTableCellModel,
    UserCustomTableColumnModel,
    UserCustomTableLinkModel,
    UserCustomTableModel,
    UserCustomTableRowModel,
)
from src.schemas.user_custom_table import LinkedRecord, LinkGroup, RowLinks, UserTableColumnCreate
from src.services.table_relations import LABEL_TYPES, NUMBER_TYPES, label_column
from src.services.user_custom_table_service import UserCustomTableService

OPTIONS_LIMIT = 50
BACKLINKS_LIMIT = 100


class TableRelationService:
    def __init__(self, tables: UserCustomTableService):
        self.tables = tables
        self.repo = tables.repo
        self.session = tables.repo.session

    async def column_config(
        self, table_id: int | None, data: UserTableColumnCreate, user: UserModel
    ) -> dict[str, Any] | None:
        """Проверяет настройки новой колонки и возвращает то, что сохранить в `config`."""
        if data.relation is not None:
            target = await self.tables.get_visible_table(data.relation.table_id, user)
            if target.archived_at is not None:
                raise HTTPException(409, "Нельзя связать с таблицей из архива")
            label = data.relation.label_column_id
            if label is not None:
                found = {c.id: c for c in await self.repo.list_columns(target.id)}
                if label not in found or found[label].data_type not in LABEL_TYPES:
                    raise HTTPException(422, "Названием записи может быть только текстовая колонка целевой таблицы")
            return data.relation.model_dump()
        if data.lookup is None:
            return None
        own = {c.id: c for c in await self.repo.list_columns(table_id)} if table_id is not None else {}
        relation = own.get(data.lookup.relation_column_id)
        if relation is None or relation.data_type != "relation":
            raise HTTPException(422, "Выберите колонку-связь этой таблицы")
        config = relation.config or {}
        target = await self.tables.get_visible_table(int(config.get("table_id", 0)), user)
        if data.lookup.function != "count":
            columns = {c.id: c for c in await self.repo.list_columns(target.id)}
            source = columns.get(data.lookup.target_column_id or 0)
            if source is None:
                raise HTTPException(422, "Выберите колонку связанной таблицы")
            allowed = (*LABEL_TYPES, *NUMBER_TYPES, "date") if data.lookup.function == "value" else NUMBER_TYPES
            if source.data_type not in allowed:
                raise HTTPException(422, "Эта функция не подходит к типу выбранной колонки")
            if data.lookup.function == "value" and config.get("multiple") and source.data_type not in LABEL_TYPES:
                raise HTTPException(422, "Связь с несколькими записями: для чисел и дат выберите сумму или итог")
        return data.lookup.model_dump()

    async def verify_targets(
        self, column: UserCustomTableColumnModel, value: str, current: str | None, user: UserModel
    ) -> None:
        """Новые номера связи: таблица видна пользователю, строки живые. Уже стоящие не перепроверяются."""
        ids = [int(v) for v in value.split("\n") if v]
        config = column.config or {}
        if len(ids) > 1 and not config.get("multiple"):
            raise HTTPException(422, f"Колонка «{column.name}»: можно выбрать только одну запись")
        added = set(ids) - {int(v) for v in (current or "").split("\n") if v}
        if not added:
            return
        target_id = int(config.get("table_id", 0))
        await self.tables.get_visible_table(target_id, user)
        row = UserCustomTableRowModel
        found = await self.session.execute(
            select(func.count(row.id)).where(row.table_id == target_id, row.id.in_(added), row.not_deleted_filter())
        )
        if found.scalar_one() != len(added):
            raise HTTPException(422, f"Колонка «{column.name}»: такой записи нет в связанной таблице")

    async def _labels(self, table_id: int, label_id: int | None, *conditions: Any, limit: int) -> list[LinkedRecord]:
        """Живые строки таблицы с названиями."""
        row, cell = UserCustomTableRowModel, UserCustomTableCellModel
        if label_id is None:
            label_id = label_column({}, await self.repo.list_columns(table_id))
        query = (
            select(row.id, cell.value_text)
            .outerjoin(cell, (cell.row_id == row.id) & (cell.column_id == label_id))
            .where(row.table_id == table_id, row.not_deleted_filter(), *conditions)
            .order_by(cell.value_text, row.id)
            .limit(limit)
        )
        return [LinkedRecord(id=i, label=text or f"№ {i}") for i, text in (await self.session.execute(query)).all()]

    async def options(self, table_id: int, column_id: int, search: str | None, user: UserModel) -> list[LinkedRecord]:
        """Записи целевой таблицы для выбора в связи."""
        table = await self.tables.get_visible_table(table_id, user)
        column = await self.tables._column_or_404(table.id, column_id)
        if column.data_type != "relation":
            raise HTTPException(422, "Это не колонка-связь")
        config = column.config or {}
        target = await self.tables.get_visible_table(int(config.get("table_id", 0)), user)
        label_id = label_column(config, await self.repo.list_columns(target.id))
        records = await self._labels(target.id, label_id, limit=10_000 if search else OPTIONS_LIMIT)
        if search:  # регистр приводим в Python: lower() в SQLite не знает кириллицу
            needle = search.strip().lower()
            records = [r for r in records if needle in r.label.lower() or needle == str(r.id)]
        return records[:OPTIONS_LIMIT]

    async def _visible(self, user: UserModel) -> dict[int, UserCustomTableModel]:
        return {t.id: await self.tables.get_visible_table(t.id, user) for t in await self.tables.list_tables(user)}

    async def row_links(self, table_id: int, row_id: int, user: UserModel) -> RowLinks:
        table = await self.tables.get_visible_table(table_id, user)
        row, link = UserCustomTableRowModel, UserCustomTableLinkModel
        found = await self.session.execute(
            select(row.id).where(row.id == row_id, row.table_id == table.id, row.not_deleted_filter())
        )
        if found.first() is None:
            raise HTTPException(404, "Строка не найдена")
        visible = await self._visible(user)

        outgoing: list[LinkGroup] = []
        for column in await self.repo.list_columns(table.id):
            if column.data_type != "relation":
                continue
            target = visible.get(int((column.config or {}).get("table_id", 0)))
            if target is None:
                continue
            ids = select(link.target_row_id).where(link.row_id == row_id, link.column_id == column.id)
            label_id = label_column(column.config or {}, await self.repo.list_columns(target.id))
            items = await self._labels(target.id, label_id, row.id.in_(ids), limit=BACKLINKS_LIMIT)
            if items:
                outgoing.append(
                    LinkGroup(column_name=column.name, table_id=target.id, table_name=target.name, items=items)
                )

        incoming: list[LinkGroup] = []
        column_model = UserCustomTableColumnModel
        # DISTINCT по JSON-колонке PostgreSQL не умеет: сначала номера колонок, потом сами колонки
        ids_query = select(link.column_id).where(link.target_row_id == row_id)
        columns_query = select(column_model).where(column_model.id.in_(ids_query), column_model.not_deleted_filter())
        for column in (await self.session.execute(columns_query.order_by(column_model.id))).scalars():
            source = visible.get(column.table_id)
            if source is None:
                continue
            rows = select(link.row_id).where(link.target_row_id == row_id, link.column_id == column.id)
            items = await self._labels(source.id, None, row.id.in_(rows), limit=BACKLINKS_LIMIT)
            if items:
                incoming.append(
                    LinkGroup(column_name=column.name, table_id=source.id, table_name=source.name, items=items)
                )
        return RowLinks(outgoing=outgoing, incoming=incoming)
