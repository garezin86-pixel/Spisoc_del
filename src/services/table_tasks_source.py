# src/services/table_tasks_source.py
"""Источник таблиц «Задачи». Колонки и правила видимости; запись идёт только через TaskService (TableCellService).

Видимость та же, что в остальном приложении: обычные задачи видит вся команда (как в списке задач), а задачи проекта —
только тот, кому виден проект (владелец, участник, исполнитель в проекте, admin и manager), а также автор и исполнитель
самой задачи."""

from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Boolean, String, and_, case, cast, false, func, or_, select, type_coerce
from sqlalchemy.orm import aliased

from src.models.checklist import TaskChecklistItemModel
from src.models.client import ClientModel
from src.models.enums import TaskPriority, TaskStatus
from src.models.group import GroupModel
from src.models.project import ProjectModel, project_member
from src.models.tag import TagModel, task_tags
from src.models.task import SpisokModel
from src.models.user import UserModel, UserRole

STATUS_LABELS = {
    TaskStatus.backlog: "Очередь",
    TaskStatus.todo: "Новые",
    TaskStatus.in_progress: "В работе",
    TaskStatus.review: "На проверке",
    TaskStatus.done: "Готово",
}
PRIORITY_LABELS = {
    TaskPriority.low: "Низкий",
    TaskPriority.medium: "Средний",
    TaskPriority.high: "Высокий",
    TaskPriority.critical: "Критический",
}
ENUM_BY_LABEL: dict[str, dict[str, Any]] = {
    "status": {label: value for value, label in STATUS_LABELS.items()},
    "priority": {label: value for value, label in PRIORITY_LABELS.items()},
}

_Assignee = aliased(UserModel)
_Author = aliased(UserModel)


def _labels(column: Any, labels: dict[Any, str]) -> Any:
    return case(*[(column == value, label) for value, label in labels.items()])


def _rank(column: Any, labels: dict[Any, str]) -> Any:
    """Порядок по ходу работы, а не по алфавиту подписей."""
    return case(*[(column == value, i) for i, value in enumerate(labels)])


def _checklist_progress() -> Any:
    item = TaskChecklistItemModel
    own = item.task_id == SpisokModel.id
    total = select(func.count(item.id)).where(own).correlate(SpisokModel).scalar_subquery()
    done = select(func.count(item.id)).where(own, item.is_done.is_(True)).correlate(SpisokModel).scalar_subquery()
    return case((total > 0, cast(done, String).concat("/").concat(cast(total, String))))


_TAGS = (
    select(func.aggregate_strings(TagModel.name, ", "))
    .select_from(task_tags)
    .join(TagModel, TagModel.id == task_tags.c.tag_id)
    .where(task_tags.c.task_id == SpisokModel.id)
    .correlate(SpisokModel)
    .scalar_subquery()
)


def joins(stmt: Any) -> Any:
    return (
        stmt.select_from(SpisokModel)
        .outerjoin(_Assignee, _Assignee.id == SpisokModel.user_id)
        .outerjoin(_Author, _Author.id == SpisokModel.author_id)
        .outerjoin(GroupModel, GroupModel.id == SpisokModel.group_id)
        .outerjoin(ProjectModel, ProjectModel.id == SpisokModel.project_id)
        # удалённый клиент не показывается, задача остаётся
        .outerjoin(ClientModel, and_(ClientModel.id == SpisokModel.client_id, ClientModel.not_deleted_filter()))
    )


def columns(column: Any, now: datetime) -> tuple[Any, ...]:
    overdue = case(
        (
            and_(SpisokModel.deadline.is_not(None), SpisokModel.deadline < now, SpisokModel.status != TaskStatus.done),
            True,
        ),
        else_=False,
    )
    return (
        column("id", "№", "number", SpisokModel.id, integer=True),
        column("title", "Задача", "text", SpisokModel.title, editable=True),
        column(
            "status",
            "Статус",
            "select",
            _labels(SpisokModel.status, STATUS_LABELS),
            editable=True,
            options=tuple(STATUS_LABELS.values()),
            groupable=True,
            sort_expr=_rank(SpisokModel.status, STATUS_LABELS),
        ),
        column(
            "priority",
            "Приоритет",
            "select",
            _labels(SpisokModel.priority, PRIORITY_LABELS),
            editable=True,
            options=tuple(PRIORITY_LABELS.values()),
            groupable=True,
            sort_expr=_rank(SpisokModel.priority, PRIORITY_LABELS),
        ),
        column(
            "user_id",
            "Исполнитель (id)",
            "user",
            SpisokModel.user_id,
            editable=True,
            companions=("user_name", "group_name"),
        ),
        column(
            "user_name",
            "Исполнитель",
            "text",
            _Assignee.username,
            linked=True,
            groupable=True,
            group_id=SpisokModel.user_id,
        ),
        column(
            "group_name", "Группа", "text", GroupModel.name, linked=True, groupable=True, group_id=SpisokModel.group_id
        ),
        column(
            "project_name",
            "Проект",
            "text",
            ProjectModel.name,
            linked=True,
            groupable=True,
            group_id=SpisokModel.project_id,
        ),
        column(
            "client_name",
            "Клиент",
            "text",
            ClientModel.name,
            linked=True,
            groupable=True,
            group_id=SpisokModel.client_id,
        ),
        column("deadline", "Срок", "datetime", SpisokModel.deadline, editable=True),
        column("overdue", "Просрочена", "boolean", type_coerce(overdue, Boolean)),
        column("tags", "Теги", "text", _TAGS, linked=True),
        column("checklist", "Чек-лист", "text", _checklist_progress(), linked=True),
        column("description", "Описание", "text", SpisokModel.description),
        column(
            "author_name",
            "Автор",
            "text",
            _Author.username,
            linked=True,
            groupable=True,
            group_id=SpisokModel.author_id,
        ),
        column("created_at", "Создана", "datetime", SpisokModel.created_at),
        column("updated_at", "Изменена", "datetime", SpisokModel.updated_at),
        column("completed_at", "Выполнена", "datetime", SpisokModel.completed_at),
    )


def visibility(user: UserModel) -> list[Any]:
    """Условия поверх компании и мягкого удаления: чужие проекты не видны."""
    if user.role in (UserRole.admin, UserRole.manager):
        return []
    own = aliased(SpisokModel)
    return [
        or_(
            SpisokModel.project_id.is_(None),
            SpisokModel.author_id == user.id,
            SpisokModel.user_id == user.id,
            SpisokModel.project_id.in_(select(ProjectModel.id).where(ProjectModel.owner_id == user.id)),
            SpisokModel.project_id.in_(select(project_member.c.project_id).where(project_member.c.user_id == user.id)),
            SpisokModel.project_id.in_(
                select(own.project_id).where(
                    own.user_id == user.id, own.project_id.is_not(None), own.deleted_at.is_(None)
                )
            ),
        )
    ]


def for_user(source: Any, user: UserModel, column: Any) -> Any:
    """Источник для конкретного пользователя: видимость и «просрочена» на текущий момент."""
    return replace(
        source,
        columns=columns(column, datetime.now(timezone.utc)),
        extra_conditions=lambda: visibility(user),
    )


# Пока источник не привязан к пользователю, он не отдаёт ничего: забытый вызов resolve() не раскроет чужие проекты
DENY_ALL = lambda: [false()]  # noqa: E731
