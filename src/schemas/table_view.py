# src/schemas/table_view.py
"""Схемы сохранённых видов таблиц (Smart Tables, этап 8)."""

from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.schemas.tables import FilterSpec, TableSort

ViewVisibility = Literal["private", "shared"]

MAX_VIEW_COLUMNS = 60  # с запасом над колонками источника: реестр плюс 30 своих полей двух сущностей
MAX_VIEW_SORTS = 3  # как MAX_SORTS запроса таблицы


def _name(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("Название вида не может быть пустым")
    return v


def _unique_keys(keys: list[str]) -> list[str]:
    """Ключи колонок без повторов, порядок сохраняется."""
    return list(dict.fromkeys(keys))


Aggregate = Literal["sum", "avg", "min", "max", "count"]


class ViewGroupLevel(BaseModel):
    key: str = Field(..., min_length=1, max_length=64)
    bucket: Optional[Literal["day", "month", "year"]] = None


class ViewLayout(BaseModel):
    """Как вид выглядит. Порядок и скрытие колонок задаёт `columns`."""

    model_config = ConfigDict(extra="forbid")

    widths: dict[str, Annotated[int, Field(ge=60, le=800)]] = Field(default_factory=dict, max_length=MAX_VIEW_COLUMNS)
    freeze: bool = False
    aggregate: Aggregate = "sum"
    column_aggregates: dict[str, Aggregate] = Field(default_factory=dict, max_length=MAX_VIEW_COLUMNS)
    mode: Literal["table", "groups"] = "table"
    group_by: list[ViewGroupLevel] = Field(default_factory=list, max_length=3)
    group_fn: Aggregate = "sum"


class TableViewDefault(BaseModel):
    source: str = Field(..., min_length=1, max_length=64)
    key: Optional[str] = Field(None, max_length=64, description="null — без стартового вида")


class TableViewCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    source: str = Field(..., min_length=1, max_length=64, description="clients | deals | deal_items | uct_<id>")
    visibility: ViewVisibility = Field(
        "private", description="private — только автор; shared — вся компания (admin, manager)"
    )
    columns: list[str] = Field(
        default_factory=list,
        max_length=MAX_VIEW_COLUMNS,
        description="Ключи колонок в порядке показа; пусто — по умолчанию",
    )
    filters: FilterSpec = Field(default_factory=list)
    sort: list[TableSort] = Field(default_factory=list, max_length=MAX_VIEW_SORTS)
    layout: Optional[ViewLayout] = None

    @field_validator("name")
    @classmethod
    def _n(cls, v):
        return _name(v)

    @field_validator("columns")
    @classmethod
    def _c(cls, v):
        if any(not k.strip() or len(k) > 64 for k in v):
            raise ValueError("Ключ колонки — от 1 до 64 символов")
        return _unique_keys(v)


class TableViewUpdate(BaseModel):
    """PATCH: меняются только переданные поля. Источник вида не меняется."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    visibility: Optional[ViewVisibility] = None
    columns: Optional[list[str]] = Field(default=None, max_length=MAX_VIEW_COLUMNS)
    filters: Optional[FilterSpec] = None
    sort: Optional[list[TableSort]] = Field(default=None, max_length=MAX_VIEW_SORTS)
    layout: Optional[ViewLayout] = None  # null убирает оформление из вида

    @field_validator("name")
    @classmethod
    def _n(cls, v):
        if v is None:
            raise ValueError("Название нельзя очистить")
        return _name(v)

    @field_validator("visibility", "columns", "filters", "sort")
    @classmethod
    def _not_null(cls, v):
        if v is None:
            raise ValueError("Поле нельзя очистить (для пустого набора передайте [])")
        return v

    @field_validator("columns")
    @classmethod
    def _c(cls, v):
        if any(not k.strip() or len(k) > 64 for k in v):
            raise ValueError("Ключ колонки — от 1 до 64 символов")
        return _unique_keys(v)


class TableViewSchema(BaseModel):
    """Вид таблицы. `key` — устойчивый идентификатор для интерфейса: `view:<id>` у сохранённого вида и `builtin:<slug>`
    у готового (готовые виды нельзя менять и удалять, `id` у них нет)."""

    key: str
    id: Optional[int] = None
    builtin: bool = False
    name: str
    source: str
    visibility: ViewVisibility
    owner_id: Optional[int] = None
    can_edit: bool = Field(False, description="Может ли текущий пользователь менять и удалять вид")
    columns: list[str]
    filters: FilterSpec
    sort: list[TableSort]
    layout: Optional[ViewLayout] = None
    is_default: bool = Field(default=False, description="Стартовый вид текущего пользователя")
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
