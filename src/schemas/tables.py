# src/schemas/tables.py
"""Схемы Smart Tables (Этап 1): метаданные колонок и запрос строк.

Таблица — это живой запрос к данным CRM, а не копия. Колонки, фильтры и сортировка берутся только
из реестра (src/services/table_registry.py): произвольный SQL и неизвестные поля не принимаются.
"""

from datetime import datetime
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FilterOp = Literal[
    "eq", "ne", "contains", "starts_with", "ends_with", "gt", "gte", "lt", "lte", "between",
    "today", "this_week", "this_month", "in", "not_in", "is_null", "not_null",
]  # fmt: skip
ColumnType = Literal[
    "text", "number", "date", "datetime", "select", "multiselect", "user", "client", "deal", "boolean", "relation"
]


class TableFilter(BaseModel):
    """Одно условие: колонка, операция, значение (для is_null / not_null значение не нужно)."""

    field: str = Field(..., min_length=1, max_length=64)
    op: FilterOp
    value: Any = None


class TableFilterGroup(BaseModel):
    """Группа условий: `and` — выполняются все, `or` — любое. Внутри условия и вложенные группы.

    Лимиты (вложенность, число условий) проверяет TableQueryService."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["and", "or"]
    items: list[Union["TableFilterGroup", TableFilter]] = Field(default_factory=list, max_length=20)


# Фильтр целиком: дерево или прежний плоский список (читается как «И»)
FilterSpec = Union[list[TableFilter], TableFilterGroup]


class TableSort(BaseModel):
    field: str = Field(..., min_length=1, max_length=64)
    direction: Literal["asc", "desc"] = "asc"


class SourceSchema(BaseModel):
    folder: Optional[str] = None
    key: str
    label: str


class ColumnSchema(BaseModel):
    key: str
    label: str
    type: ColumnType
    # Можно ли править ячейку (используется на этапе правки; сервер всё равно проверяет права сам)
    editable: bool = False
    # Правка только для admin и manager (процессные поля сделки, ответственный)
    manager_only: bool = False
    # Колонка из другой сущности (клиент в таблице сделок) или расчётная: правка не меняет «эту» запись
    linked: bool = False
    filterable: bool = True
    sortable: bool = True
    ops: list[FilterOp] = Field(default_factory=list, description="Допустимые операции фильтра")
    options: Optional[list[str]] = Field(default=None, description="Допустимые значения для select")
    formula: Optional[str] = Field(None, description="Колонка вычисляется по этой формуле")
    description: Optional[str] = None
    required: bool = False
    format: Optional[str] = Field(None, description="long_text, money, percent, email, phone, url")
    currency: Optional[str] = None
    relation_table_id: Optional[int] = Field(None, description="У связи: id целевой своей таблицы")
    groupable: bool = Field(False, description="По колонке можно строить сводку (`/report`)")


class MeasureSchema(BaseModel):
    """Денежная сумма источника, которую сводка считает отдельно по валютам."""

    key: str = Field(description="Колонка с суммой (например, amount)")
    label: str
    currency_key: str = Field(description="Колонка с валютой")


class TableMetaSchema(BaseModel):
    source: str
    label: str
    columns: list[ColumnSchema]
    default_columns: list[str]
    measure: Optional[MeasureSchema] = Field(
        default=None, description="Денежная сумма для итогов сводки; нет — только количество"
    )


class TableRowsSchema(BaseModel):
    """Строки таблицы. В каждой строке кроме запрошенных колонок есть служебные:
    `_id` — id записи, `_version` — её updated_at (токен защиты от одновременной правки, этап 4)."""

    source: str
    columns: list[str]
    items: list[dict[str, Any]]
    total: int
    page: int
    size: int
    pages: int
    fills: dict[str, dict[str, str]] = Field(
        default_factory=dict,
        description='Заливка ячеек страницы: `{"<_id строки>": {"<ключ колонки>": "yellow"}}`; ячеек без заливки нет',
    )


class CellUpdate(BaseModel):
    """Правка одной ячейки. `value` — новое значение в том виде, как оно приходит из таблицы (число, строка, true/false,
    дата «ГГГГ-ММ-ДД»); `null` очищает необязательное поле. `version` — `_version` строки из последнего ответа таблицы:
    если строку с тех пор меняли, будет 409. Без `version` правка применяется как есть (побеждает последняя запись)."""

    field: str = Field(..., min_length=1, max_length=64, description="Ключ колонки из /meta")
    value: Any = None
    version: Optional[str] = Field(default=None, max_length=64)


class CellUpdateResult(BaseModel):
    source: str
    id: int = Field(description="id строки (`_id`)")
    field: str
    version: str = Field(description="Новая версия строки (`_version`) — используйте её в следующей правке")
    row: dict[str, Any] = Field(
        description="Обновлённая строка: `_id`, `_version`, изменённая колонка и колонки-подписи (например, owner_name)"
    )
    warnings: list[str] = Field(default_factory=list)


class ReportTotal(BaseModel):
    """Сумма в одной валюте. `count` — сколько строк с указанной суммой в неё вошло."""

    currency: str
    sum: float
    count: int


class ReportGroup(BaseModel):
    key: Any = Field(None, description="Идентификатор группы (id менеджера, значение списка); null — «не указан»")
    label: Optional[str] = Field(None, description="Подпись группы; null — «не указан»")
    count: int = Field(description="Строк в группе")
    totals: list[ReportTotal] = Field(default_factory=list, description="Суммы отдельно по валютам, по алфавиту")


class TableReportSchema(BaseModel):
    """Сводка: строки источника по условиям `filters`, сгруппированные по колонке `group_by`.
    Суммы в разных валютах не складываются: у каждой группы и у итога они идут отдельно по каждой валюте."""

    source: str
    group_by: str
    group_label: str
    measure: Optional[MeasureSchema] = None
    groups: list[ReportGroup]
    total: ReportGroup
    total_groups: int = Field(description="Всего групп; в `groups` не больше 200 (`truncated`)")
    truncated: bool = False


# ── итоги, заливка ─────────────────────────────────────────────────────────────
FILL_COLORS = (
    "yellow",
    "green",
    "blue",
    "red",
    "orange",
    "purple",
    "gray",
)  # белый список: произвольный CSS не принимаем
MAX_FILL_CELLS = 5000  # ячеек за один запрос заливки


class TotalsAgg(BaseModel):
    """Итоги одной колонки по всем строкам, подходящим под условия (не только по странице). `count` — строк, где
    значение заполнено; у пустой колонки `sum`, `avg`, `min`, `max` — null."""

    count: int
    sum: Optional[float] = None
    avg: Optional[float] = None
    min: Optional[float] = None
    max: Optional[float] = None


class CurrencyTotals(TotalsAgg):
    currency: Optional[str] = Field(None, description="Валюта; null — у строк валюта не указана")


class TableTotalsSchema(BaseModel):
    """Итоги числовых колонок. Деньги разных валют не складываются: у колонки суммы (`measure` источника) итоги идут
    отдельно по каждой валюте (`currencies`), у остальных числовых колонок — общие (`columns`)."""

    source: str
    rows: int = Field(description="Всего строк по условиям")
    columns: dict[str, TotalsAgg] = Field(default_factory=dict)
    currencies: dict[str, list[CurrencyTotals]] = Field(default_factory=dict)


class FillCell(BaseModel):
    row_id: int = Field(..., description="id строки (`_id`)")
    field: str = Field(..., min_length=1, max_length=64, description="Ключ колонки из /meta")
    color: Optional[Literal["yellow", "green", "blue", "red", "orange", "purple", "gray"]] = Field(
        None, description="Цвет заливки; null снимает заливку"
    )


class FillRequest(BaseModel):
    cells: list[FillCell] = Field(..., min_length=1, max_length=MAX_FILL_CELLS)

    @model_validator(mode="after")
    def _unique_cells(self):
        seen = set()
        for cell in self.cells:
            key = (cell.row_id, cell.field)
            if key in seen:
                raise ValueError(f"Ячейка {cell.row_id}:{cell.field} указана дважды")
            seen.add(key)
        return self


class FillResult(BaseModel):
    source: str
    cells: int = Field(description="Сколько ячеек обработано")


MAX_PASTE_ROWS = 500  # строк за одну вставку
MAX_PASTE_COLUMNS = 60  # колонок в строке вставки (как колонок источника с запасом)
MAX_PASTE_CELLS = 5000  # ячеек за одну вставку


class PasteRow(BaseModel):
    """Одна строка вставки: новые значения нескольких колонок строки `row_id`."""

    row_id: int = Field(..., description="id строки (`_id` из ответа таблицы)")
    version: Optional[str] = Field(
        default=None,
        max_length=64,
        description="`_version` строки из последнего ответа таблицы; расхождение — конфликт",
    )
    values: dict[str, Any] = Field(
        ..., min_length=1, max_length=MAX_PASTE_COLUMNS, description="Ключ колонки → новое значение (null очищает поле)"
    )


class PasteRequest(BaseModel):
    """Вставка диапазона: значения ячеек нескольких строк одной транзакцией. Все строки применяются или ни одной."""

    rows: list[PasteRow] = Field(..., min_length=1, max_length=MAX_PASTE_ROWS)
    dry_run: bool = Field(False, description="Только проверить: записать и откатить, отчёт тот же, что при вставке")

    @model_validator(mode="after")
    def _limits(self):
        ids = [r.row_id for r in self.rows]
        if len(set(ids)) != len(ids):
            raise ValueError("Строка не может повторяться во вставке")
        if sum(len(r.values) for r in self.rows) > MAX_PASTE_CELLS:
            raise ValueError(f"Не больше {MAX_PASTE_CELLS} ячеек за одну вставку")
        return self


PasteCode = Literal["invalid", "forbidden", "not_found", "conflict"]


class PasteError(BaseModel):
    row_id: int
    field: str = Field(description="Ключ колонки ячейки, к которой относится ошибка")
    code: PasteCode = Field(
        description="invalid — значение не подходит или колонка только для чтения; forbidden — нет прав; "
        "not_found — строки нет; conflict — строку уже изменили"
    )
    message: str


class PasteResult(BaseModel):
    """Итог вставки. Есть ошибки — не записано ничего (`applied: false`), даже если часть ячеек корректна."""

    source: str
    dry_run: bool
    valid: bool = Field(description="Ошибок нет: вставка пройдёт (или прошла)")
    applied: bool = Field(description="Записано в базу")
    rows: int
    cells: int
    errors: list[PasteError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CellHistoryItem(BaseModel):
    """Одно изменение ячейки. Значения — в том виде, как их отдаёт `/rows`; для связей (клиент, сделка,
    пользователь) есть названия `old_label` и `new_label`."""

    id: int
    at: Optional[datetime] = Field(None, description="Когда изменено")
    action: str = Field(..., description="create — ячейку заполнили впервые, update — изменили")
    user_id: Optional[int] = Field(None, description="Кто изменил; пусто — фоновая задача или бот")
    user_name: Optional[str] = None
    old: Any = None
    new: Any = None
    old_label: Optional[str] = None
    new_label: Optional[str] = None


class CellHistory(BaseModel):
    source: str
    row_id: int
    field: str
    label: str
    supported: bool = Field(
        ..., description="False — у этой колонки истории нет (значение вычисляется или собрано из полей)"
    )
    reason: Optional[str] = None
    items: list[CellHistoryItem] = Field(default_factory=list, description="От новых изменений к старым")
    truncated: bool = Field(False, description="Показаны не все изменения: есть более старые")


RuleColor = Literal["yellow", "green", "blue", "red", "orange", "purple", "gray"]


class TableRule(BaseModel):
    """Правило условного форматирования. Смысл `op` — в интерфейсе (conditional.js)."""

    id: str = Field(..., min_length=1, max_length=40)
    column: str = Field(..., min_length=1, max_length=64)
    op: Literal[
        "gt", "gte", "lt", "lte", "eq", "ne", "between", "contains", "empty", "notempty",
        "yes", "no", "overdue", "today", "within", "before", "after",
    ]  # fmt: skip
    value: Optional[Union[float, str]] = None
    value2: Optional[float] = None
    color: Optional[RuleColor] = None  # фон
    textColor: Optional[RuleColor] = None  # noqa: N815 — имя как в интерфейсе
    bold: bool = False
    target: Literal["cell", "row"] = "cell"

    @model_validator(mode="after")
    def _has_style(self):
        if not (self.color or self.textColor or self.bold):
            raise ValueError("У правила нет оформления: задайте фон, цвет текста или жирный шрифт")
        return self

    @field_validator("value")
    @classmethod
    def _short(cls, v):
        if isinstance(v, str) and len(v) > 100:
            raise ValueError("Значение правила не длиннее 100 символов")
        return v


class TableRules(BaseModel):
    rules: list[TableRule] = Field(default_factory=list, max_length=20)


class TableRulesResult(TableRules):
    source: str
    can_edit: bool


class GroupLevelSchema(BaseModel):
    spec: str
    key: str
    label: str
    bucket: Optional[str] = None


class GroupItem(BaseModel):
    key: Any = None
    label: Optional[str] = Field(None, description="null — значение не заполнено")
    count: int
    columns: dict[str, TotalsAgg] = Field(default_factory=dict)
    currencies: dict[str, list[CurrencyTotals]] = Field(default_factory=dict)


class TableGroupsSchema(BaseModel):
    """Группы одного уровня внутри `path`. `total` — по всем строкам этого уровня, а не только по странице групп."""

    source: str
    levels: list[GroupLevelSchema]
    items: list[GroupItem]
    total: GroupItem
    total_groups: int
    page: int
    pages: int
