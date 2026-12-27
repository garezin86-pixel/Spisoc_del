# src/services/table_fill_service.py
"""Заливка ячеек Smart Tables: поставить или снять цвет у диапазона ячеек.

Заливка — оформление, а не данные, поэтому права проще, чем у правки значения: ставить её могут те, кто вправе править
строки источника. Таблицы CRM (клиенты, сделки, оборудование) — admin и manager; самостоятельные таблицы — владелец,
admin, manager и участники с правом правки (как `can_edit_table_rows`). Остальные читают заливку, но не меняют её (403).
"""

import structlog
from fastapi import HTTPException

from src.models.user import UserModel
from src.repositories.table_repository import TableRepository
from src.schemas.tables import FillRequest, FillResult
from src.services.table_query_service import TableQueryService
from src.services.table_registry import parse_user_table_source_key
from src.services.user_custom_table_service import _is_manager, can_edit_table_rows

logger = structlog.get_logger()


class TableFillService:
    def __init__(self, repo: TableRepository, query_service: TableQueryService):
        self.repo = repo
        self.query_service = query_service

    async def _require_permission(self, source_key: str, user: UserModel) -> None:
        table_id = parse_user_table_source_key(source_key)
        if table_id is None:
            if not _is_manager(user):
                raise HTTPException(403, "Заливку ячеек в таблицах CRM ставят admin и manager")
            return
        table = await self.repo.get_user_table(table_id)
        member_can_edit = (await self.repo.user_table_member_access(user.id)).get(table_id)
        if table is None or table.archived_at is not None or not can_edit_table_rows(table, user, member_can_edit):
            raise HTTPException(403, "Нет права менять эту таблицу")

    async def set_fills(self, source_key: str, data: FillRequest, user: UserModel) -> FillResult:
        source, columns = await self.query_service.resolve(source_key, user)  # 404: источника нет или он недоступен
        await self._require_permission(source_key, user)

        for cell in data.cells:
            if cell.field not in columns:
                raise HTTPException(422, f"Неизвестная колонка «{cell.field}»")

        row_ids = {cell.row_id for cell in data.cells}
        model = source.model
        from sqlalchemy import select  # локально: модуль не тянет SQLAlchemy наверх без нужды

        found = await self.repo.rows(
            select(model.id.label("_id")).where(
                model.workspace_id == user.workspace_id,
                model.not_deleted_filter(),
                *source.extra_conditions(),
                model.id.in_(row_ids),
            )
        )
        missing = row_ids - {row["_id"] for row in found}
        if missing:
            raise HTTPException(404, f"Строки не найдены: {', '.join(str(i) for i in sorted(missing)[:5])}")

        user_id = user.id
        await self.repo.apply_fills(source.key, [(c.row_id, c.field, c.color) for c in data.cells], user_id)
        await logger.ainfo("table_fill_set", source=source_key, cells=len(data.cells), user_id=user_id)
        return FillResult(source=source.key, cells=len(data.cells))
