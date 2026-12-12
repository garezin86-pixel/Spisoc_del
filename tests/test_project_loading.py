# tests/test_project_loading.py
"""Загрузка пользователя, проекта и тега не тянет за собой задачи (замеры C4: при 60 000 задач в проектах обычный
запрос занимал секунды, /api/tags — 38 с, /api/projects — 30 с). Плюс запросы, которыми заменили загрузку задач."""

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.models.project import ProjectModel
from src.models.tag import TagModel
from src.models.task import SpisokModel, TaskStatus
from src.models.user import UserModel
from src.repositories.project_repository import ProjectRepository
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


class _Statements:
    def __init__(self, engine):
        self.sql: list[str] = []
        self._sync = engine.sync_engine
        event.listen(self._sync, "before_cursor_execute", self._on)

    def _on(self, conn, cursor, statement, parameters, context, executemany):
        self.sql.append(statement)

    def stop(self):
        event.remove(self._sync, "before_cursor_execute", self._on)

    def touching_tasks(self) -> list[str]:
        return [s for s in self.sql if "FROM spisok_del" in s or "JOIN spisok_del" in s]


async def _project_with_tasks(session, owner, n, *, done=0, deleted=0, name="Проект"):
    project = ProjectModel(name=name, owner_id=owner.id)
    session.add(project)
    await session.commit()
    for i in range(n):
        status = TaskStatus.done if i < done else TaskStatus.todo
        session.add(
            SpisokModel(title=f"Задача {i}", author_id=owner.id, user_id=owner.id, project_id=project.id, status=status)
        )
    await session.commit()
    if deleted:
        rows = (await session.execute(select(SpisokModel).where(SpisokModel.project_id == project.id))).scalars().all()
        for task in rows[:deleted]:
            task.soft_delete(session)
        await session.commit()
    return project


async def test_loading_a_user_does_not_load_project_tasks(engine):
    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with maker() as s:
        owner = await make_user(s)
        await _project_with_tasks(s, owner, 25)
        owner_id = owner.id

    spy = _Statements(engine)
    try:
        async with maker() as s:
            user = await s.get(UserModel, owner_id)
            assert user is not None
    finally:
        spy.stop()

    assert spy.touching_tasks() == [], spy.touching_tasks()


async def test_loading_a_project_or_tags_does_not_load_tasks(engine):
    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with maker() as s:
        owner = await make_user(s)
        project = await _project_with_tasks(s, owner, 10)
        s.add(TagModel(name="тег"))
        await s.commit()
        project_id = project.id

    spy = _Statements(engine)
    try:
        async with maker() as s:
            await ProjectRepository(s).get_by_id(project_id)
            await s.execute(select(TagModel))
    finally:
        spy.stop()

    assert spy.touching_tasks() == [], spy.touching_tasks()


async def test_task_counts_are_aggregated_and_skip_deleted(session):
    owner = await make_user(session)
    big = await _project_with_tasks(session, owner, 6, done=2, deleted=1, name="Большой")
    small = await _project_with_tasks(session, owner, 1, done=1, name="Маленький")
    empty = await _project_with_tasks(session, owner, 0, name="Пустой")

    counts = await ProjectRepository(session).task_counts([big.id, small.id, empty.id])

    assert counts[small.id] == (1, 1)
    # удалена первая из шести, то есть одна из двух выполненных: осталось 5 задач, 1 выполнена
    assert counts[big.id] == (5, 1)
    assert empty.id not in counts  # проект без задач — нет строки; вызывающий берёт (0, 0)
    assert await ProjectRepository(session).task_counts([]) == {}


async def test_recent_tasks_and_assigned_executor(session):
    owner = await make_user(session)
    executor = await make_user(session)
    project = await _project_with_tasks(session, owner, 12, deleted=1)
    session.add(SpisokModel(title="Исполнителю", author_id=owner.id, user_id=executor.id, project_id=project.id))
    await session.commit()
    repo = ProjectRepository(session)

    recent = await repo.recent_tasks(project.id, limit=10)

    assert len(recent) == 10
    assert recent[0].title == "Исполнителю"  # новые первыми
    assert all(t.deleted_at is None for t in recent)
    assert await repo.has_task_assigned(project.id, executor.id) is True
    assert await repo.has_task_assigned(project.id, owner.id + executor.id + 999) is False
