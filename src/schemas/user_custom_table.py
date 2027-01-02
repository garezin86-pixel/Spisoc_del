# src/schemas/user_custom_table.py
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from src.schemas.custom_field import _name, _options
from src.schemas.tables import FilterSpec
from src.services.column_types import (
    LENGTH_TYPES,
    MAX_LONG_TEXT_LENGTH,
    MAX_TEXT_LENGTH,
    NUMERIC_TYPES,
    OPTION_TYPES,
    TEXT_TYPES,
)

UserTableVisibilityName = Literal["private", "shared", "restricted"]
UserTableColumnTypeName = Literal[
    "text",
    "number",
    "date",
    "boolean",
    "select",
    "client",
    "deal",
    "user",
    "formula",
    "relation",
    "lookup",
    "long_text",
    "money",
    "percent",
    "datetime",
    "multiselect",
    "email",
    "phone",
    "url",
]

MAX_COLUMNS_PER_TABLE = 50

# Типы, для которых имеет смысл запрет повторов (у флажка два значения, у формулы своих значений нет)
UNIQUE_COLUMN_TYPES = (
    "text", "number", "date", "select", "client", "deal", "user",
    "money", "percent", "datetime", "email", "phone", "url",
)  # fmt: skip
_LIMIT = 10**14 - 1
Currency = Literal["UAH", "USD", "EUR"]


REQUIRED_COLUMN_TYPES = (
    *UNIQUE_COLUMN_TYPES,
    "long_text",
    "multiselect",
    "relation",
)  # у флажка пустое = «нет», формулу не вводят
DEFAULT_COLUMN_TYPES = ("select", "boolean", "date", *NUMERIC_TYPES, *TEXT_TYPES)


def check_column_rules(
    data_type: str,
    is_unique: bool,
    min_value: Any,
    max_value: Any,
    is_required: bool = False,
    default_value: Optional[str] = None,
    max_length: Optional[int] = None,
) -> None:
    """Сочетаются ли настройки проверки с типом колонки. ValueError с понятным текстом."""
    if is_unique and data_type not in UNIQUE_COLUMN_TYPES:
        raise ValueError("Запрет повторов недоступен для флажка и формулы")
    if (min_value is not None or max_value is not None) and data_type not in NUMERIC_TYPES:
        raise ValueError("Диапазон задаётся только для числовой колонки")
    if min_value is not None and max_value is not None and min_value > max_value:
        raise ValueError("Минимум больше максимума")
    if is_required and data_type not in REQUIRED_COLUMN_TYPES:
        raise ValueError("Обязательность недоступна для флажка и формулы")
    if default_value is not None and data_type not in DEFAULT_COLUMN_TYPES:
        raise ValueError("Значение по умолчанию недоступно для связей и формул")
    if default_value is not None and is_unique:
        raise ValueError("У колонки с запретом повторов не может быть значения по умолчанию")
    if max_length is not None:
        if data_type not in LENGTH_TYPES:
            raise ValueError("Длина задаётся только для текстовой колонки")
        limit = MAX_LONG_TEXT_LENGTH if data_type == "long_text" else MAX_TEXT_LENGTH
        if max_length > limit:
            raise ValueError(f"Длина не больше {limit}")


class RelationConfig(BaseModel):
    model_config = {"extra": "forbid"}

    table_id: int = Field(..., ge=1, description="Своя таблица, на записи которой ссылаемся")
    label_column_id: Optional[int] = Field(None, description="Текстовая колонка-название; по умолчанию первая")
    multiple: bool = False


class LookupConfig(BaseModel):
    model_config = {"extra": "forbid"}

    relation_column_id: int = Field(..., ge=1, description="Колонка-связь этой таблицы")
    function: Literal["value", "count", "sum", "avg", "min", "max"]
    target_column_id: Optional[int] = Field(None, description="Колонка целевой таблицы; для count не нужна")


class UserTableColumnCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    data_type: UserTableColumnTypeName = Field(
        ...,
        description="Тип нельзя изменить после создания. client, deal, user — связь с записью CRM или пользователем "
        "(одна связь на ячейку, значение — id)",
    )
    options: Optional[list[str]] = Field(None, description="Допустимые значения; только для типа select")
    formula: Optional[str] = Field(
        None,
        max_length=500,
        description="Только для типа formula: например `{Цена} * {Количество}`. Названия колонок — в фигурных скобках, "
        "можно ссылаться только на колонки типа number",
    )

    is_unique: bool = Field(False, description="Запретить повторяющиеся значения (без учёта регистра)")
    min_value: Optional[float] = Field(None, ge=-_LIMIT, le=_LIMIT, description="Только для number")
    max_value: Optional[float] = Field(None, ge=-_LIMIT, le=_LIMIT, description="Только для number")
    is_required: bool = False
    default_value: Optional[str] = Field(
        None, max_length=2000, description="Строкой: число, дата ГГГГ-ММ-ДД, значение списка, true/false"
    )
    description: Optional[str] = Field(None, max_length=500)
    max_length: Optional[int] = Field(None, ge=1, le=10000, description="Только для text и long_text")
    currency: Optional[Currency] = Field(None, description="Только для money; по умолчанию UAH")
    check_mode: Literal["block", "warn"] = "block"
    is_locked: bool = Field(False, description="Значения правят только управляющие таблицей")
    relation: Optional[RelationConfig] = None
    lookup: Optional[LookupConfig] = None

    @field_validator("default_value", "description")
    @classmethod
    def _blank(cls, v):
        return (v or "").strip() or None

    @field_validator("name")
    @classmethod
    def _n(cls, v):
        return _name(v)

    @model_validator(mode="after")
    def _check_options(self):
        if (self.data_type == "relation") != (self.relation is not None):
            raise ValueError("Настройки связи задаются только для колонки типа relation")
        if (self.data_type == "lookup") != (self.lookup is not None):
            raise ValueError("Настройки задаются только для колонки типа lookup")
        check_column_rules(
            self.data_type,
            self.is_unique,
            self.min_value,
            self.max_value,
            self.is_required,
            self.default_value,
            self.max_length,
        )
        if self.data_type in OPTION_TYPES:
            self.options = _options(self.options or [])
        elif self.options is not None:
            raise ValueError("Значения списка задаются только для типов select и multiselect")
        if self.data_type == "money":
            self.currency = self.currency or "UAH"
        elif self.currency is not None:
            raise ValueError("Валюта задаётся только для денежной колонки")
        if self.data_type == "formula":
            text = (self.formula or "").strip()
            if not text:
                raise ValueError("Для колонки-формулы нужна формула")
            self.formula = text
        elif self.formula is not None:
            raise ValueError("Формула задаётся только для типа formula")
        return self


class UserTableColumnUpdate(BaseModel):
    """PATCH: название, значения списка, порядок. Тип и ключ не меняются."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    options: Optional[list[str]] = None
    position: Optional[int] = Field(default=None, ge=0, le=1000)
    formula: Optional[str] = Field(default=None, max_length=500, description="Только у колонки типа formula")

    is_unique: Optional[bool] = None
    min_value: Optional[float] = Field(default=None, ge=-_LIMIT, le=_LIMIT)  # null убирает границу
    max_value: Optional[float] = Field(default=None, ge=-_LIMIT, le=_LIMIT)
    is_required: Optional[bool] = None
    default_value: Optional[str] = Field(default=None, max_length=2000)  # null или "" убирает
    description: Optional[str] = Field(default=None, max_length=500)
    max_length: Optional[int] = Field(default=None, ge=1, le=10000)
    currency: Optional[Currency] = None
    check_mode: Optional[Literal["block", "warn"]] = None
    is_locked: Optional[bool] = None

    @field_validator("default_value", "description")
    @classmethod
    def _blank(cls, v):
        return (v or "").strip() or None

    @field_validator("is_unique", "is_required", "check_mode", "currency", "is_locked")
    @classmethod
    def _u(cls, v):
        if v is None:
            raise ValueError("Значение нельзя очистить")
        return v

    @field_validator("formula")
    @classmethod
    def _f(cls, v):
        if v is None or not v.strip():
            raise ValueError("Формулу нельзя очистить")
        return v.strip()

    @field_validator("name")
    @classmethod
    def _n(cls, v):
        if v is None:
            raise ValueError("Название нельзя очистить")
        return _name(v)

    @field_validator("options")
    @classmethod
    def _o(cls, v):
        if v is None:
            raise ValueError("Значения списка нельзя очистить")
        return _options(v)

    @field_validator("position")
    @classmethod
    def _p(cls, v):
        if v is None:
            raise ValueError("Порядок нельзя очистить")
        return v


class UserTableColumnSchema(BaseModel):
    id: int
    key: str = Field(..., description="Стабильный ключ c<id>: не меняется при переименовании")
    name: str
    data_type: str
    options: Optional[list[str]] = None
    position: int = 0
    formula: Optional[str] = Field(
        None, description="Для типа formula: формула с названиями колонок, как её вводил пользователь"
    )
    is_unique: bool = False
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    is_required: bool = False
    default_value: Optional[str] = None
    description: Optional[str] = None
    config: Optional[dict[str, Any]] = None
    is_locked: bool = False
    currency: Optional[str] = None
    max_length: Optional[int] = None
    check_mode: str = "block"

    model_config = ConfigDict(from_attributes=True)


def _clean_optional_text(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    v = v.strip()
    return v or None


class UserTableCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = Field(None, max_length=500)
    icon: Optional[str] = Field(None, max_length=16, description="Эмодзи")
    visibility: UserTableVisibilityName = Field(
        "shared",
        description="private — владелец, admin, manager; shared — вся компания; "
        "restricted — плюс выбранные пользователи (участники)",
    )
    columns: list[UserTableColumnCreate] = Field(default_factory=list, max_length=MAX_COLUMNS_PER_TABLE)

    @field_validator("name")
    @classmethod
    def _n(cls, v):
        return _name(v)

    @field_validator("description", "icon")
    @classmethod
    def _t(cls, v):
        return _clean_optional_text(v)

    @model_validator(mode="after")
    def _unique_columns(self):
        seen: set[str] = set()
        for col in self.columns:
            key = col.name.casefold()
            if key in seen:
                raise ValueError(f"Колонка «{col.name}» повторяется")
            seen.add(key)
        return self


class UserTableUpdate(BaseModel):
    """PATCH: меняются только переданные поля. `owner_id` может менять только admin или manager."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)  # null или пустая строка очищает
    icon: Optional[str] = Field(default=None, max_length=16)  # null или пустая строка очищает
    visibility: Optional[UserTableVisibilityName] = None
    owner_id: Optional[int] = Field(default=None, ge=1)

    folder: Optional[str] = Field(default=None, max_length=80)  # null или "" — без папки
    is_template: Optional[bool] = None

    @field_validator("folder")
    @classmethod
    def _folder(cls, v):
        return " ".join((v or "").split()) or None

    @field_validator("is_template")
    @classmethod
    def _flag(cls, v):
        if v is None:
            raise ValueError("Значение нельзя очистить")
        return v

    @field_validator("name")
    @classmethod
    def _n(cls, v):
        if v is None:
            raise ValueError("Название нельзя очистить")
        return _name(v)

    @field_validator("description", "icon")
    @classmethod
    def _t(cls, v):
        return _clean_optional_text(v)

    @field_validator("visibility", "owner_id")
    @classmethod
    def _required(cls, v):
        if v is None:
            raise ValueError("Значение нельзя очистить")
        return v


class UserTableListItem(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    icon: Optional[str] = None
    visibility: str
    owner_id: Optional[int] = None
    columns_count: int = 0
    can_edit_rows: bool = Field(True, description="Может ли текущий пользователь менять строки")
    can_manage: bool = Field(False, description="Может ли менять структуру, настройки и участников")
    folder: Optional[str] = None
    is_template: bool = False
    archived: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class UserTableSchema(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    icon: Optional[str] = None
    visibility: str
    owner_id: Optional[int] = None
    can_edit_rows: bool = Field(True, description="Может ли текущий пользователь менять строки")
    can_manage: bool = Field(False, description="Может ли менять структуру, настройки и участников")
    columns: list[UserTableColumnSchema] = Field(default_factory=list)
    folder: Optional[str] = None
    is_template: bool = False
    archived: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class UserTableRowCreate(BaseModel):
    """Новая строка. `values` — значения по ключам колонок (`c<id>`); не переданные колонки остаются пустыми.
    Пустая строка (без значений) допустима."""

    values: dict[str, Any] = Field(default_factory=dict, max_length=MAX_COLUMNS_PER_TABLE)


class UserTableRowUpdate(BaseModel):
    """Правка строки: меняются только переданные колонки, `null` (или пустая строка) очищает значение.
    `version` — `updated_at` из последнего ответа: если строку с тех пор меняли, будет 409. Без `version` правка
    применяется как есть (побеждает последняя запись)."""

    values: dict[str, Any] = Field(default_factory=dict, max_length=MAX_COLUMNS_PER_TABLE)
    version: Optional[str] = Field(default=None, max_length=64)


class UserTableRowSchema(BaseModel):
    id: int
    values: dict[str, Any] = Field(description="Значения по ключам живых колонок (c<id>); пусто — null")
    created_by_id: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = Field(None, description="Версия строки: передавайте как `version` при правке")
    warnings: list[str] = Field(default_factory=list, description="Нарушения колонок в режиме «предупреждение»")


class UserTableRowsPage(BaseModel):
    items: list[UserTableRowSchema]
    total: int
    page: int
    size: int
    pages: int


MAX_TABLE_MEMBERS = 100


class UserTableMemberInput(BaseModel):
    user_id: int = Field(..., ge=1)
    can_edit: bool = Field(True, description="false — участник только читает таблицу")
    is_admin: bool = Field(False, description="Администратор таблицы: настройки, колонки, участники")


class UserTableMembersUpdate(BaseModel):
    """Полный список участников: те, кого нет в списке, теряют доступ."""

    members: list[UserTableMemberInput] = Field(default_factory=list, max_length=MAX_TABLE_MEMBERS)

    @model_validator(mode="after")
    def _unique_users(self):
        seen: set[int] = set()
        for member in self.members:
            if member.user_id in seen:
                raise ValueError(f"Пользователь {member.user_id} указан дважды")
            seen.add(member.user_id)
        return self


class UserTableMemberSchema(BaseModel):
    user_id: int
    username: Optional[str] = None
    can_edit: bool = True
    is_admin: bool = False


class UserTableGroupInput(BaseModel):
    group_id: int = Field(..., ge=1)
    can_edit: bool = True
    is_admin: bool = False


class UserTableGroupsUpdate(BaseModel):
    groups: list[UserTableGroupInput] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _unique(self):
        if len({g.group_id for g in self.groups}) != len(self.groups):
            raise ValueError("Группа указана дважды")
        return self


class UserTableGroupSchema(BaseModel):
    group_id: int
    name: str
    can_edit: bool
    is_admin: bool


class ColumnConvert(BaseModel):
    """Смена типа колонки. Сначала `dry_run: true` — отчёт без изменений."""

    data_type: str = Field(..., max_length=16)
    options: Optional[list[str]] = None
    currency: Optional[Currency] = None
    dry_run: bool = True
    confirm_loss: bool = Field(False, description="Согласие очистить значения, которые не преобразуются")


class ColumnConvertExample(BaseModel):
    row_id: int
    value: str


class ColumnConvertReport(BaseModel):
    total: int = Field(..., description="Заполненных значений")
    converted: int
    failed: int
    examples: list[ColumnConvertExample]
    resets: list[str] = Field(default_factory=list, description="Настройки колонки, которые будут сняты")
    options: Optional[list[str]] = None
    applied: bool = False


class DuplicateGroup(BaseModel):
    values: dict[str, Any] = Field(..., description="Значения выбранных колонок (как в первой строке группы)")
    labels: dict[str, str] = Field(default_factory=dict, description="Названия для колонок-связей")
    row_ids: list[int]


class DuplicatesReport(BaseModel):
    columns: list[str]
    groups: list[DuplicateGroup]
    total_groups: int
    total_rows: int = Field(..., description="Сколько строк входит во все группы")
    truncated: bool = False


class TableCopy(BaseModel):
    name: str = Field(..., max_length=100)
    with_data: bool = False

    @field_validator("name")
    @classmethod
    def _n(cls, v):
        return _name(v)


class TableFromTemplate(BaseModel):
    template: str = Field(..., max_length=40, description="`builtin:<имя>` или `table:<id>`")
    name: str = Field(..., max_length=100)
    visibility: Literal["private", "shared", "restricted"] = "private"

    @field_validator("name")
    @classmethod
    def _n(cls, v):
        return _name(v)


class TableFromSelection(BaseModel):
    """Таблица со ссылками на клиентов или сделки из текущей выборки CRM."""

    name: str = Field(..., max_length=100)
    source: Literal["clients", "deals"]
    visibility: Literal["private", "shared", "restricted"] = "private"
    filters: FilterSpec = Field(default_factory=list)
    search: Optional[str] = Field(None, max_length=100)
    columns: Optional[list[str]] = Field(None, max_length=50, description="Видимые колонки: по ним идёт поиск")

    @field_validator("name")
    @classmethod
    def _n(cls, v):
        return _name(v)


class TableTemplateItem(BaseModel):
    key: str
    name: str
    description: Optional[str] = None
    columns: list[str]


class TableEventSchema(BaseModel):
    id: int
    action: str
    summary: str
    username: Optional[str] = None
    created_at: datetime


class LinkedRecord(BaseModel):
    id: int
    label: str


class LinkGroup(BaseModel):
    column_name: str
    table_id: int
    table_name: str
    items: list[LinkedRecord]


class RowLinks(BaseModel):
    """Связи строки: куда ссылается она и кто ссылается на неё (только доступные пользователю таблицы)."""

    outgoing: list[LinkGroup]
    incoming: list[LinkGroup]


class RowComment(BaseModel):
    id: int
    author_id: Optional[int] = None
    author: Optional[str] = None
    text: str
    created_at: datetime
    can_delete: bool = False


class RowCommentCreate(BaseModel):
    text: str = Field(..., max_length=2000)

    @field_validator("text")
    @classmethod
    def _text(cls, v):
        if not v.strip():
            raise ValueError("Комментарий пуст")
        return v.strip()


class RowFile(BaseModel):
    id: int
    filename: str
    file_size: int
    uploader: Optional[str] = None
    created_at: datetime
    can_delete: bool = False


class RowDiscussion(BaseModel):
    can_write: bool
    comments: list[RowComment]
    files: list[RowFile]
