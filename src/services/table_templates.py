# src/services/table_templates.py
"""Встроенные шаблоны своих таблиц. Свои шаблоны — таблицы с флагом `is_template`."""

from typing import Any

BUILTIN_TEMPLATES: dict[str, dict[str, Any]] = {
    "calls": {
        "name": "Обзвон",
        "description": "Кому звонили, что предложили и чем закончилось",
        "columns": [
            {"name": "ЛС", "data_type": "text", "is_required": True},
            {"name": "Абонент", "data_type": "text"},
            {"name": "Телефон", "data_type": "phone"},
            {"name": "Предложение", "data_type": "text"},
            {"name": "Результат", "data_type": "select", "options": ["Согласен", "Отказ", "Перезвонить"]},
            {"name": "Дата", "data_type": "date"},
        ],
    },
    "payments": {
        "name": "Учёт оплат",
        "description": "Счета, суммы и сроки оплаты",
        "columns": [
            {"name": "Клиент", "data_type": "client"},
            {"name": "Счёт", "data_type": "text"},
            {"name": "Сумма", "data_type": "money", "currency": "UAH", "min_value": 0},
            {"name": "Срок", "data_type": "date"},
            {"name": "Оплачено", "data_type": "boolean", "default_value": "false"},
        ],
    },
    "equipment": {
        "name": "Оборудование на руках",
        "description": "Кому что выдано и когда вернуть",
        "columns": [
            {"name": "Оборудование", "data_type": "text", "is_required": True},
            {"name": "Серийный номер", "data_type": "text", "is_unique": True},
            {"name": "Сотрудник", "data_type": "user"},
            {"name": "Выдано", "data_type": "date"},
            {"name": "Вернуть до", "data_type": "date"},
            {"name": "Примечание", "data_type": "long_text"},
        ],
    },
}
