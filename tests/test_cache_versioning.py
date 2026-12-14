"""Версионная инвалидация HTTP-кэша: нет гонки «старый GET записал ответ после сброса» и нет тихого пропуска
сброса при недоступном Redis (см. src/utils/cache_manager.py)."""

import asyncio
import importlib

import httpx
import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from fastapi import FastAPI
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from fastapi_cache.decorator import cache

from src.utils.cache_keys import user_scoped_key_builder
from src.utils.cache_manager import CacheManager, cache_manager

pytestmark = pytest.mark.asyncio

# src.utils.cache_manager как атрибут пакета затенён экземпляром, поэтому модуль берём через importlib.
cache_manager_module = importlib.import_module("src.utils.cache_manager")


class _User:
    def __init__(self, user_id):
        self.id = user_id

    def __repr__(self):  # без request ключ строится по repr(kwargs): адрес объекта сделал бы его нестабильным
        return f"User({self.id})"


async def build_key(user_id=1, namespace="fastapi-cache:tasks"):
    def endpoint():
        return None

    return await user_scoped_key_builder(
        endpoint, namespace, request=None, response=None, args=(), kwargs={"current_user": _User(user_id)}
    )


@pytest.fixture
def fake_redis():
    redis = FakeAsyncRedis(server=FakeServer(), decode_responses=False)  # свой сервер на тест
    cache_manager.testing = False
    cache_manager.redis = redis
    cache_manager._bypass_until.clear()
    yield redis
    cache_manager._bypass_until.clear()


class _BrokenRedis:
    """Redis, который не отвечает: любая операция бросает ConnectionError."""

    async def get(self, *a, **kw):
        raise ConnectionError("down")

    async def mget(self, *a, **kw):
        raise ConnectionError("down")

    async def set(self, *a, **kw):
        raise ConnectionError("down")

    async def incr(self, *a, **kw):
        raise ConnectionError("down")


class TestVersions:
    async def test_version_starts_at_zero_and_grows_on_invalidation(self, fake_redis):
        assert await cache_manager.get_version("tasks") == "0"
        assert await cache_manager.invalidate_tasks() is True
        assert await cache_manager.get_version("tasks") == "1"
        await cache_manager.invalidate_tasks()
        assert await cache_manager.get_version("tasks") == "2"

    async def test_invalidation_touches_only_its_namespace(self, fake_redis):
        await cache_manager.invalidate_tasks()
        assert await cache_manager.get_version("users") == "0"
        assert await cache_manager.get_version("groups") == "0"
        await cache_manager.invalidate_users()
        assert await cache_manager.get_version("users") == "1"
        assert await cache_manager.get_version("tasks") == "1"

    async def test_unrelated_keys_with_similar_name_are_untouched(self, fake_redis):
        # Раньше сброс шёл по маске `*tasks*` и удалял любые такие ключи.
        await fake_redis.set("other:tasks-archive", b"keep")
        await cache_manager.invalidate_tasks()
        assert await fake_redis.get("other:tasks-archive") == b"keep"

    async def test_inactive_manager_is_noop(self):
        manager = CacheManager(redis_client=None)
        manager.testing = True
        assert await manager.get_version("tasks") == "0"
        assert await manager.invalidate_tasks() is True


class TestKeyBuilder:
    async def test_key_is_stable_without_invalidation(self, fake_redis):
        assert await build_key(1) == await build_key(1)

    async def test_key_differs_per_user(self, fake_redis):
        assert await build_key(1) != await build_key(2)

    async def test_invalidation_changes_key_only_for_its_namespace(self, fake_redis):
        tasks_before = await build_key(1, "fastapi-cache:tasks")
        users_before = await build_key(1, "fastapi-cache:users")
        await cache_manager.invalidate_tasks()
        assert await build_key(1, "fastapi-cache:tasks") != tasks_before
        assert await build_key(1, "fastapi-cache:users") == users_before


class TestRedisOutage:
    async def test_failed_invalidation_reports_false_and_bypasses_cache(self, monkeypatch):
        monkeypatch.setattr(cache_manager_module, "INCR_RETRY_DELAY", 0)
        cache_manager.testing = False
        cache_manager.redis = _BrokenRedis()
        cache_manager._bypass_until.clear()

        assert await cache_manager.invalidate_tasks() is False
        assert cache_manager.is_bypassed("tasks")

        # Пока кэшу нельзя доверять, каждый запрос получает уникальный ключ — старые записи не читаются.
        assert await build_key(1) != await build_key(1)
        cache_manager._bypass_until.clear()

    async def test_bypass_expires(self, monkeypatch):
        monkeypatch.setattr(cache_manager_module, "INCR_RETRY_DELAY", 0)
        cache_manager.testing = False
        cache_manager.redis = _BrokenRedis()
        await cache_manager.invalidate_tasks()
        cache_manager._bypass_until["tasks"] = 0.0  # срок вышел
        assert cache_manager.is_bypassed("tasks") is False

    async def test_unreadable_version_means_no_cache(self):
        cache_manager.testing = False
        cache_manager.redis = _BrokenRedis()
        cache_manager._bypass_until.clear()
        assert await cache_manager.get_version("tasks") is None
        assert await build_key(1) != await build_key(1)

    async def test_invalidation_retries_once(self, fake_redis, monkeypatch):
        monkeypatch.setattr(cache_manager_module, "INCR_RETRY_DELAY", 0)
        calls = {"n": 0}
        real_incr = fake_redis.incr

        async def flaky_incr(key):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ConnectionError("blip")
            return await real_incr(key)

        monkeypatch.setattr(fake_redis, "incr", flaky_incr)
        assert await cache_manager.invalidate_tasks() is True
        assert calls["n"] == 2
        assert not cache_manager.is_bypassed("tasks")


class TestRaceThroughRealDecorator:
    """Сценарий из аудита: GET начался до изменения и дописал старый ответ уже ПОСЛЕ сброса."""

    @pytest.fixture
    def app_state(self, fake_redis, monkeypatch):
        # conftest подменяет FastAPICache на мок для всех тестов; здесь нужен настоящий декоратор с настоящим кэшем.
        monkeypatch.setattr("fastapi_cache.decorator.FastAPICache", FastAPICache)
        InMemoryBackend._store.clear()  # хранилище InMemoryBackend — атрибут класса и живёт между тестами
        FastAPICache.init(InMemoryBackend(), prefix="fastapi-cache")

        state = {"value": "old", "block": False, "calls": 0, "started": asyncio.Event(), "release": asyncio.Event()}
        app = FastAPI()

        @app.get("/tasks/filter")
        @cache(expire=120, namespace="tasks", key_builder=user_scoped_key_builder)
        async def filter_tasks():
            state["calls"] += 1
            value = state["value"]  # «чтение из БД» до коммита изменения
            if state["block"]:
                state["started"].set()
                await state["release"].wait()
            return {"value": value}

        state["client"] = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
        yield state
        FastAPICache.reset()
        InMemoryBackend._store.clear()

    async def test_cache_still_serves_hits(self, app_state):
        client = app_state["client"]
        assert (await client.get("/tasks/filter")).json() == {"value": "old"}
        assert (await client.get("/tasks/filter")).json() == {"value": "old"}
        assert app_state["calls"] == 1

    async def test_invalidation_makes_next_request_fresh(self, app_state):
        client = app_state["client"]
        await client.get("/tasks/filter")
        app_state["value"] = "new"
        await cache_manager.invalidate_tasks()
        assert (await client.get("/tasks/filter")).json() == {"value": "new"}

    async def test_slow_get_cannot_resurrect_stale_response(self, app_state):
        client = app_state["client"]
        app_state["block"] = True
        slow_get = asyncio.create_task(client.get("/tasks/filter"))
        await asyncio.wait_for(app_state["started"].wait(), 5)  # GET уже прочитал старое значение и ждёт

        app_state["value"] = "new"  # изменение закоммичено...
        await cache_manager.invalidate_tasks()  # ...и кэш сброшен
        app_state["release"].set()  # только теперь медленный GET дописывает свой (старый) ответ
        assert (await asyncio.wait_for(slow_get, 5)).json() == {"value": "old"}

        app_state["block"] = False
        assert (await client.get("/tasks/filter")).json() == {"value": "new"}


class TestSharedBypassBetweenWorkers:
    """Сбой INCR в одном воркере не должен оставлять устаревший кэш в другом (замечание разбора инцидента)."""

    async def test_failed_invalidation_in_worker_a_bypasses_cache_in_worker_b(self, fake_redis, monkeypatch):
        monkeypatch.setattr(cache_manager_module, "INCR_RETRY_DELAY", 0)
        worker_a = CacheManager(fake_redis)
        worker_a.testing = False
        worker_b = CacheManager(fake_redis)
        worker_b.testing = False

        async def failing_incr(*_a, **_kw):
            raise ConnectionError("INCR не прошёл")

        monkeypatch.setattr(fake_redis, "incr", failing_incr)
        assert await worker_a.invalidate_namespace("tasks") is False

        # SET прошёл, поэтому второй воркер видит пометку, хотя его собственный обход не включали
        assert worker_b.is_bypassed("tasks") is False
        assert await worker_b.get_version("tasks") is None
        # другие namespace не затронуты
        assert await worker_b.get_version("users") == "0"

    async def test_bypass_marker_expires_in_redis(self, fake_redis, monkeypatch):
        monkeypatch.setattr(cache_manager_module, "INCR_RETRY_DELAY", 0)
        worker = CacheManager(fake_redis)
        worker.testing = False

        async def failing_incr(*_a, **_kw):
            raise ConnectionError("down")

        monkeypatch.setattr(fake_redis, "incr", failing_incr)
        await worker.invalidate_namespace("tasks")

        ttl = await fake_redis.ttl("cache-bypass:tasks")
        assert 0 < ttl <= int(cache_manager_module.BYPASS_SECONDS)

    async def test_successful_invalidation_sets_no_marker(self, fake_redis):
        await cache_manager.invalidate_tasks()
        assert await fake_redis.get("cache-bypass:tasks") is None
        assert await cache_manager.get_version("tasks") == "1"

    async def test_old_response_through_worker_b_is_not_served_after_failed_incr(self, fake_redis, monkeypatch):
        """Сценарий из разбора: после неудачного INCR у A воркер B не должен вернуть из кэша старый ответ."""
        monkeypatch.setattr(cache_manager_module, "INCR_RETRY_DELAY", 0)
        worker_b = CacheManager(fake_redis)
        worker_b.testing = False
        before = await build_key(1)  # ключ, под которым воркер B мог бы читать старый ответ

        async def failing_incr(*_a, **_kw):
            raise ConnectionError("down")

        monkeypatch.setattr(fake_redis, "incr", failing_incr)
        await cache_manager.invalidate_tasks()  # воркер A: сброс не удался

        monkeypatch.setattr(cache_manager_module, "cache_manager", cache_manager, raising=False)
        after = await build_key(1)
        assert after != before and ":bypass:" in after
