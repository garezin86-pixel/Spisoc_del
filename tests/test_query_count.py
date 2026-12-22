# tests/test_query_count.py
"""N+1: число SQL-запросов при выдаче списков не должно расти вместе с числом записей.

Это не замер скорости (EXPLAIN ANALYZE на 100 000 строк делается на отдельной базе), а защита от самой частой
причины деградации — запроса «на каждую строку». Тест сравнивает выдачу при 3 и при 20 задачах."""

import pytest
from sqlalchemy import event

pytestmark = pytest.mark.asyncio


class QueryCounter:
    def __init__(self, engine):
        self.engine = engine.sync_engine
        self.count = 0

    def _on(self, *_args):
        self.count += 1

    def __enter__(self):
        self.count = 0
        event.listen(self.engine, "before_cursor_execute", self._on)
        return self

    def __exit__(self, *_exc):
        event.remove(self.engine, "before_cursor_execute", self._on)


async def _create(client, user, n: int, start: int = 0):
    for i in range(n):
        response = await client.post(
            "/tasks", json={"title": f"Задача {start + i}", "user_id": user.id, "description": "x" * 20}
        )
        assert response.status_code == 201, response.text


async def _count(client, engine, path: str, params: dict | None = None) -> tuple[int, dict]:
    with QueryCounter(engine) as counter:
        response = await client.get(path, params=params)
    assert response.status_code == 200, response.text
    return counter.count, response.json()


@pytest.mark.parametrize(
    "path,params",
    [
        ("/tasks/filter", {"filter_user_group": "user", "size": 50}),
        ("/tasks/kanban", None),
    ],
)
async def test_task_lists_do_not_issue_a_query_per_task(auth_client, engine, path, params):
    client, user = auth_client
    await _create(client, user, 3)
    await _count(client, engine, path, params)  # прогрев: первый вызов может доинициализировать кэши
    few, _ = await _count(client, engine, path, params)

    await _create(client, user, 17, start=3)
    many, body = await _count(client, engine, path, params)

    total = body["total"] if "total" in body else sum(len(v) for v in body.values())
    assert total == 20
    assert many <= few, f"{path}: {few} запросов при 3 задачах и {many} при 20 — похоже на N+1"
