# src/services/table_rule_service.py
"""Общие правила условного форматирования: читают все, кто видит таблицу; меняют те же, кто вправе ставить заливку."""

import structlog
from fastapi import HTTPException
from sqlalchemy import select

from src.models.table_rule import TableRuleSetModel
from src.models.user import UserModel
from src.schemas.tables import TableRules, TableRulesResult
from src.services.table_fill_service import TableFillService

logger = structlog.get_logger()


class TableRuleService:
    def __init__(self, fill_service: TableFillService):
        self.permissions = fill_service
        self.query_service = fill_service.query_service
        self.session = fill_service.repo.session

    async def _stored(self, source: str) -> TableRuleSetModel | None:
        result = await self.session.execute(select(TableRuleSetModel).where(TableRuleSetModel.source == source))
        return result.scalar_one_or_none()

    async def get_rules(self, source_key: str, user: UserModel) -> TableRulesResult:
        source, columns = await self.query_service.resolve(source_key, user)  # 404: источник недоступен
        try:
            await self.permissions._require_permission(source.key, user)
            can_edit = True
        except HTTPException:
            can_edit = False
        stored = await self._stored(source.key)
        # правила удалённых колонок не показываем
        rules = [r for r in (stored.rules if stored else []) if r.get("column") in columns]
        return TableRulesResult.model_validate({"source": source.key, "can_edit": can_edit, "rules": rules})

    async def set_rules(self, source_key: str, data: TableRules, user: UserModel) -> TableRulesResult:
        source, columns = await self.query_service.resolve(source_key, user)
        await self.permissions._require_permission(source.key, user)
        unknown = [r.column for r in data.rules if r.column not in columns]
        if unknown:
            raise HTTPException(422, f"Неизвестная колонка «{unknown[0]}»")
        payload = [r.model_dump(exclude_none=True) for r in data.rules]
        stored = await self._stored(source.key)
        if stored is None:
            self.session.add(
                TableRuleSetModel(workspace_id=user.workspace_id, source=source.key, rules=payload, updated_by=user.id)
            )
        else:
            stored.rules, stored.updated_by = payload, user.id
        await self.session.commit()
        await logger.ainfo("table_rules_set", source=source.key, rules=len(payload))
        return TableRulesResult(source=source.key, can_edit=True, rules=data.rules)
