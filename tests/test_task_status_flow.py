# tests/test_task_status_flow.py
"""Смена статуса задачи: список, карточка и канбан после PATCH показывают одно и то же.

Инцидент: в режиме «Список» после смены статуса и обновления страницы возвращался прежний статус, а канбан показывал
новый. Причина — fastapi-cache добавлял к ответу GET /tasks/filter `Cache-Control: max-age=120`, и браузер отдавал
список из своего кэша, не спрашивая сервер. Здесь проверяются и сам заголовок, и сквозной сценарий PATCH -> GET.
"""

import httpx
import pytest
from fastapi import FastAPI
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from fastapi_cache.decorator import cache

from src.models.enums import TaskStatus
from src.utils.cache_keys import user_scoped_key_builder
from src.utils.no_browser_cache import NO_STORE, NoBrowserCacheMiddleware

pytestmark = pytest.mark.asyncio


@pytest.fixture
def cached_app(monkeypatch):
    # conftest подменяет FastAPICache на мок: здесь нужен настоящий декоратор с настоящим кэшем
    monkeypatch.setattr("fastapi_cache.decorator.FastAPICache", FastAPICache)
    InMemoryBackend._store.clear()
    FastAPICache.init(InMemoryBackend(), prefix="fastapi-cache")
    app = FastAPI()
    app.add_middleware(NoBrowserCacheMiddleware)

    @app.get("/tasks/filter")
    @cache(expire=120, namespace="tasks", key_builder=user_scoped_key_builder)
    async def filter_tasks():
        return {"items": []}

    @app.post("/tasks")
    async def create_task():
        return {"ok": True}

    @app.get("/static-like")
    async def static_like():
        from fastapi.responses import JSONResponse

        return JSONResponse({"ok": True}, headers={"Cache-Control": "public, max-age=31536000, immutable"})

    yield httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    FastAPICache.reset()
    InMemoryBackend._store.clear()


class TestBrowserCacheHeaders:
    async def test_cached_list_is_never_stored_by_browser(self, cached_app):
        first = await cached_app.get("/tasks/filter")  # промах серверного кэша
        second = await cached_app.get("/tasks/filter")  # попадание
        for response in (first, second):
            assert response.status_code == 200
            assert response.headers["cache-control"] == NO_STORE
            assert "max-age" not in response.headers["cache-control"]
            assert "etag" not in response.headers

    async def test_control_without_middleware_browser_would_cache(self, monkeypatch):
        """Контроль: без middleware заголовок max-age действительно приходит — тест чувствителен к исправлению."""
        monkeypatch.setattr("fastapi_cache.decorator.FastAPICache", FastAPICache)
        InMemoryBackend._store.clear()
        FastAPICache.init(InMemoryBackend(), prefix="fastapi-cache")
        try:
            app = FastAPI()

            @app.get("/tasks/filter")
            @cache(expire=120, namespace="tasks", key_builder=user_scoped_key_builder)
            async def filter_tasks():
                return {"items": []}

            http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
            await http.get("/tasks/filter")
            assert (await http.get("/tasks/filter")).headers["cache-control"] == "max-age=120"
        finally:
            FastAPICache.reset()
            InMemoryBackend._store.clear()

    async def test_other_methods_and_immutable_assets_untouched(self, cached_app):
        assert "cache-control" not in (await cached_app.post("/tasks")).headers
        assert "immutable" in (await cached_app.get("/static-like")).headers["cache-control"]


async def _create(client, **body) -> dict:
    response = await client.post("/tasks", json={"title": "Задача", **body})
    assert response.status_code == 201, response.text
    return response.json()


async def _statuses(client, task_id: int) -> dict:
    """Статус задачи так, как его видят три экрана: список, карточка, канбан."""
    listing = (await client.get("/tasks/filter", params={"filter_user_group": "user"})).json()
    kanban = (await client.get("/tasks/kanban")).json()
    card = (await client.get(f"/tasks/{task_id}")).json()
    in_list = [t["status"] for t in listing["items"] if t["id"] == task_id]
    in_kanban = [column for column, tasks in kanban.items() if any(t["id"] == task_id for t in tasks)]
    return {"list": in_list, "card": card["status"], "kanban": in_kanban}


class TestStatusIsTheSameEverywhere:
    @pytest.mark.parametrize(
        "path",
        [
            [TaskStatus.backlog],
            [TaskStatus.in_progress, TaskStatus.review, TaskStatus.done],
            [TaskStatus.done, TaskStatus.todo],
            [TaskStatus.backlog, TaskStatus.todo],
        ],
    )
    async def test_list_card_and_kanban_agree_after_each_patch(self, auth_client, path):
        client, user = auth_client
        task = await _create(client, user_id=user.id)
        for new_status in path:
            response = await client.patch(f"/tasks/{task['id']}/status", json={"status": new_status.value})
            assert response.status_code == 200, response.text
            assert response.json()["status"] == new_status.value
            seen = await _statuses(client, task["id"])
            assert seen == {"list": [new_status.value], "card": new_status.value, "kanban": [new_status.value]}

    async def test_status_filter_follows_the_change(self, auth_client):
        client, user = auth_client
        task = await _create(client, user_id=user.id)
        await client.patch(f"/tasks/{task['id']}/status", json={"status": "backlog"})
        params = {"filter_user_group": "user", "status": "backlog"}
        assert [t["id"] for t in (await client.get("/tasks/filter", params=params)).json()["items"]] == [task["id"]]
        params["status"] = "todo"
        assert (await client.get("/tasks/filter", params=params)).json()["items"] == []
