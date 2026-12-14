# src/db/task_cache_invalidation.py
"""Сброс кэша списка задач при ЛЮБОМ изменении задач и того, что в списке показывается.

Раньше кэш `GET /tasks/filter` (120 с) сбрасывали только роутеры: `await cache_manager.invalidate_tasks()` после
своей операции. Изменения из Telegram-бота (кнопки «Выполнено», команды статуса, правка, удаление, корзина), из
ИИ-инструментов, админки и планировщика кэш не сбрасывали: отметка «готово» из бота оставалась невидимой в веб-списке
до двух минут, и это выглядело как откат статуса.

Один слушатель на классе Session (как dashboard_invalidation): после успешного коммита по записям, прошедшим flush,
определяем, затронуты ли данные списка, и поднимаем версию namespace tasks (см. utils/cache_manager.py). Повторный сброс
после явного вызова в роутере безвреден: это ещё один INCR.

Что считается изменением списка:
- любая запись задачи, пункта чек-листа, комментария, вложения, зависимости (их число, прогресс и блокировки видны
  в карточке);
- название или цвет тега, имя клиента, проекта, группы, пользователя (их имена и метки встроены в строки списка);
- состав групп и роль пользователя: от них зависит, какие задачи пользователь видит в списке.

Не покрыто: массовые UPDATE/DELETE через `session.execute(update(...))` не проходят через flush; для них кэш живёт до
конца TTL. Сброс — best-effort: ошибка Redis не влияет на коммит.
"""

import asyncio
from typing import Any

import structlog
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

logger = structlog.get_logger()

_PENDING_KEY = "_task_cache_pending"
_installed = False
_tasks: set[asyncio.Task] = set()
_rules_cache: dict[type, tuple[str, ...] | None] | None = None


def _rules() -> dict[type, tuple[str, ...] | None]:
    """Модель -> None (считается любое изменение) или поля, изменение которых видно в списке.

    Импорты ленивые из-за циклических зависимостей."""
    global _rules_cache
    if _rules_cache is None:
        from src.models.attachment_model import AttachmentModel
        from src.models.checklist import TaskChecklistItemModel
        from src.models.client import ClientModel
        from src.models.comment import CommentModel
        from src.models.group import GroupModel
        from src.models.project import ProjectModel
        from src.models.tag import TagModel
        from src.models.task import SpisokModel
        from src.models.task_dependency import TaskDependencyModel
        from src.models.user import UserModel

        _rules_cache = {
            SpisokModel: None,
            TaskChecklistItemModel: None,
            CommentModel: None,
            AttachmentModel: None,
            TaskDependencyModel: None,
            TagModel: ("name", "color"),
            ClientModel: ("name",),
            ProjectModel: ("name",),
            GroupModel: ("name", "users"),  # состав группы определяет, какие задачи видит участник
            UserModel: ("username", "login", "position", "avatar_storage_key", "avatar_storage_url", "role", "groups"),
        }
    return _rules_cache


def _touches_list(obj: Any, fields: tuple[str, ...] | None, *, changed_only: bool) -> bool:
    if fields is None or not changed_only:
        return True
    state = inspect(obj)
    return any(name in state.attrs and state.attrs[name].history.has_changes() for name in fields)


def _collect(session: Session, _flush_context) -> None:
    if session.info.get(_PENDING_KEY):
        return
    rules = _rules()
    candidates: list[tuple[Any, bool]] = [(o, False) for o in (*session.new, *session.deleted)]
    candidates += [(o, True) for o in session.dirty if session.is_modified(o)]
    for obj, changed_only in candidates:
        if type(obj) in rules and _touches_list(obj, rules[type(obj)], changed_only=changed_only):
            session.info[_PENDING_KEY] = True
            return


def _discard(session: Session, *_args) -> None:
    session.info.pop(_PENDING_KEY, None)


def _schedule(session: Session) -> None:
    if not session.info.pop(_PENDING_KEY, None):
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return  # синхронный контекст (скрипты, миграции): сбрасывать нечего
    task = loop.create_task(_invalidate())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _invalidate() -> None:
    from src.utils.cache_manager import cache_manager

    try:
        await cache_manager.invalidate_tasks()
    except Exception as exc:  # сброс кэша не критичен для коммита
        await logger.awarning("task_cache_invalidation_failed", error=str(exc))


async def wait_idle() -> None:
    """Дождаться отправленных сбросов (для тестов и корректного завершения)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)
        await asyncio.sleep(0)


def install_task_cache_invalidation() -> None:
    """Идемпотентно вешает слушатели на класс Session (как install_dashboard_invalidation)."""
    global _installed
    if _installed:
        return
    event.listen(Session, "after_flush", _collect)
    event.listen(Session, "after_commit", _schedule)
    event.listen(Session, "after_rollback", _discard)
    event.listen(Session, "after_soft_rollback", _discard)
    _installed = True
