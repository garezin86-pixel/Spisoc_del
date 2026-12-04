# tests/test_task_stats_soft_delete.py
"""Задачи из корзины не попадают в статистику пользователя и в его списки (аудит: пункт «статистика учитывает корзину»).

Было: показатели `/users/{id}/stats` (назначено, выполнено, создано, последние задачи) и списки задач в Telegram-боте
считали мягко удалённые задачи, поэтому цифры расходились с тем, что человек видит в списке задач.
"""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.models.task import SpisokModel, TaskStatus
from src.repositories.task_repository import TaskRepository
from tests.conftest import make_user


def _sessions(engine):
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def _task(session, author, assignee=None, status=TaskStatus.todo, deleted=False, title="Задача") -> SpisokModel:
    task = SpisokModel(title=title, author_id=author.id, user_id=assignee.id if assignee else None, status=status)
    session.add(task)
    await session.commit()
    if deleted:
        task.soft_delete(session)
        await session.commit()
    await session.refresh(task)
    return task


async def _stats(client, viewer_name: str, target_id: int) -> dict:
    login = await client.post("/auth/login", json={"username": viewer_name, "password": "pass123"})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    resp = await client.get(f"/users/{target_id}/stats", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_assigned_stats_and_recent_tasks_skip_deleted(client, engine):
    async with _sessions(engine)() as sess:
        viewer = await make_user(sess, username="stats_viewer1", password="pass123")
        worker = await make_user(sess, username="stats_worker1", password="pass123")
        alive_done = await _task(sess, viewer, worker, TaskStatus.done, title="живая готовая")
        alive_open = await _task(sess, viewer, worker, TaskStatus.todo, title="живая открытая")
        gone_done = await _task(sess, viewer, worker, TaskStatus.done, deleted=True, title="удалённая готовая")
        gone_open = await _task(sess, viewer, worker, TaskStatus.in_progress, deleted=True, title="удалённая в работе")

    stats = await _stats(client, "stats_viewer1", worker.id)
    assert (stats["total"], stats["done"], stats["pending"], stats["percent"]) == (2, 1, 1, 50)
    listed = {t["id"] for t in stats["tasks"]}
    assert listed == {alive_done.id, alive_open.id}
    assert not listed & {gone_done.id, gone_open.id}


@pytest.mark.asyncio
async def test_authored_stats_skip_deleted(client, engine):
    async with _sessions(engine)() as sess:
        await make_user(sess, username="stats_viewer2", password="pass123")  # тот, кто смотрит статистику
        author = await make_user(sess, username="stats_author2", password="pass123")
        other = await make_user(sess, username="stats_other2", password="pass123")
        await _task(sess, author, other, TaskStatus.done)
        await _task(sess, author, other, TaskStatus.todo)
        await _task(sess, author, other, TaskStatus.done, deleted=True)
        await _task(sess, author, other, TaskStatus.todo, deleted=True)

    stats = await _stats(client, "stats_viewer2", author.id)
    assert (stats["a_total"], stats["a_done"]) == (2, 1)


@pytest.mark.asyncio
async def test_restored_task_counts_again_and_empty_stats_are_zero(client, engine):
    async with _sessions(engine)() as sess:
        viewer = await make_user(sess, username="stats_viewer3", password="pass123")
        worker = await make_user(sess, username="stats_worker3", password="pass123")
        only = await _task(sess, viewer, worker, TaskStatus.done, deleted=True)

    gone = await _stats(client, "stats_viewer3", worker.id)
    assert (gone["total"], gone["done"], gone["percent"], gone["tasks"]) == (
        0,
        0,
        0,
        [],
    )  # в корзине всё: нулевая статистика

    async with _sessions(engine)() as sess:
        row = await sess.get(SpisokModel, only.id)
        assert row is not None
        row.deleted_at = None  # восстановление из корзины
        await sess.commit()
    back = await _stats(client, "stats_viewer3", worker.id)
    assert (back["total"], back["done"], back["percent"]) == (1, 1, 100)
    assert [t["id"] for t in back["tasks"]] == [only.id]


@pytest.mark.asyncio
async def test_recent_tasks_are_ten_active_ones_even_if_newest_are_deleted(client, engine):
    async with _sessions(engine)() as sess:
        viewer = await make_user(sess, username="stats_viewer4", password="pass123")
        worker = await make_user(sess, username="stats_worker4", password="pass123")
        active = [await _task(sess, viewer, worker, title=f"т{i}") for i in range(10)]
        for i in range(3):  # самые новые — в корзине: они не должны вытеснять живые из «последних»
            await _task(sess, viewer, worker, deleted=True, title=f"удалена {i}")

    stats = await _stats(client, "stats_viewer4", worker.id)
    assert stats["total"] == 10
    assert {t["id"] for t in stats["tasks"]} == {t.id for t in active}


@pytest.mark.asyncio
async def test_soft_delete_through_api_changes_stats(client, engine):
    """Сквозной случай: задача удаляется через API и пропадает из статистики, возвращается восстановлением."""
    async with _sessions(engine)() as sess:
        boss = await make_user(sess, username="stats_boss5", password="pass123", role="admin")
    login = await client.post("/auth/login", json={"username": "stats_boss5", "password": "pass123"})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    created = await client.post("/tasks", json={"title": "Сквозная", "user_id": boss.id}, headers=headers)
    assert created.status_code == 201, created.text
    task_id = created.json()["id"]
    await client.patch(f"/tasks/{task_id}/status", json={"status": "done"}, headers=headers)

    before = (await client.get(f"/users/{boss.id}/stats", headers=headers)).json()
    assert (before["total"], before["done"]) == (1, 1)
    assert (await client.delete(f"/tasks/{task_id}", headers=headers)).status_code == 200
    after = (await client.get(f"/users/{boss.id}/stats", headers=headers)).json()
    assert (after["total"], after["done"], after["a_total"], after["tasks"]) == (0, 0, 0, [])
    assert (await client.patch(f"/tasks/{task_id}/restore", headers=headers)).status_code == 200
    restored = (await client.get(f"/users/{boss.id}/stats", headers=headers)).json()
    assert (restored["total"], restored["done"]) == (1, 1)


@pytest.mark.asyncio
async def test_bot_task_lists_skip_deleted(engine):
    """Списки «мои задачи», «выполненные» и «активные» в боте тоже не показывают корзину."""
    async with _sessions(engine)() as sess:
        author = await make_user(sess, username="stats_author6", password="pass123")
        worker = await make_user(sess, username="stats_worker6", password="pass123")
        done = await _task(sess, author, worker, TaskStatus.done, title="готова")
        todo = await _task(sess, author, worker, TaskStatus.todo, title="открыта")
        await _task(sess, author, worker, TaskStatus.done, deleted=True, title="удалена готовая")
        await _task(sess, author, worker, TaskStatus.todo, deleted=True, title="удалена открытая")
        repo = TaskRepository(sess)

        everything = await repo.get_user_tasks(worker.id)
        assert {t.id for t in everything} == {done.id, todo.id}
        only_done = await repo.get_user_tasks_by_status(user_id=worker.id, status=TaskStatus.done)
        assert [t.id for t in only_done] == [done.id]
        active = await repo.get_user_tasks_by_status(user_id=worker.id, exclude_status=TaskStatus.done)
        assert [t.id for t in active] == [todo.id]
