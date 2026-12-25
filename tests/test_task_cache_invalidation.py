# tests/test_task_cache_invalidation.py
"""Кэш списка задач сбрасывается при ЛЮБОМ изменении задач, а не только в роутерах (разбор инцидента «Готово -> Новая»:
изменения из бота, ИИ, админки и планировщика кэш не сбрасывали, и веб-список показывал старый статус до 2 минут)."""

import httpx
import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from fastapi import FastAPI
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from fastapi_cache.decorator import cache
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.task_cache_invalidation import wait_idle
from src.models.checklist import TaskChecklistItemModel
from src.models.client import ClientModel
from src.models.comment import CommentModel
from src.models.tag import TagModel
from src.models.task import SpisokModel, TaskStatus
from src.utils.cache_keys import user_scoped_key_builder
from src.utils.cache_manager import cache_manager
from tests.conftest import make_user
from tests.test_task_dependencies import build_service

pytestmark = pytest.mark.asyncio


@pytest.fixture
def fake_redis():
    redis = FakeAsyncRedis(server=FakeServer(), decode_responses=False)
    cache_manager.testing = False
    cache_manager.redis = redis
    cache_manager._bypass_until.clear()
    return redis  # возврат прежнего состояния — autouse-фикстура в conftest


async def _version() -> str:
    await wait_idle()
    return await cache_manager.get_version("tasks")


async def _task(session, author, **kw):
    task = SpisokModel(title="Задача", author_id=author.id, user_id=author.id, status=TaskStatus.todo, **kw)
    session.add(task)
    await session.commit()
    return task


class TestWhatBumpsTheVersion:
    async def test_new_task_bumps(self, session, fake_redis):
        author = await make_user(session)
        before = await _version()
        await _task(session, author)
        assert await _version() != before

    async def test_status_change_through_service_without_router_bumps(self, session, fake_redis):
        """Так меняет статус Telegram-бот: сервис напрямую, роутера нет."""
        author = await make_user(session)
        task = await _task(session, author)
        before = await _version()

        await build_service(session).update_task_status(task.id, TaskStatus.done, author)

        assert await _version() != before

    async def test_checklist_and_comment_bump(self, session, fake_redis):
        author = await make_user(session)
        task = await _task(session, author)
        before = await _version()
        session.add(TaskChecklistItemModel(task_id=task.id, title="Пункт"))
        await session.commit()
        after_checklist = await _version()
        session.add(CommentModel(content="Привет", task_id=task.id, user_id=author.id))
        await session.commit()

        assert after_checklist != before
        assert await _version() != after_checklist

    async def test_soft_delete_bumps(self, session, fake_redis):
        author = await make_user(session)
        task = await _task(session, author)
        before = await _version()
        task.soft_delete(session)
        await session.commit()
        assert await _version() != before

    async def test_renaming_tag_or_client_bumps_but_other_fields_do_not(self, session, fake_redis):
        author = await make_user(session)
        tag = TagModel(name="тег", color="#111111")
        client = ClientModel(name="Клиент", owner_id=author.id)
        session.add_all([tag, client])
        await session.commit()
        base = await _version()

        client.notes = "заметка, которой в списке нет"
        await session.commit()
        assert await _version() == base  # поле не из списка: кэш не трогаем

        tag.name = "новое имя"
        await session.commit()
        after_tag = await _version()
        assert after_tag != base

        client.name = "Клиент переименован"
        await session.commit()
        assert await _version() != after_tag


class TestWhatDoesNotBump:
    async def test_rollback_does_not_bump(self, session, fake_redis):
        author = await make_user(session)
        before = await _version()
        session.add(SpisokModel(title="Не сохранится", author_id=author.id, user_id=author.id))
        await session.flush()
        await session.rollback()
        assert await _version() == before

    async def test_read_only_session_does_not_bump(self, session, fake_redis):
        author = await make_user(session)
        task = await _task(session, author)
        before = await _version()
        await session.get(SpisokModel, task.id)
        await session.commit()
        assert await _version() == before


class TestStaleListAfterChangeOutsideRouter:
    """Сценарий из инцидента, сквозной: список закэширован, статус меняют мимо роутера, следующий GET свежий."""

    @pytest.fixture
    def app(self, engine, fake_redis, monkeypatch):
        # conftest подменяет FastAPICache на мок: здесь нужен настоящий декоратор с настоящим кэшем
        monkeypatch.setattr("fastapi_cache.decorator.FastAPICache", FastAPICache)
        InMemoryBackend._store.clear()
        FastAPICache.init(InMemoryBackend(), prefix="fastapi-cache")
        maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        api = FastAPI()
        calls = {"n": 0}

        @api.get("/tasks/{task_id}/status")
        @cache(expire=120, namespace="tasks", key_builder=user_scoped_key_builder)
        async def task_status(task_id: int):
            calls["n"] += 1
            async with maker() as s:
                task = await s.get(SpisokModel, task_id)
                return {"status": task.status.value}

        api.state.calls = calls
        yield httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://t"), api
        FastAPICache.reset()
        InMemoryBackend._store.clear()

    async def test_status_changed_like_the_bot_is_visible_on_next_get(self, session, app):
        http, api = app
        author = await make_user(session)
        task = await _task(session, author)

        assert (await http.get(f"/tasks/{task.id}/status")).json() == {"status": "todo"}
        assert (await http.get(f"/tasks/{task.id}/status")).json() == {"status": "todo"}
        assert api.state.calls["n"] == 1  # второй ответ из кэша

        await build_service(session).update_task_status(task.id, TaskStatus.done, author)  # мимо роутера

        assert (await http.get(f"/tasks/{task.id}/status")).json() == {"status": "done"}
        assert api.state.calls["n"] == 2  # кэш сброшен, ответ посчитан заново

    async def test_without_the_listener_the_old_status_would_be_served(self, session, app):
        """Контроль: тест чувствителен к слушателю — со снятым слушателем ответ остаётся старым."""
        from sqlalchemy import event
        from sqlalchemy.orm import Session

        from src.db import task_cache_invalidation

        http, _ = app
        author = await make_user(session)
        task = await _task(session, author)
        await http.get(f"/tasks/{task.id}/status")

        event.remove(Session, "after_commit", task_cache_invalidation._schedule)
        try:
            await build_service(session).update_task_status(task.id, TaskStatus.done, author)
            stale = (await http.get(f"/tasks/{task.id}/status")).json()
        finally:
            event.listen(Session, "after_commit", task_cache_invalidation._schedule)

        assert stale == {"status": "todo"}  # устарело: ровно то, что видел пользователь


async def test_bot_process_gets_redis_and_bumps_the_version(session, monkeypatch):
    """Бот работает отдельным процессом: без setup_cache() сброс из него молча не делал ничего."""
    from src.bot import runner

    redis = FakeAsyncRedis(server=FakeServer(), decode_responses=True)  # как src.core.redis.redis
    monkeypatch.setattr(runner, "shared_redis", redis)
    cache_manager.testing = False
    cache_manager.redis = None  # состояние свежего процесса
    cache_manager._bypass_until.clear()

    runner.setup_cache()
    author = await make_user(session)
    await _task(session, author)
    await wait_idle()

    assert await redis.get("cache-version:tasks") is not None
