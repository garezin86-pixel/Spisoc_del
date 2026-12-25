# src/services/table_filters.py
"""Дерево фильтров Smart Tables: обход, лимиты и границы относительных дат. Условия SQL строит TableQueryService."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Iterator
from zoneinfo import ZoneInfo

from src.schemas.tables import FilterSpec, TableFilter, TableFilterGroup

MAX_FILTER_DEPTH = 3  # корневая группа — первый уровень
LOCAL_TZ = ZoneInfo("Europe/Kyiv")  # как в боте и напоминаниях: «сегодня» — по Киеву
RELATIVE_OPS = ("today", "this_week", "this_month")


def iter_conditions(spec: FilterSpec) -> Iterator[TableFilter]:
    for item in spec if isinstance(spec, list) else spec.items:
        if isinstance(item, TableFilterGroup):
            yield from iter_conditions(item)
        else:
            yield item


def structure_error(spec: FilterSpec, max_conditions: int) -> str | None:
    """Слишком глубоко, слишком много или пустая вложенная группа — текст ошибки, иначе None."""

    def walk(group: TableFilterGroup, depth: int) -> str | None:
        if depth > MAX_FILTER_DEPTH:
            return f"Вложенность фильтра — не больше {MAX_FILTER_DEPTH} уровней"
        if depth > 1 and not group.items:
            return "Вложенная группа условий не может быть пустой"
        for item in group.items:
            if isinstance(item, TableFilterGroup):
                problem = walk(item, depth + 1)
                if problem:
                    return problem
        return None

    if isinstance(spec, TableFilterGroup):
        problem = walk(spec, 1)
        if problem:
            return problem
    if sum(1 for _ in iter_conditions(spec)) > max_conditions:
        return f"Не больше {max_conditions} условий фильтра"
    return None


def today_local() -> date:
    return datetime.now(LOCAL_TZ).date()


def relative_range(op: str, today: date) -> tuple[date, date]:
    """Первый и последний день периода включительно. Неделя начинается с понедельника."""
    if op == "today":
        return today, today
    if op == "this_week":
        start = today - timedelta(days=today.weekday())
        return start, start + timedelta(days=6)
    start = today.replace(day=1)
    following = (start + timedelta(days=32)).replace(day=1)
    return start, following - timedelta(days=1)


def day_start_utc(day: date) -> datetime:
    """Местная полночь в UTC: для колонок с датой и временем."""
    return datetime.combine(day, time.min, tzinfo=LOCAL_TZ).astimezone(timezone.utc)
