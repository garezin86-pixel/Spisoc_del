# tests/test_table_management.py
"""Этап 9: копия, шаблоны, таблица из выборки, папки, архив и журнал."""

from tests.test_clients import _headers, world  # noqa: F401

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


async def _table(client, h, visibility="shared"):
    columns = [{"name": "Код", "data_type": "text"}, {"name": "N", "data_type": "number"}]
    r = await client.post(URL, json={"name": "Осн", "visibility": visibility, "columns": columns}, headers=h)
    assert r.status_code == 201, r.text
    d = r.json()
    tid, k = d["id"], {c["name"]: c["key"] for c in d["columns"]}
    f = await client.post(
        f"{URL}/{tid}/columns",
        json={"name": "x2", "data_type": "formula", "formula": 'CONCAT({N} * 2; " {c1}")'},
        headers=h,
    )
    assert f.status_code == 201, f.text
    for code in ("a", "b"):
        await client.post(f"{URL}/{tid}/rows", json={"values": {k["Код"]: code, k["N"]: 5}}, headers=h)
    return tid, k


async def _values(client, h, tid):
    items = (await client.get(f"{TABLES}/uct_{tid}/rows", headers=h)).json()["items"]
    return [[v for key, v in item.items() if key.startswith("c")] for item in items]


async def test_copy_structure_and_data_with_formulas(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    other = await _headers(client, world[2], "other")
    tid, k = await _table(client, h)
    rule = {"id": "r", "column": k["N"], "op": "gt", "value": 1, "color": "red"}
    await client.put(f"{TABLES}/uct_{tid}/rules", json={"rules": [rule]}, headers=h)
    full = await client.post(f"{URL}/{tid}/copy", json={"name": "Копия", "with_data": True}, headers=other)
    assert full.status_code == 201, full.text
    body = full.json()
    assert body["visibility"] == "private" and body["columns"][2]["formula"] == 'CONCAT({N} * 2; " {c1}")'
    assert await _values(client, other, body["id"]) == [["a", 5, "10 {c1}"], ["b", 5, "10 {c1}"]]
    rules = (await client.get(f"{TABLES}/uct_{body['id']}/rules", headers=other)).json()["rules"]
    assert rules[0]["column"] == body["columns"][1]["key"]
    empty = await client.post(f"{URL}/{tid}/copy", json={"name": "Пустая"}, headers=h)
    assert await _values(client, h, empty.json()["id"]) == []
    hidden, _ = await _table(client, h, "private")
    assert (await client.post(f"{URL}/{hidden}/copy", json={"name": "z"}, headers=other)).status_code == 404


async def test_archive_is_read_only_and_folders(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    other = await _headers(client, world[2], "other")
    tid, k = await _table(client, h)
    patched = await client.patch(f"{URL}/{tid}", json={"folder": "  Продажи  ", "is_template": True}, headers=h)
    assert patched.json()["folder"] == "Продажи", patched.text
    sources = (await client.get(TABLES, headers=other)).json()
    assert next(s for s in sources if s["key"] == f"uct_{tid}")["folder"] == "Продажи"
    assert (await client.post(f"{URL}/{tid}/archive", headers=other)).status_code == 403
    archived = await client.post(f"{URL}/{tid}/archive", headers=h)
    assert archived.status_code == 200 and archived.json()["archived"] and not archived.json()["can_edit_rows"]
    assert f"uct_{tid}" not in str((await client.get(TABLES, headers=h)).json())
    row = (await client.get(f"{TABLES}/uct_{tid}/rows", headers=h)).json()["items"][0]
    cell = f"{TABLES}/uct_{tid}/{row['_id']}/cells"
    for response in (
        await client.post(f"{URL}/{tid}/rows", json={"values": {}}, headers=h),
        await client.patch(cell, json={"field": k["N"], "value": 1}, headers=h),
        await client.post(f"{URL}/{tid}/columns", json={"name": "q", "data_type": "text"}, headers=h),
        await client.patch(f"{URL}/{tid}", json={"name": "нет"}, headers=h),
    ):
        assert response.status_code == 409, response.text
    fills = await client.put(
        f"{TABLES}/uct_{tid}/fills",
        json={"cells": [{"row_id": row["_id"], "field": k["N"]}], "color": "red"},
        headers=h,
    )
    assert fills.status_code in (403, 409), fills.text
    restored = await client.post(f"{URL}/{tid}/unarchive", headers=h)
    assert restored.json()["archived"] is False and restored.json()["can_edit_rows"]
    journal = (await client.get(f"{URL}/{tid}/journal", headers=h)).json()
    assert [e["action"] for e in journal][:4] == ["restore", "archive", "settings", "column_add"], [
        (e["action"], e["summary"]) for e in journal
    ]
    assert journal[0]["username"] and (await client.get(f"{URL}/{tid}/journal", headers=other)).status_code == 403


async def test_templates(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, _k = await _table(client, h)
    items = (await client.get(f"{URL}/templates", headers=h)).json()
    assert {"builtin:calls", "builtin:payments", "builtin:equipment"} <= {t["key"] for t in items}
    for item in items:
        r = await client.post(f"{URL}/from-template", json={"template": item["key"], "name": item["name"]}, headers=h)
        assert r.status_code == 201, r.text
    mine = await client.post(f"{URL}/from-template", json={"template": f"table:{tid}", "name": "n"}, headers=h)
    assert mine.status_code == 404, "таблица не помечена шаблоном"
    await client.patch(f"{URL}/{tid}", json={"is_template": True}, headers=h)
    mine = await client.post(f"{URL}/from-template", json={"template": f"table:{tid}", "name": "n"}, headers=h)
    assert mine.status_code == 201 and len(mine.json()["columns"]) == 3, mine.text


async def test_from_selection_keeps_links(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    clients = (await client.get(f"{TABLES}/clients/rows", headers=h)).json()
    assert clients["total"] >= 1
    body = {"name": "Из клиентов", "source": "clients"}
    created = await client.post(f"{URL}/from-selection", json=body, headers=h)
    assert created.status_code == 201, created.text
    tid = created.json()["id"]
    rows = (await client.get(f"{TABLES}/uct_{tid}/rows", headers=h)).json()
    assert rows["total"] == clients["total"]
    link = created.json()["columns"][0]["key"]
    params = {"columns": f"{link},{link}_name"}
    rows = (await client.get(f"{TABLES}/uct_{tid}/rows", params=params, headers=h)).json()
    assert {r[link] for r in rows["items"]} == {c["_id"] for c in clients["items"]}
    assert all(r[f"{link}_name"] for r in rows["items"])
    none = {**body, "filters": [{"field": "name", "op": "eq", "value": "нет такого"}]}
    assert (await client.post(f"{URL}/from-selection", json=none, headers=h)).status_code == 422
