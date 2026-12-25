# src/services/table_view_presets.py
"""Готовые виды таблиц (Smart Tables, этап 8): типовые отчёты, доступные сразу, без настройки.

Это не записи в базе, а код: их нельзя изменить или удалить, они одинаковы для всех компаний и всегда под рукой.
Чтобы подстроить готовый вид под себя, интерфейс открывает его и предлагает «Сохранить как…» (получится обычный вид).
Все ключи колонок и операции проверяются тестом по реестру таблиц, поэтому переименование колонки в реестре не оставит
здесь устаревший вид.
"""

from dataclasses import dataclass, field

ME = "$me"  # подставляется id пользователя, открывшего список видов


@dataclass(frozen=True)
class PresetView:
    slug: str
    name: str
    source: str
    columns: tuple[str, ...]
    filters: tuple[dict, ...] = ()
    sort: tuple[dict, ...] = field(default_factory=tuple)

    @property
    def key(self) -> str:
        return f"builtin:{self.slug}"


PRESETS: tuple[PresetView, ...] = (
    PresetView(
        slug="sales_by_manager",
        name="Продажи по менеджерам",
        source="deals",
        columns=("owner_name", "title", "client_name", "amount", "currency", "closed_at"),
        filters=({"field": "stage_kind", "op": "eq", "value": "won"},),
        sort=({"field": "owner_name", "direction": "asc"}, {"field": "closed_at", "direction": "desc"}),
    ),
    PresetView(
        slug="open_deals",
        name="Открытые сделки",
        source="deals",
        columns=("title", "client_name", "stage_name", "amount", "currency", "owner_name", "expected_close_date"),
        filters=({"field": "stage_kind", "op": "eq", "value": "open"},),
        sort=({"field": "expected_close_date", "direction": "asc"},),
    ),
    PresetView(
        slug="lost_deals",
        name="Отказы с причиной",
        source="deals",
        columns=("title", "client_name", "owner_name", "amount", "currency", "lost_reason", "closed_at"),
        filters=({"field": "stage_kind", "op": "eq", "value": "lost"},),
        sort=({"field": "closed_at", "direction": "desc"},),
    ),
    PresetView(
        slug="who_sold_what",
        name="Кто что кому продал",
        source="deal_items",
        columns=("owner_name", "client_name", "name", "price", "currency", "closed_at"),
        filters=({"field": "stage_kind", "op": "eq", "value": "won"},),
        sort=({"field": "owner_name", "direction": "asc"}, {"field": "client_name", "direction": "asc"}),
    ),
    PresetView(
        slug="my_tasks",
        name="Мои задачи",
        source="tasks",
        columns=("title", "status", "priority", "user_name", "project_name", "deadline"),
        filters=({"field": "user_id", "op": "eq", "value": ME}, {"field": "status", "op": "ne", "value": "Готово"}),
        sort=({"field": "deadline", "direction": "asc"},),
    ),
    PresetView(
        slug="overdue_tasks",
        name="Просроченные",
        source="tasks",
        columns=("title", "status", "priority", "user_name", "project_name", "deadline"),
        filters=({"field": "overdue", "op": "eq", "value": True},),
        sort=({"field": "deadline", "direction": "asc"},),
    ),
    PresetView(
        slug="tasks_by_project",
        name="Задачи по проектам",
        source="tasks",
        columns=("title", "status", "priority", "user_name", "project_name", "deadline"),
        filters=({"field": "status", "op": "ne", "value": "Готово"},),
        sort=({"field": "project_name", "direction": "asc"}, {"field": "deadline", "direction": "asc"}),
    ),
    PresetView(
        slug="tasks_by_user",
        name="Задачи по сотрудникам",
        source="tasks",
        columns=("title", "status", "priority", "user_name", "project_name", "deadline"),
        filters=({"field": "status", "op": "ne", "value": "Готово"},),
        sort=({"field": "user_name", "direction": "asc"}, {"field": "deadline", "direction": "asc"}),
    ),
)
