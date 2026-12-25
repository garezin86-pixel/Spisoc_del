# src/services/table_group_service.py
"""Группы одного уровня с количеством и агрегатами. Условия выборки и права — те же, что у строк таблицы."""

import math
from typing import Any

from sqlalchemy import func, select

from src.models.user import UserModel
from src.schemas.tables import (
    CurrencyTotals,
    FilterSpec,
    GroupItem,
    GroupLevelSchema,
    TableGroupsSchema,
    TotalsAgg,
)
from src.services.table_grouping import parse_levels, path_conditions
from src.services.table_query_service import (
    MAX_TOTALS_COLUMNS,
    TableQueryService,
    _json_value,
    agg,
    aggregates,
)

GROUPS_PAGE = 100


class TableGroupService:
    def __init__(self, query_service: TableQueryService):
        self.query = query_service
        self.repo = query_service.repo

    async def groups(
        self,
        source_key: str,
        user: UserModel,
        group_by: str,
        path: list[Any],
        columns: list[str] | None,
        filters: FilterSpec,
        search: str | None,
        page: int,
    ) -> TableGroupsSchema:
        service = self.query
        service._check_limits(filters, [])
        source, available = await service.resolve(source_key, user)
        selected = service._select_columns(source, available, columns)
        levels = parse_levels(available, group_by)
        conditions = service._conditions(source, available, user.workspace_id, filters)
        searched = service._search_condition(available, selected, search)
        if searched is not None:
            conditions.append(searched)
        conditions.extend(path_conditions(levels, path, service._coerce_scalar))
        level = levels[min(len(path), len(levels) - 1)]

        numeric = [c for c in selected if c.type == "number" and not c.integer][:MAX_TOTALS_COLUMNS]
        measure_key = source.measure.key if source.measure else None
        plain = [c for c in numeric if c.key != measure_key]
        money = bool(measure_key) and any(c.key == measure_key for c in numeric)

        inner_columns = [
            source.model.id.label("_id"),
            level.key_expr.label("_key"),
            level.column.expr.label("_label"),
            *[c.expr.label(c.key) for c in plain],
        ]
        rank = None if level.bucket else level.column.sort_expr  # порядок статусов задач — по ходу работы
        if rank is not None:
            inner_columns.append(rank.label("_rank"))
        if money:
            assert source.measure is not None
            inner_columns.append(available[source.measure.key].expr.label("_amount"))
            inner_columns.append(available[source.measure.currency_key].expr.label("_currency"))
        rows = source.joins(select(*inner_columns)).where(*conditions).subquery()

        parts: list[Any] = [func.count().label("_n")]
        for c in plain:
            parts.extend(e.label(f"{c.key}__{i}") for i, e in enumerate(aggregates(rows.c[c.key])))

        def item(row: Any, key: Any, label: str | None) -> GroupItem:
            return GroupItem(
                key=key,
                label=label,
                count=int(row["_n"]),
                columns={c.key: TotalsAgg(**agg([row[f"{c.key}__{i}"] for i in range(5)])) for c in plain},
            )

        total_row = (await self.repo.rows(select(*parts).select_from(rows)))[0]
        total = item(total_row, None, "Итого")

        # у дат подпись строится из ключа; у остальных подпись берётся из колонки и входит в группировку
        group_columns = [rows.c._key] if level.bucket else [rows.c._key, rows.c._label]
        order = [rows.c._key.asc().nulls_last()] if level.bucket else [rows.c._label.asc().nulls_last(), rows.c._key]
        if rank is not None:
            group_columns.append(rows.c._rank)
            order = [rows.c._rank.asc().nulls_last()]
        grouped = select(*group_columns, *parts).group_by(*group_columns)
        total_groups = await self.repo.count(select(func.count()).select_from(grouped.subquery()))
        found = await self.repo.rows(grouped.order_by(*order).offset((page - 1) * GROUPS_PAGE).limit(GROUPS_PAGE))
        items = []
        for row in found:
            key = _json_value(row["_key"])
            items.append(item(row, key, level.label(key, None if level.bucket else row["_label"])))

        if money:
            assert measure_key is not None
            await self._money(rows, measure_key, items, total)
        return TableGroupsSchema(
            source=source.key,
            levels=[
                GroupLevelSchema(spec=x.spec, key=x.column.key, label=x.column.label, bucket=x.bucket) for x in levels
            ],
            items=items,
            total=total,
            total_groups=total_groups,
            page=page,
            pages=math.ceil(total_groups / GROUPS_PAGE),
        )

    async def _money(self, rows: Any, measure_key: str, items: list[GroupItem], total: GroupItem) -> None:
        """Суммы — отдельно по каждой валюте: по группам страницы и по всему уровню."""
        by_key = {entry.key: entry for entry in items}
        for keys in (True, False):
            group = [rows.c._key, rows.c._currency] if keys else [rows.c._currency]
            query = select(*group, *aggregates(rows.c._amount)).group_by(*group).order_by(rows.c._currency)
            for row in await self.repo.rows(query):
                values = list(row.values())
                entry = by_key.get(_json_value(row["_key"])) if keys else total
                if entry is not None:
                    entry.currencies.setdefault(measure_key, []).append(
                        CurrencyTotals(currency=row["_currency"], **agg(values[-5:]))
                    )
