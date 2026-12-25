# tests/test_table_tasks.py
"""Этап 3: задачи как источник таблиц — видимость, правка через TaskService, массовая правка, виды."""

import json
from unittest.mock import AsyncMock

from src.services.task_service import TaskService
from tests.test_clients import _headers, world  # noqa: F401

TABLES = "/api/tables"
SRC = f"{TABLES}/tasks"


async def _setup(client, world):  # noqa: F811
    admin = await _headers(client, world[2], "a_admin")
    user = await _headers(client, world[2], "other")
    project = await client.post("/api/projects", json={"name": "Закрытый"}, headers=admin)
    assert project.status_code == 201, project.text
    ids = {}
    for title, extra in (("Общая", {}), ("Секретная", {"project_id": project.json()["id"]})):
        r = await client.post("/api/tasks", json={"title": title, **extra}, headers=admin)
        assert r.status_code == 201, r.text
        ids[title] = r.json()["id"]
    return admin, user, ids


async def _rows(client, h, **params):
    r = await client.get(f"{SRC}/rows", params=params, headers=h)
    assert r.status_code == 200, r.text
    return r.json()["items"]


async def test_visibility_matches_projects_everywhere(client, world):  # noqa: F811
    admin, user, ids = await _setup(client, world)
    assert {r["title"] for r in await _rows(client, admin)} == {"Общая", "Секретная"}
    assert {r["title"] for r in await _rows(client, user)} == {"Общая"}
    hidden = ids["Секретная"]
    tree = {"op": "or", "items": [{"field": "id", "op": "eq", "value": hidden}]}
    assert await _rows(client, user, filters=json.dumps(tree)) == []
    totals = await client.get(f"{SRC}/totals", headers=user)
    assert totals.json()["rows"] == 1, totals.text
    export = await client.get(f"{SRC}/export", params={"format": "csv", "columns": "title"}, headers=user)
    assert export.status_code == 403  # выгрузка не-своих таблиц остаётся у admin и manager
    cell = await client.patch(f"{SRC}/{hidden}/cells", json={"field": "title", "value": "x"}, headers=user)
    assert cell.status_code == 404
    history = await client.get(f"{SRC}/{hidden}/history?field=title", headers=user)
    assert history.status_code in (403, 404), history.text
    sources = (await client.get(f"{TABLES}", headers=user)).json()
    assert "tasks" in str(sources)


async def test_edit_goes_through_task_rules(client, world, monkeypatch):  # noqa: F811
    admin, user, ids = await _setup(client, world)
    done = AsyncMock()
    monkeypatch.setattr(TaskService, "_notify_task_done", done)
    url = f"{SRC}/{ids['Общая']}/cells"
    # чужую задачу обычный пользователь видит, но не правит
    assert (await client.patch(url, json={"field": "status", "value": "Готово"}, headers=user)).status_code == 403
    assert (await client.patch(url, json={"field": "status", "value": "done"}, headers=admin)).status_code == 422
    assert (await client.patch(url, json={"field": "title", "value": None}, headers=admin)).status_code == 422
    assert (await client.patch(url, json={"field": "user_name", "value": "x"}, headers=admin)).status_code == 422
    past = await client.patch(url, json={"field": "deadline", "value": "2000-01-01T00:00:00Z"}, headers=admin)
    assert past.status_code == 422
    ok = await client.patch(url, json={"field": "status", "value": "Готово"}, headers=admin)
    assert ok.status_code == 200 and ok.json()["row"]["status"] == "Готово", ok.text
    assert done.await_count == 1
    task = (await client.get(f"/api/tasks/{ids['Общая']}", headers=admin)).json()
    assert task["status"] == "done"
    raw = await client.get(f"{SRC}/{ids['Общая']}/history?field=status", headers=admin)
    assert raw.status_code == 200, raw.text
    history = raw.json()
    assert history["supported"] and history["items"][0]["new"] == "Готово", history


async def test_paste_is_atomic_and_silent_until_commit(client, world, monkeypatch):  # noqa: F811
    admin, _user, ids = await _setup(client, world)
    done = AsyncMock()
    monkeypatch.setattr(TaskService, "_notify_task_done", done)
    good = {"row_id": ids["Общая"], "values": {"status": "Готово", "priority": "Высокий"}}
    bad = {"row_id": ids["Секретная"], "values": {"status": "Нет такого"}}
    for body in ({"rows": [good], "dry_run": True}, {"rows": [good, bad]}):
        r = await client.post(f"{SRC}/paste", json=body, headers=admin)
        assert r.status_code == 200 and not r.json()["applied"], r.text
    assert done.await_count == 0
    assert {r["status"] for r in await _rows(client, admin)} == {"Новые"}
    applied = await client.post(f"{SRC}/paste", json={"rows": [good]}, headers=admin)
    assert applied.json()["applied"], applied.text
    assert done.await_count == 1
    row = next(r for r in await _rows(client, admin) if r["title"] == "Общая")
    assert (row["status"], row["priority"]) == ("Готово", "Высокий")


async def test_presets_sort_summary_and_meta(client, world):  # noqa: F811
    admin, user, _ids = await _setup(client, world)
    views = (await client.get("/api/table-views", params={"source": "tasks"}, headers=user)).json()
    assert {v["name"] for v in views} >= {"Мои задачи", "Просроченные", "Задачи по проектам", "Задачи по сотрудникам"}
    for view in views:
        params = {
            "columns": ",".join(view["columns"]),
            "filters": json.dumps(view["filters"]),
            "sort": json.dumps(view["sort"]),
        }
        await _rows(client, user, **params)
    mine = next(v for v in views if v["name"] == "Мои задачи")
    assert isinstance(mine["filters"][0]["value"], int)
    await _rows(
        client,
        admin,
        sort=json.dumps([{"field": "status", "direction": "asc"}]),
        columns="status,tags,checklist,overdue",
    )
    report = await client.get(f"{SRC}/report", params={"group_by": "status"}, headers=admin)
    assert report.status_code == 200, report.text
    meta = (await client.get(f"{SRC}/meta", headers=user)).json()
    assert {c["key"] for c in meta["columns"] if c["editable"]} == {
        "title",
        "status",
        "priority",
        "user_id",
        "deadline",
    }
