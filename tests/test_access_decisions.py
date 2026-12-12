# ruff: noqa: F811  (фикстура world импортируется из test_clients и подставляется по имени аргумента)
# tests/test_access_decisions.py
"""Решения по матрице доступа (C2): статистика пользователя, история задачи и чужая компания."""

from src.models.task import SpisokModel, TaskStatus
from tests.test_clients import _headers, world  # noqa: F401  (world — фикстура)


async def _task(maker, author_id, assignee_id, title, group_id=None, workspace_id=None):
    async with maker() as s:
        task = SpisokModel(
            title=title,
            author_id=author_id,
            user_id=assignee_id,
            group_id=group_id,
            status=TaskStatus.todo,
            workspace_id=workspace_id,
        )
        s.add(task)
        await s.commit()
        return task.id


async def _titles(client, headers, user_id):
    resp = await client.get(f"/api/users/{user_id}/stats", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json(), [t["title"] for t in resp.json()["tasks"]]


async def test_stats_show_only_tasks_the_viewer_may_open(client, world):
    maker, ids, logins = world
    await _task(maker, ids["owner"], ids["owner"], "Личная задача владельца", workspace_id=ids["a"])
    await _task(maker, ids["a_manager"], ids["owner"], "Назначена владельцу менеджером", workspace_id=ids["a"])
    other_h = await _headers(client, logins, "other")
    owner_h = await _headers(client, logins, "owner")
    manager_h = await _headers(client, logins, "a_manager")

    stats, titles = await _titles(client, other_h, ids["owner"])
    assert titles == []  # посторонний не видит названий чужих задач
    assert stats["total"] == 2  # а счётчики остаются общими
    _, own = await _titles(client, owner_h, ids["owner"])
    assert set(own) == {"Личная задача владельца", "Назначена владельцу менеджером"}
    _, by_manager = await _titles(client, manager_h, ids["owner"])
    assert set(by_manager) == set(own)  # manager открывает любые задачи


async def test_stats_viewer_sees_tasks_where_he_is_author(client, world):
    maker, ids, logins = world
    await _task(maker, ids["other"], ids["owner"], "Автор — посторонний", workspace_id=ids["a"])
    await _task(maker, ids["owner"], ids["owner"], "Не его", workspace_id=ids["a"])
    other_h = await _headers(client, logins, "other")

    _, titles = await _titles(client, other_h, ids["owner"])

    assert titles == ["Автор — посторонний"]


async def test_stats_of_user_from_another_company_is_404(client, world):
    _, ids, logins = world
    b_admin_h = await _headers(client, logins, "b_admin")
    assert (await client.get(f"/api/users/{ids['owner']}/stats", headers=b_admin_h)).status_code == 404
    assert (await client.get("/api/users/999999/stats", headers=b_admin_h)).status_code == 404


async def test_task_audit_of_another_company_is_404_but_own_company_is_open(client, world):
    maker, ids, logins = world
    task_id = await _task(maker, ids["owner"], ids["owner"], "История", workspace_id=ids["a"])
    b_admin_h = await _headers(client, logins, "b_admin")
    other_h = await _headers(client, logins, "other")

    assert (await client.get(f"/api/tasks/{task_id}/audit", headers=b_admin_h)).status_code == 404
    assert (
        await client.get(f"/api/tasks/{task_id}/audit", headers=other_h)
    ).status_code == 200  # открыта всей компании
    assert (await client.get("/api/tasks/999999/audit", headers=other_h)).status_code == 404


async def test_audit_of_deleted_task_is_still_available(client, world):
    maker, ids, logins = world
    owner_h = await _headers(client, logins, "owner")
    task_id = (await client.post("/api/tasks", json={"title": "Скоро удалят"}, headers=owner_h)).json()["id"]
    assert (await client.delete(f"/api/tasks/{task_id}", headers=owner_h)).status_code in (200, 204)

    resp = await client.get(f"/api/tasks/{task_id}/audit", headers=owner_h)

    assert resp.status_code == 200 and len(resp.json()) >= 1  # история нужна для корзины
