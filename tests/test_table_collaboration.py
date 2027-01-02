# tests/test_table_collaboration.py
"""Этап 11: администратор таблицы, группы, защищённые колонки, комментарии, файлы, живые события."""

from unittest.mock import AsyncMock

import pytest

from src.core.ws_manager import ws_manager
from src.db.rows_changed import wait_idle
from tests.test_clients import _headers, world  # noqa: F401

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


async def _table(client, h, visibility="restricted"):
    columns = [{"name": "A", "data_type": "text"}, {"name": "Цена", "data_type": "number", "is_locked": True}]
    r = await client.post(URL, json={"name": "Совм", "visibility": visibility, "columns": columns}, headers=h)
    assert r.status_code == 201, r.text
    d = r.json()
    tid, k = d["id"], {c["name"]: c["key"] for c in d["columns"]}
    row = await client.post(f"{URL}/{tid}/rows", json={"values": {k["A"]: "x", k["Цена"]: 5}}, headers=h)
    assert row.status_code == 201, row.text
    return tid, k, row.json()["id"]


async def test_locked_column_and_table_admin(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    other = await _headers(client, world[2], "other")
    tid, k, row = await _table(client, h)
    other_id = world[1]["other"]

    async def members(**flags):
        body = {"members": [{"user_id": other_id, **flags}]}
        r = await client.put(f"{URL}/{tid}/members", json=body, headers=h)
        assert r.status_code == 200, r.text

    await members(can_edit=True)
    cell = f"{TABLES}/uct_{tid}/{row}/cells"
    assert (await client.patch(cell, json={"field": k["A"], "value": "y"}, headers=other)).status_code == 200
    locked = await client.patch(cell, json={"field": k["Цена"], "value": 9}, headers=other)
    assert locked.status_code in (403, 422), locked.text
    direct = f"{URL}/{tid}/rows/{row}"
    assert (await client.patch(direct, json={"values": {k["Цена"]: 9}}, headers=other)).status_code == 403
    assert (await client.patch(direct, json={"values": {k["Цена"]: 5}}, headers=other)).status_code == 200
    created = await client.post(f"{URL}/{tid}/rows", json={"values": {k["Цена"]: 1}}, headers=other)
    assert created.status_code == 403
    paste = await client.post(
        f"{TABLES}/uct_{tid}/paste", json={"rows": [{"row_id": row, "values": {k["Цена"]: 7}}]}, headers=other
    )
    assert not paste.json().get("applied"), paste.text
    copy = await client.post(f"{direct}/duplicate", headers=other)
    assert copy.status_code == 201 and copy.json()["values"][k["Цена"]] is None, copy.text
    meta = (await client.get(f"{TABLES}/uct_{tid}/meta", headers=other)).json()
    assert next(c for c in meta["columns"] if c["key"] == k["Цена"])["editable"] is False
    column = {"name": "Новая", "data_type": "text"}
    assert (await client.post(f"{URL}/{tid}/columns", json=column, headers=other)).status_code == 403

    await members(is_admin=True)
    assert (await client.patch(cell, json={"field": k["Цена"], "value": 9}, headers=other)).status_code == 200
    assert (await client.post(f"{URL}/{tid}/columns", json=column, headers=other)).status_code == 201
    assert (await client.delete(f"{URL}/{tid}", headers=other)).status_code == 403


async def test_group_access(client, world, monkeypatch):  # noqa: F811
    # уведомление в Telegram о добавлении в группу: бота в тестах нет
    monkeypatch.setattr("src.services.group_service.notify_group_assigned", AsyncMock())
    h = await _headers(client, world[2], "a_admin")
    other = await _headers(client, world[2], "other")
    tid, k, row = await _table(client, h)
    assert (await client.get(f"{URL}/{tid}", headers=other)).status_code == 404
    group = await client.post("/api/groups", json={"name": "Отдел"}, headers=h)
    assert group.status_code in (200, 201), group.text
    gid = group.json()["id"]
    added = await client.post(f"/api/groups/{gid}/users/{world[1]['other']}", headers=h)
    assert added.status_code in (200, 201, 204), added.text
    url = f"{URL}/{tid}/groups"
    assert (await client.put(url, json={"groups": [{"group_id": 999999}]}, headers=h)).status_code == 422
    r = await client.put(url, json={"groups": [{"group_id": gid, "can_edit": False}]}, headers=h)
    assert r.status_code == 200 and r.json()[0]["name"] == "Отдел", r.text
    seen = await client.get(f"{URL}/{tid}", headers=other)
    assert seen.status_code == 200 and seen.json()["can_edit_rows"] is False
    assert f"uct_{tid}" in str((await client.get(TABLES, headers=other)).json())
    await client.put(url, json={"groups": [{"group_id": gid}]}, headers=h)
    assert (await client.get(f"{URL}/{tid}", headers=other)).json()["can_edit_rows"] is True
    await client.put(url, json={"groups": []}, headers=h)
    assert (await client.get(f"{URL}/{tid}", headers=other)).status_code == 404


async def test_comments_and_files(client, world, tmp_path, monkeypatch):  # noqa: F811
    from src.services.active_storage import storage

    monkeypatch.setattr(storage, "base_path", tmp_path.resolve())
    h = await _headers(client, world[2], "a_admin")
    other = await _headers(client, world[2], "other")
    tid, _k, row = await _table(client, h, "shared")
    base = f"{URL}/{tid}/rows/{row}"
    assert (await client.post(f"{base}/comments", json={"text": "  "}, headers=h)).status_code == 422
    assert (await client.post(f"{base}/comments", json={"text": "Позвонить"}, headers=h)).status_code == 201
    assert (await client.post(f"{base}/comments", json={"text": "я читатель"}, headers=other)).status_code == 403
    upload = await client.post(f"{base}/files", files={"file": ("../../x.html", b"<b>1</b>", "text/html")}, headers=h)
    assert upload.status_code == 201, upload.text
    data = (await client.get(f"{base}/discussion", headers=other)).json()
    assert data["can_write"] is False and data["comments"][0]["text"] == "Позвонить"
    file = data["files"][0]
    assert file["filename"] == "x.html" and file["can_delete"] is False
    got = await client.get(f"{base}/files/{file['id']}", headers=other)
    assert got.status_code == 200 and got.content == b"<b>1</b>", got.text
    assert got.headers["content-disposition"].startswith("attachment")
    assert (await client.delete(f"{base}/files/{file['id']}", headers=other)).status_code == 403
    assert (await client.delete(f"{base}/files/{file['id']}", headers=h)).status_code == 200
    assert (await client.delete(f"{base}/comments/{data['comments'][0]['id']}", headers=h)).status_code == 200
    assert (await client.get(f"{URL}/{tid}/rows/999999/discussion", headers=h)).status_code == 404


@pytest.fixture
def events(monkeypatch):
    to_users, to_all = AsyncMock(), AsyncMock()
    monkeypatch.setattr(ws_manager, "broadcast_to_users", to_users)
    monkeypatch.setattr(ws_manager, "broadcast_all", to_all)
    return to_users, to_all


async def test_shared_rules_and_views_send_meta_event(client, world, events):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k, _row = await _table(client, h, "shared")
    _to_users, to_all = events
    rule = {"id": "r", "column": k["A"], "op": "notempty", "color": "red"}

    async def meta_sent():
        await wait_idle()
        found = any(c.args[1].get("source") == f"uct_{tid}" and c.args[1].get("meta") for c in to_all.await_args_list)
        to_all.reset_mock()
        return found

    await meta_sent()
    assert (await client.put(f"{TABLES}/uct_{tid}/rules", json={"rules": [rule]}, headers=h)).status_code == 200
    assert await meta_sent()
    view = {"name": "v", "source": f"uct_{tid}", "visibility": "shared"}
    assert (await client.post("/api/table-views", json=view, headers=h)).status_code == 201
    assert await meta_sent()
    private = {"name": "p", "source": f"uct_{tid}"}
    assert (await client.post("/api/table-views", json=private, headers=h)).status_code == 201
    assert not await meta_sent()
