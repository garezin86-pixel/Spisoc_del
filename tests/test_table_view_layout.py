# tests/test_table_view_layout.py
"""Этап 5: оформление и группировка в видах, стартовый вид."""

from tests.test_clients import _headers, world  # noqa: F401

VIEWS = "/api/table-views"

LAYOUT = {
    "widths": {"title": 300},
    "freeze": True,
    "aggregate": "avg",
    "column_aggregates": {"id": "max"},
    "mode": "groups",
    "group_by": [{"key": "status"}, {"key": "deadline", "bucket": "month"}],
    "group_fn": "count",
}


async def _create(client, h, **extra):
    body = {"name": "Вид", "source": "tasks", "columns": ["title", "status"], **extra}
    return await client.post(VIEWS, json=body, headers=h)


async def test_shared_view_keeps_layout_for_others(client, world):  # noqa: F811
    admin = await _headers(client, world[2], "a_admin")
    user = await _headers(client, world[2], "other")
    created = await _create(client, admin, visibility="shared", layout=LAYOUT)
    assert created.status_code == 201, created.text
    views = (await client.get(VIEWS, params={"source": "tasks"}, headers=user)).json()
    seen = next(v for v in views if v["name"] == "Вид")
    assert seen["layout"]["widths"] == {"title": 300} and seen["layout"]["group_by"][1]["bucket"] == "month"
    url = f"{VIEWS}/{seen['id']}"
    renamed = await client.patch(url, json={"name": "Новое имя"}, headers=admin)
    assert renamed.json()["layout"] == seen["layout"]
    cleared = await client.patch(url, json={"layout": None}, headers=admin)
    assert cleared.status_code == 200 and cleared.json()["layout"] is None
    old = await _create(client, admin, name="Без оформления")
    assert old.json()["layout"] is None
    for bad in (
        {**LAYOUT, "widths": {"title": 5}},
        {**LAYOUT, "group_by": [{"key": "title"}]},
        {**LAYOUT, "group_by": [{"key": "нет"}]},
        {**LAYOUT, "лишнее": 1},
    ):
        assert (await _create(client, admin, name="Плохой", layout=bad)).status_code == 422, bad


async def test_default_view_is_personal(client, world):  # noqa: F811
    admin = await _headers(client, world[2], "a_admin")
    user = await _headers(client, world[2], "other")
    private = (await _create(client, admin)).json()

    async def put(h, key, source="tasks"):
        return await client.put(f"{VIEWS}/default", json={"source": source, "key": key}, headers=h)

    async def defaults(h):
        views = (await client.get(VIEWS, params={"source": "tasks"}, headers=h)).json()
        return [v["key"] for v in views if v["is_default"]]

    assert (await put(user, private["key"])).status_code == 404  # чужой личный вид
    assert (await put(user, "builtin:my_tasks")).status_code == 200, "готовый вид"
    assert (await put(admin, private["key"])).status_code == 200
    assert await defaults(user) == ["builtin:my_tasks"] and await defaults(admin) == [private["key"]]
    assert (await put(user, "builtin:overdue_tasks")).status_code == 200
    assert await defaults(user) == ["builtin:overdue_tasks"]
    assert (await put(user, None)).status_code == 200
    assert await defaults(user) == []
    assert (await put(user, None, source="нет")).status_code == 404
    assert (await client.delete(f"{VIEWS}/{private['id']}", headers=admin)).status_code == 200
    assert await defaults(admin) == []
