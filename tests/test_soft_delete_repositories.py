# tests/test_soft_delete_repositories.py
"""Выборки репозиториев не возвращают записи из корзины (инвентарь мягкого удаления, пункт B3 аудита)."""

from datetime import datetime, timedelta, timezone

import pytest

from src.models.comment import CommentModel
from src.models.task import SpisokModel, TaskStatus
from src.repositories.other_repositories import CommentRepository, NotificationRepository, StatsRepository
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


async def _task(session, author, *, status=TaskStatus.todo, deadline=None, deleted=False, title="Задача"):
    task = SpisokModel(title=title, author_id=author.id, user_id=author.id, status=status, deadline=deadline)
    session.add(task)
    await session.commit()
    if deleted:
        task.soft_delete(session)
        await session.commit()
    return task


async def test_admin_task_stats_skip_deleted(session):
    author = await make_user(session)
    await _task(session, author, status=TaskStatus.done)
    await _task(session, author, status=TaskStatus.todo)
    await _task(session, author, status=TaskStatus.done, deleted=True)
    await _task(session, author, status=TaskStatus.todo, deleted=True)

    row = await StatsRepository(session).get_tasks_stats()

    assert (row.total_tasks, row.done_tasks, row.pending_tasks) == (2, 1, 1)


async def test_notification_deadline_window_and_overdue_skip_deleted(session):
    author = await make_user(session)
    now = datetime.now(timezone.utc)
    soon = now + timedelta(hours=1)
    past = now - timedelta(hours=1)
    live_soon = await _task(session, author, deadline=soon, title="скоро")
    await _task(session, author, deadline=soon, deleted=True, title="скоро, но удалена")
    live_late = await _task(session, author, deadline=past, title="просрочена")
    await _task(session, author, deadline=past, deleted=True, title="просрочена, но удалена")
    repo = NotificationRepository(session)

    window = await repo.get_tasks_by_deadline_window(now, now + timedelta(hours=2))
    overdue = await repo.get_overdue_tasks(now)

    assert [t.id for t in window] == [live_soon.id]
    assert [t.id for t in overdue] == [live_late.id]


async def test_comment_lists_and_count_skip_deleted(session):
    author = await make_user(session)
    task = await _task(session, author)
    live = CommentModel(content="живой", task_id=task.id, user_id=author.id)
    gone = CommentModel(content="удалён", task_id=task.id, user_id=author.id)
    session.add_all([live, gone])
    await session.commit()
    gone.soft_delete(session)
    await session.commit()
    repo = CommentRepository(session)

    by_task = await repo.get_by_task(task.id)
    paged = await repo.get_by_task_offset_limit(await repo.select_query(task.id), 0, 50)
    total = await repo.get_total_tasks(await repo.select_query(task.id))
    count = await StatsRepository(session).get_comments_count()

    assert [c.id for c in by_task] == [live.id]
    assert [c.id for c in paged] == [live.id]
    assert total == 1
    assert count == 1


async def test_assignment_notification_does_not_load_deleted_task(session):
    author = await make_user(session)
    live = await _task(session, author, title="живая")
    gone = await _task(session, author, deleted=True, title="удалена")
    repo = NotificationRepository(session)

    assert (await repo.get_task_with_relations(live.id)).id == live.id
    assert await repo.get_task_with_relations(gone.id) is None
