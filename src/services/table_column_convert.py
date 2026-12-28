# src/services/table_column_convert.py
"""Смена типа колонки: сначала отчёт, потом применение. Значения разбираются теми же правилами, что при импорте;
изменения пишутся по ячейкам через ORM, поэтому попадают в аудит и живое обновление."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

import structlog
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from src.models.user import UserModel
from src.models.user_custom_table import (
    CELL_VALUE_COLUMN_BY_TYPE,
    LINK_COLUMN_TYPES,
    UserCustomTableCellModel,
    UserCustomTableColumnModel,
    UserCustomTableRowModel,
)
from src.schemas.user_custom_table import (
    UNIQUE_COLUMN_TYPES,
    ColumnConvert,
    ColumnConvertExample,
    ColumnConvertReport,
    UserTableColumnCreate,
)
from src.services.column_rules import normalize, plain_number, value_error
from src.services.column_types import LENGTH_TYPES, NUMERIC_TYPES, OPTION_TYPES, unpack_multi
from src.services.table_formula import FormulaError, check_dependents, with_type
from src.services.user_custom_table_service import UserCustomTableService
from src.services.user_table_import_service import convert

logger = structlog.get_logger()

_FIXED = (*LINK_COLUMN_TYPES, "formula", "relation", "lookup")


def as_text(data_type: str, value: Any) -> str:
    """Хранимое значение → текст, который разбирается в новый тип."""
    if data_type == "multiselect":
        return ", ".join(unpack_multi(value))
    if isinstance(value, bool):
        return "да" if value else "нет"
    if isinstance(value, Decimal):
        return plain_number(value)
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return moment.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


class TableColumnConverter:
    def __init__(self, service: UserCustomTableService):
        self.service = service
        self.repo = service.repo

    async def convert(self, table_id: int, column_id: int, data: ColumnConvert, user: UserModel) -> ColumnConvertReport:
        table = await self.service._managed_table_or_error(table_id, user)
        column = await self.service._column_or_404(table.id, column_id)
        old_type, new_type = column.data_type, data.data_type
        if old_type in _FIXED or new_type in _FIXED:
            raise HTTPException(422, "Тип связей и формул не меняется")
        if old_type == new_type:
            raise HTTPException(422, "У колонки уже этот тип")
        siblings = await self.repo.list_columns(table.id)
        try:  # формулы, которые ссылаются на колонку, должны остаться рабочими и того же типа
            check_dependents(siblings, with_type(siblings, column.id, new_type))
        except FormulaError as exc:
            raise HTTPException(409, str(exc)) from None

        session = self.repo.session
        cell = UserCustomTableCellModel
        attr = CELL_VALUE_COLUMN_BY_TYPE[old_type]
        query = select(cell).where(cell.column_id == column.id, getattr(cell, attr).isnot(None)).order_by(cell.row_id)
        cells = list((await session.execute(query.with_for_update())).scalars().all())
        texts = [as_text(old_type, getattr(c, attr)) for c in cells]

        options = data.options
        if new_type in OPTION_TYPES and options is None:
            pieces = [p for t in texts for p in (t.split(",") if new_type == "multiselect" else [t])]
            options = list(dict.fromkeys(p.strip() for p in pieces if p.strip()))
        try:  # те же проверки типа, списка и валюты, что при создании колонки
            spec = UserTableColumnCreate(
                name=column.name,
                data_type=new_type,
                options=options,
                currency=data.currency,  # type: ignore[arg-type]
            )
        except ValidationError as exc:
            raise HTTPException(422, str(exc.errors()[0]["msg"]).removeprefix("Value error, ")) from None

        values: list[Any] = []
        examples: list[ColumnConvertExample] = []
        failed = 0
        for item, text in zip(cells, texts, strict=True):
            value, warning = convert(new_type, spec.options, text)
            values.append(value)
            if value is None or warning:
                failed += 1
                if len(examples) < 10:
                    examples.append(ColumnConvertExample(row_id=item.row_id, value=text[:100]))

        resets = self._plan_settings(column, spec, values)
        report = ColumnConvertReport(
            total=len(cells),
            converted=len(cells) - failed,
            failed=failed,
            examples=examples,
            resets=list(resets.values()),
            options=spec.options,
        )
        if column.is_required and any(v is None for v in values):
            raise HTTPException(409, "Колонка обязательная, а часть значений не преобразуется: исправьте их")
        if data.dry_run:
            return report
        if failed and not data.confirm_loss:
            raise HTTPException(409, f"Не преобразуются значения: {failed}. Подтвердите их очистку")

        self.repo.set_audit_user(user.id)
        new_attr = CELL_VALUE_COLUMN_BY_TYPE[new_type]
        for item, value in zip(cells, values, strict=True):
            setattr(item, attr, None)
            setattr(item, new_attr, value)
        row = UserCustomTableRowModel
        ids = [c.row_id for c in cells]
        if ids:
            now = datetime.now(timezone.utc)
            for found in (
                await session.execute(select(row).where(row.id.in_(ids), row.not_deleted_filter()))
            ).scalars():
                found.updated_at = now  # новая версия строки: открытые редакторы увидят конфликт
        for field in resets:
            setattr(column, field, "block" if field == "check_mode" else False if field == "is_unique" else None)
        column.data_type = new_type
        column.options = spec.options
        column.currency = spec.currency
        self.repo.add_event(
            table.id, user, "column_type", f"Тип колонки «{column.name}»: {old_type} → {new_type}, очищено: {failed}"
        )
        await self.repo.update_column(column)
        await logger.ainfo("user_table_column_converted", column_id=column.id, old=old_type, new=new_type)
        return report.model_copy(update={"applied": True})

    @staticmethod
    def _plan_settings(column: UserCustomTableColumnModel, spec: Any, values: list[Any]) -> dict[str, str]:
        """Какие настройки колонки несовместимы с новым типом или значениями: {поле: пояснение}."""
        resets: dict[str, str] = {}
        filled = [v for v in values if v is not None]
        if column.default_value is not None:
            resets["default_value"] = "значение по умолчанию"
        if column.is_unique and (
            spec.data_type not in UNIQUE_COLUMN_TYPES or len({normalize(v) for v in filled}) != len(filled)
        ):
            resets["is_unique"] = "запрет повторов"
        limits = [n for n in ("min_value", "max_value") if getattr(column, n) is not None]
        if limits and spec.data_type not in NUMERIC_TYPES:
            resets.update({n: "диапазон чисел" for n in limits})
        if column.max_length is not None and (
            spec.data_type not in LENGTH_TYPES or any(value_error(column, v) for v in filled if isinstance(v, str))
        ):
            resets["max_length"] = "максимальная длина"
        return resets
