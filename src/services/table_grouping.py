# src/services/table_grouping.py
"""Группировка строк таблицы (до 3 уровней): выражения групп и условия «строки этой группы».

Уровень задаётся как `колонка` или `колонка:day|month|year` (для дат). Группа определяется не подписью, а ключом
(id для связей, номер периода для дат), поэтому тёзки — разные группы. Даты со временем делятся на дни по Киеву."""

from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException
from sqlalchemy import DateTime, Integer, cast, extract
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import GenericFunction

MAX_GROUP_LEVELS = 3
BUCKETS = ("day", "month", "year")
DATE_TYPES = ("date", "datetime")
_ALWAYS_GROUPABLE = ("select", "boolean", *DATE_TYPES)


class _LocalTime(GenericFunction):
    """Время по Киеву. SQLite (только тесты и локальный запуск) не знает переходов на летнее время: там всегда +2."""

    name = "table_local_time"
    type = DateTime()
    inherit_cache = True


@compiles(_LocalTime)
def _local_time(element, compiler, **kw):
    return f"timezone('Europe/Kyiv', {compiler.process(element.clauses, **kw)})"


@compiles(_LocalTime, "sqlite")
def _local_time_sqlite(element, compiler, **kw):
    return f"datetime({compiler.process(element.clauses, **kw)}, '+2 hours')"


@dataclass(frozen=True)
class GroupLevel:
    column: Any  # ColumnDef
    bucket: str | None

    @property
    def spec(self) -> str:
        return f"{self.column.key}:{self.bucket}" if self.bucket else self.column.key

    @property
    def key_expr(self) -> Any:
        if self.bucket:
            value = _LocalTime(self.column.expr) if self.column.type == "datetime" else self.column.expr
            year, month, day = (cast(extract(part, value), Integer) for part in ("year", "month", "day"))
            if self.bucket == "year":
                return year
            if self.bucket == "month":
                return year * 100 + month
            return year * 10000 + month * 100 + day
        return self.column.group_id if self.column.group_id is not None else self.column.expr

    def label(self, key: Any, raw: Any) -> str | None:
        """Подпись группы; None — значение не заполнено."""
        if key is None:
            return None
        if self.bucket == "year":
            return str(key)
        if self.bucket == "month":
            return f"{key % 100:02d}.{key // 100}"
        if self.bucket == "day":
            return f"{key % 100:02d}.{key // 100 % 100:02d}.{key // 10000}"
        if isinstance(raw, bool):
            return "Да" if raw else "Нет"
        return None if raw is None else str(raw)


def can_group(column: Any) -> bool:
    return column.groupable or column.type in _ALWAYS_GROUPABLE


def parse_levels(columns: dict[str, Any], group_by: str) -> list[GroupLevel]:
    specs = [s.strip() for s in group_by.split(",") if s.strip()]
    if not 1 <= len(specs) <= MAX_GROUP_LEVELS:
        raise HTTPException(422, f"Группировка — по 1–{MAX_GROUP_LEVELS} колонкам")
    levels: list[GroupLevel] = []
    for spec in specs:
        key, _, bucket = spec.partition(":")
        column = columns.get(key)
        if column is None or not can_group(column):
            raise HTTPException(422, f"По колонке «{key}» нельзя группировать")
        if column.type in DATE_TYPES:
            bucket = bucket or "day"
            if bucket not in BUCKETS:
                raise HTTPException(422, "Период группировки дат: day, month или year")
        elif bucket:
            raise HTTPException(422, f"Период задаётся только для дат, а не для «{key}»")
        levels.append(GroupLevel(column, bucket or None))
    if len({level.column.key for level in levels}) != len(levels):
        raise HTTPException(422, "Колонки группировки не должны повторяться")
    return levels


def path_conditions(levels: list[GroupLevel], path: list[Any], coerce: Any) -> list[Any]:
    """Условия «строки внутри группы»: path — ключи групп от верхнего уровня; null — «не заполнено»."""
    if len(path) > len(levels):
        raise HTTPException(422, "Путь группы длиннее списка группировки")
    conditions = []
    for level, key in zip(levels, path):
        expr = level.key_expr
        if key is None:
            conditions.append(expr.is_(None))
            continue
        if level.bucket or level.column.group_id is not None:
            if not isinstance(key, int) or isinstance(key, bool):
                raise HTTPException(422, "Неверный ключ группы")
        else:
            key = coerce(level.column, key)
        conditions.append(expr == key)
    return conditions
