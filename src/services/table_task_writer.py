# src/services/table_task_writer.py
"""Правка задачи из таблицы. Всё идёт через TaskService (права, блокировки, повторения, аудит). События, вебхуки,
уведомления и сброс кэша выполняются только после коммита: пробный прогон вставки не должен никого уведомить."""

from functools import partial
from typing import Any

import structlog
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.enums import TaskStatus, WebhookEvent
from src.models.task import SpisokModel
from src.models.user import UserModel
from src.repositories.groups_repository import GroupRepository
from src.repositories.tag_repository import TagRepository
from src.repositories.task_repository import TaskRepository
from src.repositories.users_repository import UserRepository
from src.schemas.task import SpisokUpdate
from src.services import table_tasks_source
from src.services.notifications import notify_task_assigned
from src.services.row_version import require_current_version
from src.services.table_registry import ColumnDef
from src.services.task_service import TaskService
from src.services.webhook_dispatcher import dispatch_webhook_event
from src.services.ws_events import affected_users, emit_task_updated, task_payload
from src.utils.cache_manager import cache_manager

logger = structlog.get_logger()


class TableTaskWriter:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.service = TaskService(
            task_repo=TaskRepository(session),
            user_repo=UserRepository(session),
            group_repo=GroupRepository(session),
            tag_repo=TagRepository(session),
            session=session,
        )
        self.service.deferred = []
        self._changed: dict[int, bool] = {}  # id задачи → менялся ли статус

    async def _lock(self, row_id: int, user: UserModel) -> SpisokModel:
        """Видимая пользователю живая задача под блокировкой."""
        query = select(SpisokModel).where(
            SpisokModel.id == row_id, SpisokModel.not_deleted_filter(), *table_tasks_source.visibility(user)
        )
        task = (await self.session.execute(query.with_for_update(of=SpisokModel))).scalar_one_or_none()
        if task is None:
            raise HTTPException(404, "Задача не найдена")
        return task

    async def apply(self, row_id: int, column: ColumnDef, value: Any, version: str | None, user: UserModel) -> None:
        task = await self._lock(row_id, user)
        require_current_version(task.updated_at, version)
        self.session.info["audit_user_id"] = user.id
        key = column.key
        if key == "user_id":
            await self._reassign(task, column, value, user)
            return
        if value is None and key != "deadline":
            raise HTTPException(422, f"Колонка «{column.label}» не может быть пустой")
        labels = table_tasks_source.ENUM_BY_LABEL.get(key)
        if labels is not None:
            if value not in labels:
                raise HTTPException(422, f"Колонка «{column.label}»: выберите значение из списка")
            value = labels[value]
            if value == getattr(task, key):
                return
        elif key == "title" and value == task.title:
            return
        try:
            data = SpisokUpdate(**{key: value})
        except ValidationError as exc:
            message = str(exc.errors()[0].get("msg", "неверное значение")).removeprefix("Value error, ")
            raise HTTPException(422, f"Колонка «{column.label}»: {message}") from exc
        await self.service.update_task(row_id, data, user)
        self._changed[row_id] = self._changed.get(row_id, False) or key == "status"

    async def _reassign(self, task: SpisokModel, column: ColumnDef, value: Any, user: UserModel) -> None:
        if value is None:
            raise HTTPException(422, "Снять исполнителя из таблицы нельзя: выберите другого")
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise HTTPException(422, f"Колонка «{column.label}»: нужен номер пользователя")
        if value == task.user_id:
            return
        task_id = task.id
        await self.service.reassign_task(task_id, user, value, None)
        assert self.service.deferred is not None
        self.service.deferred.append(partial(self._assigned, task_id))
        self._changed.setdefault(task_id, False)

    @staticmethod
    async def _assigned(task_id: int) -> None:
        await notify_task_assigned(task_id)

    def discard(self) -> None:
        """Транзакция откатилась: ничего не отправлять."""
        self._changed.clear()
        self.service.deferred = []

    async def flush_effects(self) -> None:
        """После коммита. Сбой уведомления не отменяет уже сохранённую правку."""
        effects, self.service.deferred = self.service.deferred or [], []
        changed, self._changed = self._changed, {}
        if not changed and not effects:
            return
        try:
            await cache_manager.invalidate_tasks()
            for effect in effects:
                await effect()
            for task_id, status_changed in changed.items():
                task = await self.service.task_repo.get_by_id(task_id)
                if task is None:
                    continue
                await emit_task_updated(task)
                users, payload = affected_users(task), task_payload(task)
                dispatch_webhook_event(WebhookEvent.task_updated, users, payload)
                if status_changed:
                    dispatch_webhook_event(WebhookEvent.task_status_changed, users, payload)
                    if task.status == TaskStatus.done:
                        dispatch_webhook_event(WebhookEvent.task_done, users, payload)
        except Exception as exc:
            await logger.awarning("table_task_effects_failed", error=str(exc))
