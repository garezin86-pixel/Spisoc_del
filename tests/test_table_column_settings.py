# tests/test_table_column_settings.py
"""Этап 2: обязательность, значения по умолчанию, описание, длина, режим «предупреждение», дублирование строки."""

import json

from tests.test_clients import _headers, world  # noqa: F401

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


async def _table(client, h, columns):
    r = await client.post(URL, json={"name": "Этап2", "visibility": "shared", "columns": columns}, headers=h)
    assert r.status_code == 201, r.text
    d = r.json()
    return d["id"], {c["name"]: c["key"] for c in d["columns"]}, {c["name"]: c["id"] for c in d["columns"]}


async def _row(client, h, tid, values):
    return await client.post(f"{URL}/{tid}/rows", json={"values": values}, headers=h)


async def test_required_and_default_on_all_write_paths(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k, _ = await _table(
        client,
        h,
        [
            {"name": "Имя", "data_type": "text", "is_required": True, "description": "Кто звонил"},
            {"name": "Итог", "data_type": "select", "options": ["Новый", "Готов"], "default_value": "Новый"},
        ],
    )
    assert (await _row(client, h, tid, {})).status_code == 422
    row = (await _row(client, h, tid, {k["Имя"]: "А"})).json()
    assert row["values"][k["Итог"]] == "Новый"
    explicit = (await _row(client, h, tid, {k["Имя"]: "Б", k["Итог"]: None})).json()
    assert explicit["values"][k["Итог"]] is None
    url = f"{URL}/{tid}/rows/{row['id']}"
    assert (await client.patch(url, json={"values": {k["Имя"]: ""}}, headers=h)).status_code == 422
    cell = await client.patch(
        f"{TABLES}/uct_{tid}/{row['id']}/cells", json={"field": k["Имя"], "value": None}, headers=h
    )
    assert cell.status_code == 422, cell.text
    imported = await client.post(
        f"{URL}/{tid}/import",
        files={"file": ("f.csv", "Имя;Х\nВ;1\n;2\n".encode(), "text/csv")},
        data={"mapping": json.dumps({k["Имя"]: 0})},
        headers=h,
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["created"] == 1 and len(imported.json()["errors"]) == 1
    items = (await client.get(f"{TABLES}/uct_{tid}/rows", headers=h)).json()["items"]
    assert [i[k["Итог"]] for i in items] == ["Новый", None, "Новый"]
    meta = (await client.get(f"{TABLES}/uct_{tid}/meta", headers=h)).json()
    name = next(c for c in meta["columns"] if c["key"] == k["Имя"])
    assert name["required"] is True and name["description"] == "Кто звонил"


async def test_enabling_required_fills_empty_cells(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k, ids = await _table(client, h, [{"name": "A", "data_type": "text"}, {"name": "N", "data_type": "number"}])
    await _row(client, h, tid, {k["A"]: "x"})
    gone = (await _row(client, h, tid, {k["A"]: "y"})).json()
    await client.delete(f"{URL}/{tid}/rows/{gone['id']}", headers=h)
    col = f"{URL}/{tid}/columns/{ids['N']}"
    assert (await client.patch(col, json={"is_required": True}, headers=h)).status_code == 409
    assert (await client.patch(col, json={"is_required": True, "default_value": "abc"}, headers=h)).status_code == 422
    ok = await client.patch(col, json={"is_required": True, "default_value": "7"}, headers=h)
    assert ok.status_code == 200, ok.text
    items = (await client.get(f"{TABLES}/uct_{tid}/rows", headers=h)).json()["items"]
    assert [i[k["N"]] for i in items] == [7]
    restored = await client.post(f"{URL}/{tid}/rows/{gone['id']}/restore", headers=h)
    assert restored.status_code == 200 and restored.json()["values"][k["N"]] == 7
    added = await client.post(
        f"{URL}/{tid}/columns", json={"name": "B", "data_type": "text", "is_required": True}, headers=h
    )
    assert added.status_code == 409
    added = await client.post(
        f"{URL}/{tid}/columns",
        json={"name": "B", "data_type": "text", "is_required": True, "default_value": "да"},
        headers=h,
    )
    assert added.status_code == 201, added.text
    items = (await client.get(f"{TABLES}/uct_{tid}/rows", headers=h)).json()["items"]
    assert {i[added.json()["key"]] for i in items} == {"да"}


async def test_warn_mode(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k, ids = await _table(
        client,
        h,
        [
            {"name": "T", "data_type": "text", "max_length": 3, "is_unique": True, "check_mode": "warn"},
            {"name": "N", "data_type": "number", "max_value": 10},
        ],
    )
    assert (await _row(client, h, tid, {k["N"]: 11})).status_code == 422
    first = (await _row(client, h, tid, {k["T"]: "abcd"})).json()
    assert len(first["warnings"]) == 1
    second = await _row(client, h, tid, {k["T"]: "ABCD"})
    assert second.status_code == 201 and len(second.json()["warnings"]) == 2
    cell = await client.patch(
        f"{TABLES}/uct_{tid}/{first['id']}/cells", json={"field": k["T"], "value": "zzzz"}, headers=h
    )
    assert cell.status_code == 200 and cell.json()["warnings"]
    paste = await client.post(
        f"{TABLES}/uct_{tid}/paste", json={"rows": [{"row_id": first["id"], "values": {k["T"]: "qqqq"}}]}, headers=h
    )
    assert paste.status_code == 200 and paste.json()["applied"] and paste.json()["warnings"], paste.text
    # обратно в «запрет» нельзя, пока есть нарушения
    col = f"{URL}/{tid}/columns/{ids['T']}"
    assert (await client.patch(col, json={"check_mode": "block"}, headers=h)).status_code == 409


async def test_duplicate_row(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k, _ = await _table(
        client,
        h,
        [
            {"name": "Код", "data_type": "text", "is_unique": True, "is_required": True},
            {"name": "Сумма", "data_type": "number"},
            {"name": "Дата", "data_type": "date"},
            {"name": "Флаг", "data_type": "boolean", "default_value": "true"},
        ],
    )
    source = (
        await _row(client, h, tid, {k["Код"]: "a", k["Сумма"]: 1.5, k["Дата"]: "2026-12-24", k["Флаг"]: None})
    ).json()
    url = f"{URL}/{tid}/rows/{source['id']}/duplicate"
    assert (await client.post(url, headers=h)).status_code == 422
    copy = await client.post(url, json={"values": {k["Код"]: "b"}}, headers=h)
    assert copy.status_code == 201, copy.text
    values = copy.json()["values"]
    assert values == {k["Код"]: "b", k["Сумма"]: 1.5, k["Дата"]: "2026-12-24", k["Флаг"]: None}
    assert (await client.post(f"{URL}/{tid}/rows/999999/duplicate", headers=h)).status_code == 404
    other = await _headers(client, world[2], "other")
    assert (await client.post(url, headers=other)).status_code == 403
