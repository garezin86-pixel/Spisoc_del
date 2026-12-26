# src/services/column_rules.py
"""Проверка данных в своих таблицах: запрет повторов, диапазон чисел, поиск дубликатов.

Сравнение текста не различает регистр («Роутер» = «роутер»). Приводим в Python: lower() в SQLite не знает кириллицу."""

from decimal import Decimal
from typing import Any

from src.services.column_types import LENGTH_TYPES, NUMERIC_TYPES
from src.services.value_coercion import coerce_value


def normalize(value: Any) -> Any:
    return value.strip().lower() if isinstance(value, str) else value


def plain_number(value: Decimal) -> str:
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def range_error(min_value: Any, max_value: Any, value: Any) -> str | None:
    """Текст ошибки, если число вне диапазона колонки, иначе None."""
    if value is None:
        return None
    low = None if min_value is None else Decimal(str(min_value))
    high = None if max_value is None else Decimal(str(max_value))
    if (low is None or value >= low) and (high is None or value <= high):
        return None
    bounds = [
        f"от {plain_number(low)}" if low is not None else "",
        f"до {plain_number(high)}" if high is not None else "",
    ]
    return f"значение {plain_number(value)} вне диапазона ({' '.join(b for b in bounds if b)})"


def value_error(column: Any, value: Any) -> str | None:
    """Нарушение диапазона (number) или длины (text) для значения колонки, иначе None."""
    if value is None:
        return None
    if column.data_type in NUMERIC_TYPES:
        return range_error(column.min_value, column.max_value, value)
    if column.data_type in LENGTH_TYPES and column.max_length is not None and len(value) > column.max_length:
        return f"длиннее {column.max_length} символов"
    return None


def default_of(column: Any) -> Any:
    """Значение по умолчанию в типе колонки или None."""
    raw = column.default_value
    if raw is None:
        return None
    if column.data_type == "boolean":
        raw = {"true": True, "false": False}.get(raw.lower(), raw)
    return coerce_value(column.name, column.data_type, column.options, raw, "Колонка")
