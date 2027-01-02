# src/services/table_query_service.py
"""Запросы Smart Tables (Этап 1, только чтение).

Сервис превращает описание таблицы (источник, колонки, фильтры, сортировка, страница) в SQL-запрос,
сверяясь с реестром. Всё, чего в реестре нет, — 422: произвольный SQL, чужие поля, недопустимая операция
или значение не того типа не доходят до базы.

Читать таблицы клиентов и сделок могут все пользователи компании — как и обычные списки CRM.
Самостоятельные таблицы пользователей (`uct_<id>`, этап 4.3) читает тот, кто их видит: общие — вся компания,
личные — владелец, admin и manager, с ограниченным доступом — они и участники (недоступная таблица — 404).
"""

import math
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Select, and_, func, or_, select

from src.models.user import UserModel
from src.repositories.table_repository import TableRepository
from src.schemas.tables import (
    ColumnSchema,
    CurrencyTotals,
    FilterSpec,
    MeasureSchema,
    ReportGroup,
    ReportTotal,
    SourceSchema,
    TableFilter,
    TableFilterGroup,
    TableMetaSchema,
    TableReportSchema,
    TableRowsSchema,
    TableSort,
    TableTotalsSchema,
    TotalsAgg,
)
from src.services.crm_export_service import MAX_EXPORT_ROWS
from src.services.crm_export_service import PAGE as EXPORT_PAGE
from src.services.table_filters import RELATIVE_OPS, day_start_utc, relative_range, structure_error, today_local
from src.services.table_grouping import parse_levels, path_conditions
from src.services.table_registry import (
    OPS_BY_TYPE,
    SOURCES,
    ColumnDef,
    SourceDef,
    custom_columns,
    parse_user_table_source_key,
    user_table_source,
)
from src.services.user_custom_table_service import can_manage_table, can_view_table

MAX_FILTERS = 20
MAX_SEARCH = 100  # символов в строке поиска
MAX_TOTALS_COLUMNS = 20  # числовых колонок в одном запросе итогов
MAX_SORTS = 3
MAX_IN_VALUES = 100
MAX_TEXT_VALUE = 200
MAX_REPORT_GROUPS = 200  # групп в ответе сводки; итог считается по всем
# С какого смещения (строк пропустить) страница читается в два шага: сначала id, потом значения (см. _page).
DEEP_PAGE_OFFSET = 100


def _like_pattern(text: str) -> str:
    """Экранирует % и _, чтобы они искались буквально."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _bad(detail: str) -> HTTPException:
    return HTTPException(422, detail)


def _json_value(value: Any) -> Any:
    """Значение ячейки в JSON: деньги числом (как во всём API, см. Money в schemas/deal.py), даты в ISO."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


class TableQueryService:
    def __init__(self, repo: TableRepository):
        self.repo = repo

    # ── описание ─────────────────────────────────────────────────────────────
    async def list_sources(self, current_user: UserModel) -> list[SourceSchema]:
        """Источники: клиенты, сделки, оборудование и самостоятельные таблицы, которые видит пользователь."""
        sources = [SourceSchema(key=s.key, label=s.label) for s in SOURCES.values()]
        member_access = await self.repo.user_table_member_access(current_user.id)
        for table in await self.repo.list_user_tables():
            if table.archived_at is None and can_view_table(table, current_user, member_access.get(table.id)):
                sources.append(SourceSchema(key=f"uct_{table.id}", label=table.name, folder=table.folder))
        return sources

    async def resolve(self, source_key: str, current_user: UserModel) -> tuple[SourceDef, dict[str, ColumnDef]]:
        """Источник и его колонки для пользователя (404, если источника нет или он недоступен)."""
        return await self._resolve(source_key, current_user)

    async def _resolve(self, source_key: str, current_user: UserModel) -> tuple[SourceDef, dict[str, ColumnDef]]:
        """Источник и его колонки. Самостоятельная таблица строится из её колонок; скрытая — 404."""
        table_id = parse_user_table_source_key(source_key)
        if table_id is not None:
            table = await self.repo.get_user_table(table_id)
            member_can_edit = (await self.repo.user_table_member_access(current_user.id)).get(table_id)
            if table is None or not can_view_table(table, current_user, member_can_edit):
                raise HTTPException(404, "Источник таблицы не найден")
            columns = await self.repo.list_user_columns(table_id)
            related = await self._related_columns(columns, current_user)
            own = (await self.repo.user_table_member_access(current_user.id)).get(table.id)
            manage = can_manage_table(table, current_user, own)
            source = user_table_source(table, columns, current_user.workspace_id, related, can_manage=manage)
            return source, {c.key: c for c in source.columns}
        static = SOURCES.get(source_key)
        if static is None:
            raise HTTPException(404, "Источник таблицы не найден")
        if static.for_user is not None:
            static = static.for_user(static, current_user)
        return static, await self._columns(static, current_user.workspace_id)

    async def _related_columns(self, columns: list[Any], current_user: UserModel) -> dict[int, list[Any]]:
        """Колонки целевых таблиц связей — только тех, что пользователь вправе видеть."""
        wanted = {int((c.config or {}).get("table_id", 0)) for c in columns if c.data_type == "relation"}
        if not wanted:
            return {}
        access = await self.repo.user_table_member_access(current_user.id)
        found: dict[int, list[Any]] = {}
        for target_id in wanted:
            table = await self.repo.get_user_table(target_id)
            if table is not None and can_view_table(table, current_user, access.get(target_id)):
                found[target_id] = await self.repo.list_user_columns(target_id)
        return found

    async def _columns(self, source: SourceDef, workspace_id: int) -> dict[str, ColumnDef]:
        """Все колонки источника: из реестра плюс свои поля компании (cf_<id>)."""
        columns = {c.key: c for c in source.columns}
        if source.custom_entities:
            fields = await self.repo.list_custom_fields([ce.entity_type for ce in source.custom_entities])
            for col in custom_columns(source, fields, workspace_id):
                columns[col.key] = col
        return columns

    async def meta(self, source_key: str, current_user: UserModel) -> TableMetaSchema:
        source, columns = await self._resolve(source_key, current_user)
        return TableMetaSchema(
            source=source.key,
            label=source.label,
            columns=[
                ColumnSchema(
                    key=c.key,
                    label=c.label,
                    type=c.type,  # type: ignore[arg-type]
                    editable=c.editable,
                    manager_only=c.manager_only,
                    linked=c.linked,
                    filterable=c.filterable,
                    sortable=c.sortable,
                    ops=list(OPS_BY_TYPE[c.type]) if c.filterable else [],  # type: ignore[arg-type]
                    options=list(c.options) if c.options else None,
                    groupable=c.groupable,
                    formula=c.formula,
                    description=c.description,
                    required=c.required,
                    format=c.format,
                    currency=c.currency,
                    relation_table_id=c.relation_table_id,
                )
                for c in columns.values()
            ],
            default_columns=list(source.default_columns),
            measure=self._measure_schema(source, columns),
        )

    @staticmethod
    def _measure_schema(source: SourceDef, columns: dict[str, ColumnDef]) -> MeasureSchema | None:
        if source.measure is None:
            return None
        return MeasureSchema(
            key=source.measure.key, label=columns[source.measure.key].label, currency_key=source.measure.currency_key
        )

    # ── проверка пользовательского ввода ─────────────────────────────────────
    @staticmethod
    def _coerce_scalar(col: ColumnDef, value: Any) -> Any:
        """Приводит значение фильтра к типу колонки или говорит 422."""
        if value is None:
            raise _bad(f"Для колонки «{col.key}» нужно значение")
        kind = col.type
        try:
            if kind == "boolean":
                if not isinstance(value, bool):
                    raise ValueError
                return value
            if isinstance(value, bool):  # True/False не годятся ни для чего, кроме boolean
                raise ValueError
            if kind in ("number", "user", "client", "deal"):
                if kind != "number" or col.integer:
                    if isinstance(value, float) and not value.is_integer():
                        raise ValueError
                    return int(value)
                number = Decimal(str(value))
                if not number.is_finite():
                    raise ValueError
                return number
            if kind == "date":
                text = str(value)
                if len(text) < 10:
                    raise ValueError
                return date.fromisoformat(text[:10])
            if kind == "datetime":
                parsed = datetime.fromisoformat(str(value))
                return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
            if kind == "select":
                text = str(value)
                if col.options is not None and text not in col.options:
                    raise _bad(f"Недопустимое значение «{text}» для колонки «{col.key}»")
                return text
            text = str(value)  # text
            if len(text) > MAX_TEXT_VALUE:
                raise ValueError
            return text
        except HTTPException:
            raise
        except (ValueError, TypeError, InvalidOperation):
            raise _bad(f"Некорректное значение для колонки «{col.key}»") from None

    def _condition(self, columns: dict[str, ColumnDef], flt: TableFilter) -> Any:
        col = columns.get(flt.field)
        if col is None:
            raise _bad(f"Неизвестная колонка «{flt.field}»")
        if not col.filterable:
            raise _bad(f"По колонке «{col.key}» нельзя фильтровать")
        if flt.op not in OPS_BY_TYPE[col.type]:
            raise _bad(f"Операция «{flt.op}» недопустима для колонки «{col.key}»")

        # «содержит» у связи ищет по названиям записей, «пусто» — по самим связям
        expr = col.sort_expr if col.type == "relation" and flt.op == "contains" else col.expr
        if flt.op == "is_null":
            return expr.is_(None)
        if flt.op == "not_null":
            return expr.is_not(None)
        if flt.op in ("in", "not_in"):
            if not isinstance(flt.value, list) or not flt.value:
                raise _bad(f"Для «{flt.op}» по колонке «{col.key}» нужен непустой список")
            if len(flt.value) > MAX_IN_VALUES:
                raise _bad(f"В списке «{flt.op}» не больше {MAX_IN_VALUES} значений")
            if col.type == "multiselect":  # «содержит любое из» / «не содержит ни одного»
                if any(v not in (col.options or ()) for v in flt.value):
                    raise _bad(f"Колонка «{col.key}»: значения нет в списке")
                found = or_(*[expr.contains(f"\n{v}\n", autoescape=True) for v in flt.value])
                return found if flt.op == "in" else (~found) | expr.is_(None)
            values = [self._coerce_scalar(col, v) for v in flt.value]
            if flt.op == "in":
                return expr.in_(values)
            return expr.not_in(values) | expr.is_(None)  # как «не равно»: пустые не теряются
        if flt.op in RELATIVE_OPS or flt.op == "between":
            return self._period(col, flt)

        value = self._coerce_scalar(col, flt.value)
        if flt.op == "eq":
            return expr == value
        if flt.op == "ne":
            return (expr != value) | expr.is_(None)  # «не равно» не должно терять пустые значения
        if flt.op in ("contains", "starts_with", "ends_with"):
            pattern = _like_pattern(str(value))  # «%текст%» с экранированными знаками подстановки
            if flt.op == "starts_with":
                pattern = pattern[1:]
            elif flt.op == "ends_with":
                pattern = pattern[:-1]
            return expr.ilike(pattern, escape="\\")
        if flt.op == "gt":
            return expr > value
        if flt.op == "gte":
            return expr >= value
        if flt.op == "lt":
            return expr < value
        return expr <= value  # lte

    def _period(self, col: ColumnDef, flt: TableFilter) -> Any:
        """«С — по» и относительные периоды: обе границы включительно."""
        if flt.op == "between":
            if not isinstance(flt.value, list) or len(flt.value) != 2:
                raise _bad(f"Для периода по колонке «{col.key}» нужны две даты: с и по")
            bounds = [self._coerce_scalar(col, v) for v in flt.value]
            first, last = [b.date() if isinstance(b, datetime) else b for b in bounds]
            if first > last:
                raise _bad(f"В периоде по колонке «{col.key}» начало позже конца")
        else:
            first, last = relative_range(flt.op, today_local())
        if col.type == "datetime":
            return and_(col.expr >= day_start_utc(first), col.expr < day_start_utc(last + timedelta(days=1)))
        return and_(col.expr >= first, col.expr <= last)

    def _filter_clauses(self, columns: dict[str, ColumnDef], spec: FilterSpec) -> list[Any]:
        """Плоский список — условия через «И»; дерево — одно составное условие в скобках."""
        if isinstance(spec, list):
            return [self._condition(columns, f) for f in spec]
        if not spec.items:
            return []
        parts: list[Any] = []
        for item in spec.items:
            if isinstance(item, TableFilterGroup):
                parts.extend(self._filter_clauses(columns, item))
            else:
                parts.append(self._condition(columns, item))
        return [and_(*parts) if spec.op == "and" else or_(*parts)]

    def _order(self, source: SourceDef, columns: dict[str, ColumnDef], sorts: list[TableSort]) -> list[Any]:
        order: list[Any] = []
        effective = sorts or [TableSort(field=key, direction=direction) for key, direction in source.default_sort]  # type: ignore[arg-type]
        for item in effective:
            col = columns.get(item.field)
            if col is None:
                raise _bad(f"Неизвестная колонка «{item.field}»")
            if not col.sortable:
                raise _bad(f"По колонке «{col.key}» нельзя сортировать")
            expr = (
                func.lower((col.sort_expr if col.sort_expr is not None else col.expr))
                if col.type == "text"
                else (col.sort_expr if col.sort_expr is not None else col.expr)
            )
            clause = expr.desc() if item.direction == "desc" else expr.asc()
            order.append(clause.nulls_last())
        # Стабильный порядок для постраничной выдачи
        if not any(item.field == "id" for item in effective):
            order.append(source.model.id.asc())
        return order

    @staticmethod
    def _select_columns(
        source: SourceDef, columns_by_key: dict[str, ColumnDef], requested: list[str] | None
    ) -> list[ColumnDef]:
        keys = list(dict.fromkeys(requested)) if requested else list(source.default_columns)
        columns: list[ColumnDef] = []
        for key in keys:
            col = columns_by_key.get(key)
            if col is None:
                raise _bad(f"Неизвестная колонка «{key}»")
            columns.append(col)
        # связь показывается названиями: они едут вместе с номерами, даже если их не просили
        for col in [c for c in columns if c.type == "relation"]:
            names = columns_by_key[f"{col.key}_name"]
            if names not in columns:
                columns.append(names)
        return columns

    # ── поиск ────────────────────────────────────────────────────────────────
    @staticmethod
    def _search_condition(available: dict[str, ColumnDef], selected: list[ColumnDef], search: str | None) -> Any | None:
        """Поиск «как Ctrl+F»: подстрока без учёта регистра в текстовых колонках, которые видит пользователь. Если среди
        показанных колонок текстовых нет, ищем по всем текстовым колонкам источника. Пустая строка — без условия."""
        text = (search or "").strip()
        if not text:
            return None
        if len(text) > MAX_SEARCH:
            raise _bad(f"В поиске не больше {MAX_SEARCH} символов")
        columns = [c for c in selected if c.type == "text" and c.filterable]
        if not columns:
            columns = [c for c in available.values() if c.type == "text" and c.filterable]
        if not columns:
            raise _bad("В этой таблице нет текстовых колонок для поиска")
        pattern = _like_pattern(text)
        return or_(*[c.expr.ilike(pattern, escape="\\") for c in columns])

    # ── запрос ───────────────────────────────────────────────────────────────
    @staticmethod
    def _check_limits(filters: FilterSpec, sorts: list[TableSort]) -> None:
        problem = structure_error(filters, MAX_FILTERS)
        if problem:
            raise _bad(problem)
        if len(sorts) > MAX_SORTS:
            raise _bad(f"Не больше {MAX_SORTS} ключей сортировки")

    def _conditions(
        self, source: SourceDef, available: dict[str, ColumnDef], workspace_id: int, filters: FilterSpec
    ) -> list[Any]:
        """Условия выборки: своя компания, живые записи источника и условия пользователя (проверенные по реестру)."""
        model = source.model
        return [
            model.workspace_id == workspace_id,
            model.not_deleted_filter(),
            *source.extra_conditions(),
            *self._filter_clauses(available, filters),
        ]

    async def query(
        self,
        source_key: str,
        current_user: UserModel,
        columns: list[str] | None,
        filters: FilterSpec,
        sorts: list[TableSort],
        page: int,
        size: int,
        search: str | None = None,
        group_by: str | None = None,
        group_path: list[Any] | None = None,
    ) -> TableRowsSchema:
        self._check_limits(filters, sorts)
        source, available = await self._resolve(source_key, current_user)
        selected = self._select_columns(source, available, columns)
        conditions = self._conditions(source, available, current_user.workspace_id, filters)
        searched = self._search_condition(available, selected, search)
        if searched is not None:
            conditions.append(searched)
        if group_by:  # строки одной группы
            levels = parse_levels(available, group_by)
            conditions.extend(path_conditions(levels, group_path or [], self._coerce_scalar))
        result = await self._page(source, available, selected, conditions, sorts, page, size)
        result.fills = await self._fills_for(source.key, selected, result.items)
        return result

    async def _fills_for(
        self, source_key: str, selected: list[ColumnDef], items: list[dict[str, Any]]
    ) -> dict[str, dict[str, str]]:
        """Заливка ячеек показанной страницы: только строки и колонки, которые есть в ответе."""
        keys = {c.key for c in selected}
        fills: dict[str, dict[str, str]] = {}
        for fill in await self.repo.get_fills(source_key, [item["_id"] for item in items]):
            if fill.column_key in keys:
                fills.setdefault(str(fill.row_id), {})[fill.column_key] = fill.color
        return fills

    # ── итоги ────────────────────────────────────────────────────────────────
    async def totals(
        self,
        source_key: str,
        current_user: UserModel,
        columns: list[str] | None,
        filters: FilterSpec,
        search: str | None = None,
    ) -> TableTotalsSchema:
        """Количество, сумма, среднее, минимум и максимум числовых колонок по ВСЕМ строкам, подходящим под условия.

        Считаются только вещественные числовые колонки из `columns` (идентификаторы — нет). Деньги разных валют не
        складываем: колонка суммы источника (`measure`) считается отдельно по каждой валюте."""
        self._check_limits(filters, [])
        source, available = await self._resolve(source_key, current_user)
        selected = self._select_columns(source, available, columns)
        conditions = self._conditions(source, available, current_user.workspace_id, filters)
        searched = self._search_condition(available, selected, search)
        if searched is not None:
            conditions.append(searched)

        numeric = [c for c in selected if c.type == "number" and not c.integer][:MAX_TOTALS_COLUMNS]
        total_rows = await self.repo.count(source.joins(select(func.count())).where(*conditions))
        measure_key = source.measure.key if source.measure else None
        currency_expr = available[source.measure.currency_key].expr if source.measure else None

        plain = [c for c in numeric if c.key != measure_key]
        by_column: dict[str, TotalsAgg] = {}
        if plain:
            parts: list[Any] = []
            for c in plain:
                parts.extend(aggregates(c.expr))
            row = (await self.repo.rows(source.joins(select(*parts)).where(*conditions)))[0]
            values = list(row.values())
            for i, c in enumerate(plain):
                by_column[c.key] = TotalsAgg(**agg(values[i * 5 : i * 5 + 5]))

        currencies: dict[str, list[CurrencyTotals]] = {}
        if measure_key and currency_expr is not None and any(c.key == measure_key for c in numeric):
            amount = available[measure_key].expr
            rows = await self.repo.rows(
                source.joins(select(currency_expr.label("_currency"), *aggregates(amount)))
                .where(*conditions)
                .group_by(currency_expr)
                .order_by(currency_expr.asc().nulls_last())
            )
            currencies[measure_key] = [
                CurrencyTotals(currency=r["_currency"], **agg(list(r.values())[1:6])) for r in rows
            ]
        return TableTotalsSchema(source=source.key, rows=total_rows, columns=by_column, currencies=currencies)

    async def _page(
        self,
        source: SourceDef,
        available: dict[str, ColumnDef],
        selected: list[ColumnDef],
        conditions: list[Any],
        sorts: list[TableSort],
        page: int,
        size: int,
    ) -> TableRowsSchema:
        model = source.model
        count_stmt: Select = source.joins(select(func.count())).where(*conditions)
        total = await self.repo.count(count_stmt)

        ordering = self._order(source, available, sorts)
        offset = (page - 1) * size

        def values_stmt() -> Select:
            return source.joins(
                select(
                    model.id.label("_id"),
                    model.updated_at.label("_version"),
                    *[c.expr.label(c.key) for c in selected],
                )
            )

        # Подзапросы значений в списке SELECT PostgreSQL считает и для строк, которые пропускает OFFSET: на странице
        # 1500 из 50 строк это 75 000 строк × число колонок. Поэтому на глубоких страницах сначала берём только id
        # страницы, а значения читаем уже для этих строк. Порядок задан полностью (в конце id), поэтому страница та же.
        page_ids: list[int] | None = None
        if offset >= DEEP_PAGE_OFFSET:
            id_rows = await self.repo.rows(
                source.joins(select(model.id.label("_id")))
                .where(*conditions)
                .order_by(*ordering)
                .offset(offset)
                .limit(size)
            )
            ids = [row["_id"] for row in id_rows]
            if len(set(ids)) == len(ids):  # дубли id бывают при соединении «один ко многим»: тогда читаем как раньше
                page_ids = ids

        if page_ids is None:
            rows = await self.repo.rows(values_stmt().where(*conditions).order_by(*ordering).offset(offset).limit(size))
        elif not page_ids:
            rows = []
        else:
            rows = await self.repo.rows(values_stmt().where(model.id.in_(page_ids)).order_by(*ordering))
        items = [
            {
                "_id": row["_id"],
                "_version": _json_value(row["_version"]),
                **{c.key: c.decode(row[c.key]) if c.decode else _json_value(row[c.key]) for c in selected},
            }
            for row in rows
        ]
        return TableRowsSchema(
            source=source.key,
            columns=[c.key for c in selected],
            items=items,
            total=total,
            page=page,
            size=size,
            pages=math.ceil(total / size) if size else 0,
        )

    async def validate_definition(
        self,
        source_key: str,
        current_user: UserModel,
        columns: list[str],
        filters: FilterSpec,
        sorts: list[TableSort],
    ) -> None:
        """Проверяет набор колонок, фильтров и сортировки по реестру, не читая данные (для сохранённых видов, этап 8):
        источник доступен пользователю (404), колонки, операции, значения и лимиты — как у `query` (422). Пустой список
        колонок — колонки источника по умолчанию."""
        self._check_limits(filters, sorts)
        source, available = await self._resolve(source_key, current_user)
        self._select_columns(source, available, columns or None)
        self._filter_clauses(available, filters)
        self._order(source, available, sorts)

    # ── сводка (этап 9) ──────────────────────────────────────────────────────
    async def report(
        self, source_key: str, current_user: UserModel, group_by: str, filters: FilterSpec
    ) -> TableReportSchema:
        """Строки источника по условиям, сгруппированные по колонке: количество и суммы отдельно по валютам.

        Группируем по id, а не по подписи (клиенты-тёзки — две строки). Группы — по алфавиту,
        «не указан» в конце; в ответе не больше MAX_REPORT_GROUPS групп, итог считается по всем."""
        self._check_limits(filters, [])
        source, available = await self._resolve(source_key, current_user)
        column = available.get(group_by)
        if column is None:
            raise _bad(f"Неизвестная колонка «{group_by}»")
        if not column.groupable:
            raise _bad(f"По колонке «{column.key}» нельзя строить сводку")
        conditions = self._conditions(source, available, current_user.workspace_id, filters)

        group_id = column.group_id if column.group_id is not None else column.expr
        measure = source.measure
        inner_columns = [source.model.id.label("_id"), group_id.label("_gid"), column.expr.label("_glabel")]
        if measure is not None:
            inner_columns += [
                available[measure.key].expr.label("_amount"),
                available[measure.currency_key].expr.label("_currency"),
            ]
        inner = source.joins(select(*inner_columns)).where(*conditions).subquery()

        outer_columns: list[Any] = [inner.c._gid, inner.c._glabel, func.count().label("n")]
        group_columns: list[Any] = [inner.c._gid, inner.c._glabel]
        if measure is not None:
            outer_columns += [
                inner.c._currency,
                func.count(inner.c._amount).label("n_amount"),
                func.sum(inner.c._amount).label("sum_amount"),
            ]
            group_columns.append(inner.c._currency)
        rows = await self.repo.rows(select(*outer_columns).group_by(*group_columns))

        # Накопители — простые структуры, а не pydantic-модели: групп может быть сотни тысяч (сводка по клиентам или
        # по названию сделки), а наружу уходит не больше MAX_REPORT_GROUPS. Раньше модель строилась для каждой группы,
        # и сводка по имени клиента на 100 000 клиентов занимала около 4 секунд (почти всё — создание объектов).
        groups: dict[Any, _GroupAcc] = {}
        total = _GroupAcc(key=None, label="Итого")
        for row in rows:
            key = _json_value(row["_gid"])
            group = groups.get(key)
            if group is None:
                group = groups[key] = _GroupAcc(key=key, label=_group_label(row["_glabel"]))
            group.count += int(row["n"])
            total.count += int(row["n"])
            if measure is not None and row["_currency"] is not None and row["n_amount"]:
                group.add(row["_currency"], row["sum_amount"], int(row["n_amount"]))
                total.add(row["_currency"], row["sum_amount"], int(row["n_amount"]))

        ordered = sorted(groups.values(), key=lambda g: (g.label is None, (g.label or "").casefold()))
        return TableReportSchema(
            source=source.key,
            group_by=column.key,
            group_label=column.label,
            measure=self._measure_schema(source, available),
            groups=[g.to_schema() for g in ordered[:MAX_REPORT_GROUPS]],
            total=total.to_schema(),
            total_groups=len(ordered),
            truncated=len(ordered) > MAX_REPORT_GROUPS,
        )

    # ── выгрузка (этап 9) ────────────────────────────────────────────────────
    async def export_rows(
        self,
        source_key: str,
        current_user: UserModel,
        columns: list[str] | None,
        filters: FilterSpec,
        sorts: list[TableSort],
        search: str | None = None,
    ) -> tuple[SourceDef, list[ColumnDef], list[dict[str, Any]]]:
        """Все строки по условиям (постранично по EXPORT_PAGE) вместе с описанием выгружаемых колонок.

        Больше MAX_EXPORT_ROWS строк — 409: молча обрезанная выгрузка хуже отказа, пусть человек сузит условия."""
        self._check_limits(filters, sorts)
        source, available = await self._resolve(source_key, current_user)
        selected = self._select_columns(source, available, columns)
        conditions = self._conditions(source, available, current_user.workspace_id, filters)
        searched = self._search_condition(available, selected, search)
        if searched is not None:
            conditions.append(searched)
        relations = {c.key for c in selected if c.type == "relation"}
        selected = [  # в файл идут названия связанных записей, а не их номера
            replace(available[f"{c.key}_name"], label=c.label) if c.key in relations else c
            for c in selected
            if not any(c.key == f"{key}_name" for key in relations)
        ]
        first = await self._page(source, available, selected, conditions, sorts, 1, EXPORT_PAGE)
        if first.total > MAX_EXPORT_ROWS:
            raise HTTPException(
                409, f"В выгрузке {first.total} строк, а можно не больше {MAX_EXPORT_ROWS}: добавьте условия фильтра"
            )
        items = list(first.items)
        for page in range(2, first.pages + 1):
            items.extend((await self._page(source, available, selected, conditions, sorts, page, EXPORT_PAGE)).items)
        return source, selected, items


def aggregates(expr: Any) -> list[Any]:
    return [func.count(expr), func.sum(expr), func.avg(expr), func.min(expr), func.max(expr)]


def agg(values: Any) -> dict[str, Any]:
    count, total, average, low, high = values
    number = lambda v: None if v is None else float(v)  # noqa: E731
    return {
        "count": int(count or 0),
        "sum": number(total),
        "avg": number(average),
        "min": number(low),
        "max": number(high),
    }


def _group_label(value: Any) -> str | None:
    """Подпись группы: пусто — None («не указан»), флажок — Да/Нет, остальное — как есть."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    return str(value)


_CENT = Decimal("0.01")


class _GroupAcc:
    """Накопитель одной группы сводки: количество и суммы по валютам. Деньги считаем Decimal, наружу — числом с
    двумя знаками, как Money в API; округление до копеек после каждого прибавления (как и раньше)."""

    __slots__ = ("key", "label", "count", "totals")

    def __init__(self, key: Any, label: str | None) -> None:
        self.key = key
        self.label = label
        self.count = 0
        self.totals: dict[str, list[Any]] = {}  # валюта -> [сумма Decimal, строк с суммой]

    def add(self, currency: str, amount: Any, count: int) -> None:
        value = Decimal(str(amount or 0))
        entry = self.totals.get(currency)
        if entry is None:
            self.totals[currency] = [value.quantize(_CENT), count]
        else:
            entry[0] = (entry[0] + value).quantize(_CENT)
            entry[1] += count

    def to_schema(self) -> ReportGroup:
        return ReportGroup(
            key=self.key,
            label=self.label,
            count=self.count,
            totals=[ReportTotal(currency=c, sum=float(s), count=n) for c, (s, n) in sorted(self.totals.items())],
        )
