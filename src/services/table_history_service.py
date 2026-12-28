# src/services/table_history_service.py
"""История изменений одной ячейки Smart Tables: кто, когда и что поменял.

Новых таблиц не нужно: изменения уже пишутся в audit_log (AuditMixin) —
  · ячейки своих таблиц (`user_custom_table_cells`),
  · значения своих полей клиентов и сделок (`custom_field_values`),
  · простые поля клиентов, сделок и позиций (`clients`, `deals`, `deal_items`): колонка совпадает с полем записи.
Колонки, значение которых собрано из нескольких полей или вычисляется (имя ответственного, формула, стадия по названию),
истории не имеют: ответ честно говорит об этом (`supported=False`) и называет причину.

Права: история своей таблицы — тем, кто видит таблицу; история таблиц CRM — admin и manager (видно, кто что менял).
Данные другой компании не показываются никогда: записи аудита отбираются по workspace_id пользователя.
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import structlog
from fastapi import HTTPException
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.audit import AuditAction, AuditLog
from src.models.client import ClientModel
from src.models.custom_field import VALUE_COLUMN_BY_TYPE, CustomFieldModel
from src.models.deal import DealModel
from src.models.deal_item import DealItemModel
from src.models.task import SpisokModel
from src.models.user import UserModel, UserRole
from src.models.user_custom_table import (
    CELL_VALUE_COLUMN_BY_TYPE,
    UserCustomTableCellModel,
)
from src.schemas.tables import CellHistory, CellHistoryItem
from src.services import table_tasks_source
from src.services.column_types import NUMERIC_TYPES, unpack_multi
from src.services.table_query_service import TableQueryService
from src.services.table_registry import parse_user_table_source_key
from src.services.user_custom_table_row_service import UserCustomTableRowService

logger = structlog.get_logger()

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
_SCAN = 500  # сколько последних записей аудита записи просматриваем, выбирая изменения нужного поля

_CRM_MODELS = {"clients": ClientModel, "deals": DealModel, "deal_items": DealItemModel, "tasks": SpisokModel}
_LINK_TYPES = {"client", "deal", "user"}


def _typed(column_type: str, value: Any) -> Any:
    """Значение из JSON аудита в виде, как его отдаёт API таблиц: числа — числами (Decimal в аудите — строка)."""
    if value is None:
        return None
    if column_type == "relation":
        return ", ".join(f"№ {v}" for v in str(value).split("\n") if v)
    if column_type == "multiselect":
        return ", ".join(unpack_multi(value))
    if column_type in NUMERIC_TYPES and not isinstance(value, bool):
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            return value
        return int(number) if number == number.to_integral_value() else float(number)
    return value


class TableHistoryService:
    def __init__(
        self,
        session: AsyncSession,
        query_service: TableQueryService,
        row_service: UserCustomTableRowService,
    ):
        self.session = session
        self.query_service = query_service
        self.row_service = row_service

    async def cell_history(
        self,
        source_key: str,
        row_id: int,
        field: str,
        user: UserModel,
        limit: int = DEFAULT_LIMIT,
    ) -> CellHistory:
        limit = max(1, min(limit, MAX_LIMIT))
        table_id = parse_user_table_source_key(source_key)
        if table_id is not None:
            return await self._user_table_cell(table_id, source_key, row_id, field, user, limit)
        return await self._crm_cell(source_key, row_id, field, user, limit)

    # ── своя таблица ─────────────────────────────────────────────────────────
    async def _user_table_cell(
        self,
        table_id: int,
        source_key: str,
        row_id: int,
        field: str,
        user: UserModel,
        limit: int,
    ) -> CellHistory:
        columns = await self.row_service._columns_by_key(table_id, user)  # таблица должна быть видна, иначе 404
        column = columns.get(field)
        if column is None:
            raise HTTPException(422, f"Неизвестная колонка «{field}»")
        base = {
            "source": source_key,
            "row_id": row_id,
            "field": field,
            "label": column.name,
        }
        if column.data_type == "formula":
            return CellHistory(
                **base,
                supported=False,
                reason="Значение считается по формуле и само не хранится",
                items=[],
            )
        row = await self.row_service.row_repo.get_row(table_id, row_id)
        if row is None:
            row = await self.row_service.row_repo.get_deleted_row(table_id, row_id)
        if row is None:
            raise HTTPException(404, "Строка не найдена")
        cells = await self.row_service.row_repo.list_cells([row.id])
        cell: UserCustomTableCellModel | None = next((c for c in cells if c.column_id == column.id), None)
        if cell is None:  # ячейку ни разу не заполняли
            return CellHistory(**base, supported=True, items=[])
        attribute = CELL_VALUE_COLUMN_BY_TYPE[column.data_type]
        return await self._build(
            base,
            "user_custom_table_cells",
            cell.id,
            attribute,
            column.data_type,
            user,
            limit,
        )

    # ── CRM ─────────────────────────────────────────────────────────────────
    async def _crm_cell(self, source_key: str, row_id: int, field: str, user: UserModel, limit: int) -> CellHistory:
        _, columns = await self.query_service.resolve(source_key, user)  # неизвестный источник — 404
        if user.role not in (UserRole.admin, UserRole.manager):
            raise HTTPException(
                403,
                "История изменений таблиц CRM доступна администраторам и менеджерам",
            )
        column = columns.get(field)
        if column is None:
            raise HTTPException(422, f"Неизвестная колонка «{field}»")
        base = {
            "source": source_key,
            "row_id": row_id,
            "field": field,
            "label": column.label,
        }
        unsupported = "Значение собрано из нескольких полей или вычисляется, отдельной истории у него нет"

        if field.startswith("cf_"):
            field_id = int(field.removeprefix("cf_"))
            custom = (
                await self.session.execute(
                    select(CustomFieldModel).where(
                        CustomFieldModel.id == field_id,
                        CustomFieldModel.not_deleted_filter(),
                    )
                )
            ).scalar_one_or_none()
            if custom is None:
                raise HTTPException(422, f"Неизвестная колонка «{field}»")
            from src.repositories.custom_field_repository import CustomFieldRepository

            value = await CustomFieldRepository(self.session).get_value(field_id, row_id)
            if value is None:
                return CellHistory(**base, supported=True, items=[])
            attribute = VALUE_COLUMN_BY_TYPE[custom.field_type]
            return await self._build(
                base,
                "custom_field_values",
                value.id,
                attribute,
                column.type,
                user,
                limit,
            )

        model = _CRM_MODELS.get(source_key)
        if model is None or column.linked or field not in sa_inspect(model).columns.keys():
            return CellHistory(**base, supported=False, reason=unsupported, items=[])
        visible = table_tasks_source.visibility(user) if source_key == "tasks" else []
        exists = (
            await self.session.execute(select(model.id).where(model.id == row_id, model.not_deleted_filter(), *visible))
        ).first()
        if exists is None:
            raise HTTPException(404, "Строка не найдена")
        history = await self._build(base, model.__tablename__, row_id, field, column.type, user, limit)
        if source_key == "tasks" and field in table_tasks_source.ENUM_BY_LABEL:
            names = {value.value: label for label, value in table_tasks_source.ENUM_BY_LABEL[field].items()}
            history.items = [
                item.model_copy(update={k: names.get(getattr(item, k), getattr(item, k)) for k in ("old", "new")})
                for item in history.items
            ]
        return history

    # ── записи аудита ────────────────────────────────────────────────────────
    async def _build(
        self,
        base: dict[str, Any],
        entity_type: str,
        entity_id: int,
        attribute: str,
        column_type: str,
        user: UserModel,
        limit: int,
    ) -> CellHistory:
        result = await self.session.execute(
            select(AuditLog)
            .where(
                AuditLog.workspace_id == user.workspace_id,  # чужая компания не видна никогда
                AuditLog.entity_type == entity_type,
                AuditLog.entity_id == entity_id,
                AuditLog.action.in_((AuditAction.create, AuditAction.update)),
            )
            .order_by(AuditLog.changed_at.desc(), AuditLog.id.desc())
            .limit(_SCAN)
        )
        entries = [e for e in result.scalars().all() if self._touches(e, attribute)]
        truncated = len(entries) > limit
        entries = entries[:limit]

        old_values = [_typed(column_type, (e.old_values or {}).get(attribute)) for e in entries]
        new_values = [_typed(column_type, (e.new_values or {}).get(attribute)) for e in entries]
        labels = await self._link_labels(column_type, [*old_values, *new_values])
        items = [
            CellHistoryItem(
                id=e.id,
                at=e.changed_at if isinstance(e.changed_at, datetime) else None,
                action=e.action.value,
                user_id=e.user_id,
                user_name=e.user.username if e.user is not None else None,
                old=old_values[i],
                new=new_values[i],
                old_label=(labels.get(old_values[i]) if column_type in _LINK_TYPES else None),
                new_label=(labels.get(new_values[i]) if column_type in _LINK_TYPES else None),
            )
            for i, e in enumerate(entries)
        ]
        return CellHistory(**base, supported=True, items=items, truncated=truncated)

    @staticmethod
    def _touches(entry: AuditLog, attribute: str) -> bool:
        if entry.action == AuditAction.create:
            return attribute in (entry.new_values or {})
        return attribute in (entry.old_values or {}) or attribute in (entry.new_values or {})

    async def _link_labels(self, column_type: str, values: list[Any]) -> dict[Any, str]:
        """Названия клиентов, сделок и пользователей вместо номеров; удалённая запись — «(удалён)»."""
        ids = {v for v in values if isinstance(v, int)}
        if column_type not in _LINK_TYPES or not ids:
            return {}
        model, label = {
            "client": (ClientModel, ClientModel.name),
            "deal": (DealModel, DealModel.title),
            "user": (UserModel, UserModel.username),
        }[column_type]
        found = {
            row[0]: row[1]
            for row in (await self.session.execute(select(model.id, label).where(model.id.in_(ids)))).all()
        }
        return {i: found.get(i, "(удалён)") for i in ids}
