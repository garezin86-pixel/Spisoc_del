# src/services/table_relations.py
"""SQL-выражения связей между своими таблицами: названия связанных записей и значения/итоги по ним.

Все подзапросы коррелируют со строкой источника, отсеивают удалённые строки целевой таблицы и свою компанию."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Date, Numeric, String, cast, func, literal, null, select, type_coerce
from sqlalchemy.orm import aliased

from src.models.user_custom_table import (
    CELL_VALUE_COLUMN_BY_TYPE,
    UserCustomTableCellModel,
    UserCustomTableColumnModel,
    UserCustomTableLinkModel,
    UserCustomTableRowModel,
)

LABEL_TYPES = ("text", "long_text", "email", "phone", "url", "select")
NUMBER_TYPES = ("number", "money", "percent")
FUNCTIONS = ("value", "count", "sum", "avg", "min", "max")
NO_ACCESS = "нет доступа"


def label_column(config: dict[str, Any], columns: Sequence[UserCustomTableColumnModel]) -> int | None:
    """Колонка-название целевой таблицы: выбранная или первая текстовая. None — подписью будет номер строки."""
    texts = [c.id for c in columns if c.data_type in LABEL_TYPES]
    wanted = config.get("label_column_id")
    if wanted in texts:
        return wanted
    return texts[0] if texts else None


def row_label(target: Any, label_cell: Any) -> Any:
    return func.coalesce(label_cell.value_text, literal("№ ", String).concat(cast(target.id, String)))


def _joined(column_id: int, workspace_id: int, value: Any, extra: tuple[Any, ...] | None = None) -> Any:
    """SELECT по живым связанным строкам колонки `column_id` текущей строки. `value(target, cell)` — что выбрать."""
    link = aliased(UserCustomTableLinkModel)
    target = aliased(UserCustomTableRowModel)
    cell = aliased(UserCustomTableCellModel)
    cell_column = extra[0] if extra else None
    query = (
        select(value(target, cell))
        .select_from(link)
        .join(target, target.id == link.target_row_id)
        .outerjoin(cell, (cell.row_id == target.id) & (cell.column_id == cell_column))
        .where(
            link.column_id == column_id,
            link.row_id == UserCustomTableRowModel.id,
            link.workspace_id == workspace_id,
            target.deleted_at.is_(None),
        )
    )
    return query.correlate(UserCustomTableRowModel).scalar_subquery()


def names_expr(column: UserCustomTableColumnModel, target_columns: Sequence[Any], workspace_id: int) -> Any:
    """Названия связанных записей через запятую; NULL — связей нет."""
    label_id = label_column(column.config or {}, target_columns)
    return _joined(
        column.id, workspace_id, lambda t, c: func.aggregate_strings(row_label(t, c), ", "), extra=(label_id,)
    )


def lookup_expr(
    lookup: UserCustomTableColumnModel,
    relation: UserCustomTableColumnModel | None,
    target_columns: Sequence[UserCustomTableColumnModel] | None,
    workspace_id: int,
) -> tuple[str, Any]:
    """(тип результата, выражение). Нет связи, колонки или доступа к целевой таблице — пустая колонка."""
    config = lookup.config or {}
    function = config.get("function")
    empty = ("number", cast(null(), Numeric))
    if relation is None or target_columns is None:
        return empty
    if function == "count":
        return "number", _joined(relation.id, workspace_id, lambda t, _c: func.count(t.id))
    source = next((c for c in target_columns if c.id == config.get("target_column_id")), None)
    if source is None:
        return empty
    stored = CELL_VALUE_COLUMN_BY_TYPE.get(source.data_type)
    if function == "value" and source.data_type in LABEL_TYPES:
        expr = _joined(
            relation.id, workspace_id, lambda _t, c: func.aggregate_strings(c.value_text, ", "), extra=(source.id,)
        )
        return "text", type_coerce(expr, String)
    if function == "value" and source.data_type == "date":
        expr = _joined(relation.id, workspace_id, lambda _t, c: func.min(c.value_date), extra=(source.id,))
        return "date", type_coerce(expr, Date)
    if source.data_type not in NUMBER_TYPES or stored is None:
        return empty
    aggregate = {"value": func.min, "sum": func.sum, "avg": func.avg, "min": func.min, "max": func.max}[str(function)]
    expr = _joined(relation.id, workspace_id, lambda _t, c: aggregate(c.value_number), extra=(source.id,))
    return "number", func.round(expr, 6, type_=Numeric)
