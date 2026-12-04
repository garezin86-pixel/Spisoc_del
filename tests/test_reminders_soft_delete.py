# ruff: noqa: F811  (фикстуры session и mock_reminder_bot подставляются по имени аргумента)
# tests/test_reminders_soft_delete.py
"""Задачи из корзины не участвуют в напоминаниях и отчётах бота (повторный аудит: «удалённые задачи в напоминаниях»).

Было: запросы окна дедлайна и просрочки не фильтровали мягкое удаление, поэтому по удалённой задаче всё ещё уходили
напоминания «через 24 часа», «просрочено» и она попадала в еженедельный отчёт.
"""

from datetime import datetime, timedelta, timezone

import pytest

from src.models.task import TaskStatus
from src.repositories.task_repository import TaskRepository
from src.services.reminders.service import notify_overdue, remind_deadline_1h, remind_deadline_24h, send_weekly_report
from tests.test_reminders_service import (  # noqa: F401  (mock_reminder_bot — фикстура)
    make_active_user,
    make_settings,
    make_task_with_deadline,
    mock_reminder_bot,
)


async def _delete(session, task):
    task.soft_delete(session)
    await session.commit()


def _now():
    return datetime.now(timezone.utc)


@pytest.mark.asyncio
async def test_no_24h_reminder_for_deleted_task(session, mock_reminder_bot):
    user = await make_active_user(session)
    await make_settings(session, user.id)
    task = await make_task_with_deadline(session, user, _now() + timedelta(hours=24), title="Удалённая")
    await _delete(session, task)

    await remind_deadline_24h()

    mock_reminder_bot.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_no_1h_reminder_for_deleted_task(session, mock_reminder_bot):
    user = await make_active_user(session)
    await make_settings(session, user.id)
    task = await make_task_with_deadline(session, user, _now() + timedelta(hours=1), title="Удалённая")
    await _delete(session, task)

    await remind_deadline_1h()

    mock_reminder_bot.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_no_overdue_notice_for_deleted_task(session, mock_reminder_bot):
    user = await make_active_user(session)
    await make_settings(session, user.id)
    task = await make_task_with_deadline(session, user, _now() - timedelta(hours=2), title="Удалённая просрочка")
    await _delete(session, task)

    await notify_overdue()

    mock_reminder_bot.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_live_task_still_gets_reminders_next_to_a_deleted_one(session, mock_reminder_bot):
    """Фильтр не должен гасить напоминания по живым задачам того же пользователя."""
    user = await make_active_user(session)
    await make_settings(session, user.id)
    gone = await make_task_with_deadline(session, user, _now() - timedelta(hours=2), title="Удалённая просрочка")
    await make_task_with_deadline(session, user, _now() - timedelta(hours=3), title="Живая просрочка")
    await _delete(session, gone)

    await notify_overdue()

    mock_reminder_bot.send_message.assert_called_once()
    text = mock_reminder_bot.send_message.call_args.kwargs["text"]
    assert "Живая просрочка" in text and "Удалённая просрочка" not in text


@pytest.mark.asyncio
async def test_weekly_report_skips_deleted_tasks(session, mock_reminder_bot):
    user = await make_active_user(session)
    await make_settings(session, user.id, weekly_report_enabled=True)
    upcoming = await make_task_with_deadline(session, user, _now() + timedelta(days=2), title="Удалённая скоро")
    overdue = await make_task_with_deadline(session, user, _now() - timedelta(days=1), title="Удалённая давно")
    await make_task_with_deadline(session, user, _now() + timedelta(days=3), title="Живая скоро")
    await _delete(session, upcoming)
    await _delete(session, overdue)

    await send_weekly_report()

    mock_reminder_bot.send_message.assert_called_once()
    text = mock_reminder_bot.send_message.call_args.kwargs["text"]
    assert "Живая скоро" in text
    assert "Удалённая скоро" not in text and "Удалённая давно" not in text


@pytest.mark.asyncio
async def test_repository_queries_skip_deleted(session):
    user = await make_active_user(session)
    now = _now()
    soon = await make_task_with_deadline(session, user, now + timedelta(hours=5), title="скоро")
    late = await make_task_with_deadline(session, user, now - timedelta(hours=5), title="просрочена")
    gone_soon = await make_task_with_deadline(session, user, now + timedelta(hours=5), title="удалена скоро")
    gone_late = await make_task_with_deadline(session, user, now - timedelta(hours=5), title="удалена просрочена")
    finished = await make_task_with_deadline(session, user, now - timedelta(hours=5), TaskStatus.done, title="готова")
    await _delete(session, gone_soon)
    await _delete(session, gone_late)

    repo = TaskRepository(session)
    window = await repo.get_tasks_by_deadline_window(now, now + timedelta(days=1))
    assert [t.id for t in window] == [soon.id]
    overdue = await repo.get_overdue_tasks(now)
    assert [t.id for t in overdue] == [late.id]  # ни удалённая, ни готовая
    assert finished.id not in {t.id for t in overdue}
    assert {t.id for t in await repo.get_tasks_by_user(user.id)} == {soon.id, late.id, finished.id}
