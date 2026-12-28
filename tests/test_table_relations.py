# tests/test_table_relations.py
"""Этап 10: связи между своими таблицами, значения по ним, обратные связи и доступ."""

import json

from tests.test_clients import _headers, world  # noqa: F401

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


async def _table(client, h, name, columns, visibility="shared"):
    r = await client.post(URL, json={"name": name, "visibility": visibility, "columns": columns}, headers=h)
    assert r.status_code == 201, r.text
    d = r.json()
    return d["id"], {c["name"]: c["key"] for c in d["columns"]}, {c["name"]: c["id"] for c in d["columns"]}


async def _row(client, h, tid, values):
    r = await client.post(f"{URL}/{tid}/rows", json={"values": values}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _column(client, h, tid, body):
    return await client.post(f"{URL}/{tid}/columns", json=body, headers=h)


async def _setup(client, h, target_visibility="shared"):
    """Заказы (2 записи) и платежи, которые на них ссылаются."""
    orders, ok, oid = await _table(
        client,
        h,
        "Заказы",
        [{"name": "Номер", "data_type": "text"}, {"name": "Сумма", "data_type": "number"}],
        target_visibility,
    )
    a = await _row(client, h, orders, {ok["Номер"]: "A-1", ok["Сумма"]: 100})
    b = await _row(client, h, orders, {ok["Номер"]: "B-2", ok["Сумма"]: 50})
    pays, pk, pid = await _table(client, h, "Платежи", [{"name": "Кто", "data_type": "text"}])
    rel = await _column(
        client, h, pays, {"name": "Заказы", "data_type": "relation", "relation": {"table_id": orders, "multiple": True}}
    )
    assert rel.status_code == 201, rel.text
    one = await _column(client, h, pays, {"name": "Заказ", "data_type": "relation", "relation": {"table_id": orders}})
    keys = {"Кто": pk["Кто"], "Заказы": rel.json()["key"], "Заказ": one.json()["key"]}
    ids = {"Заказы": rel.json()["id"], "Заказ": one.json()["id"]}
    for name, function, target, relation in (
        ("Кол-во", "count", None, "Заказы"),
        ("Итого", "sum", oid["Сумма"], "Заказы"),
        ("Номера", "value", oid["Номер"], "Заказы"),
        ("Сумма заказа", "value", oid["Сумма"], "Заказ"),
    ):
        lookup = {"relation_column_id": ids[relation], "function": function, "target_column_id": target}
        r = await _column(client, h, pays, {"name": name, "data_type": "lookup", "lookup": lookup})
        assert r.status_code == 201, (name, r.text)
        keys[name] = r.json()["key"]
    return orders, pays, keys, ids, oid, (a, b)


async def _rows(client, h, tid, **params):
    r = await client.get(f"{TABLES}/uct_{tid}/rows", params=params, headers=h)
    assert r.status_code == 200, r.text
    return r.json()["items"]


async def test_values_filters_totals_export_and_backlinks(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    orders, pays, k, ids, _oid, (a, b) = await _setup(client, h)
    first = await _row(client, h, pays, {k["Кто"]: "x", k["Заказы"]: [a, b], k["Заказ"]: [b]})
    await _row(client, h, pays, {k["Кто"]: "y"})
    one, two = await _rows(client, h, pays)
    assert one[k["Заказы"]] == [a, b] and set(one[k["Заказы"] + "_name"].split(", ")) == {"A-1", "B-2"}
    assert (one[k["Кол-во"]], one[k["Итого"]], one[k["Сумма заказа"]]) == (2, 150, 50)
    assert set(one[k["Номера"]].split(", ")) == {"A-1", "B-2"}
    assert (two[k["Кол-во"]], two[k["Итого"]], two[k["Заказы"]]) == (0, None, [])

    flt = json.dumps([{"field": k["Заказы"], "op": "contains", "value": "B-2"}])
    assert [r[k["Кто"]] for r in await _rows(client, h, pays, filters=flt)] == ["x"]
    empty = json.dumps([{"field": k["Заказы"], "op": "is_null"}])
    assert [r[k["Кто"]] for r in await _rows(client, h, pays, filters=empty)] == ["y"]
    await _rows(client, h, pays, sort=json.dumps([{"field": k["Заказы"], "direction": "asc"}]))
    totals = await client.get(f"{TABLES}/uct_{pays}/totals", params={"columns": k["Итого"]}, headers=h)
    assert totals.json()["columns"][k["Итого"]]["sum"] == 150, totals.text
    export = await client.get(
        f"{TABLES}/uct_{pays}/export", params={"format": "csv", "columns": k["Заказы"]}, headers=h
    )
    assert "A-1" in export.text and "Заказы" in export.text, export.text

    links = (await client.get(f"{URL}/{pays}/rows/{first}/links", headers=h)).json()
    assert [(g["column_name"], len(g["items"])) for g in links["outgoing"]] == [("Заказы", 2), ("Заказ", 1)]
    back = (await client.get(f"{URL}/{orders}/rows/{b}/links", headers=h)).json()
    assert [(g["table_id"], g["items"][0]["id"]) for g in back["incoming"]] == [(pays, first), (pays, first)]
    options = await client.get(f"{URL}/{pays}/columns/{ids['Заказ']}/options", params={"search": "b-"}, headers=h)
    assert options.json() == [{"id": b, "label": "B-2"}], options.text

    # удаление записи не ломает ссылающиеся строки; восстановление возвращает связь
    assert (await client.delete(f"{URL}/{orders}/rows/{b}", headers=h)).status_code == 200
    one = (await _rows(client, h, pays))[0]
    assert (one[k["Заказы"] + "_name"], one[k["Кол-во"]], one[k["Итого"]]) == ("A-1", 1, 100)
    cell = f"{TABLES}/uct_{pays}/{first}/cells"
    kept = await client.patch(cell, json={"field": k["Заказы"], "value": [b]}, headers=h)
    assert kept.status_code == 200, "уже стоящая ссылка не перепроверяется: " + kept.text
    cleared = await client.patch(cell, json={"field": k["Заказы"], "value": None}, headers=h)
    assert cleared.status_code == 200 and cleared.json()["row"][k["Заказы"]] == []
    back = (await client.get(f"{URL}/{orders}/rows/{a}/links", headers=h)).json()
    assert back["incoming"] == []


async def test_validation(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    orders, pays, k, ids, oid, (a, b) = await _setup(client, h)
    row = await _row(client, h, pays, {k["Кто"]: "x"})
    cell = f"{TABLES}/uct_{pays}/{row}/cells"
    for field, value in (("Заказ", [a, b]), ("Заказы", [999999]), ("Заказы", "abc"), ("Кол-во", 1)):
        r = await client.patch(cell, json={"field": k[field], "value": value}, headers=h)
        assert r.status_code == 422, (field, value, r.text)
    for body in (
        {"name": "z", "data_type": "relation"},
        {"name": "z", "data_type": "relation", "relation": {"table_id": orders, "label_column_id": oid["Сумма"]}},
        {"name": "z", "data_type": "lookup", "lookup": {"relation_column_id": 999999, "function": "count"}},
        {
            "name": "z",
            "data_type": "lookup",
            "lookup": {"relation_column_id": ids["Заказы"], "function": "value", "target_column_id": oid["Сумма"]},
        },
    ):
        r = await _column(client, h, pays, body)
        assert r.status_code == 422, (body, r.text)
    assert (await client.delete(f"{URL}/{pays}/columns/{ids['Заказы']}", headers=h)).status_code == 409


async def test_link_does_not_reveal_hidden_table(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    other = await _headers(client, world[2], "other")
    orders, pays, k, ids, _oid, (a, b) = await _setup(client, h, target_visibility="private")
    row = await _row(client, h, pays, {k["Кто"]: "x", k["Заказы"]: [a]})
    seen = (await _rows(client, other, pays))[0]
    assert seen[k["Заказы"] + "_name"] == "нет доступа"
    assert (seen[k["Кол-во"]], seen[k["Итого"]], seen[k["Номера"]]) == (None, None, None)
    flt = json.dumps([{"field": k["Заказы"], "op": "contains", "value": "A-1"}])
    assert await _rows(client, other, pays, filters=flt) == []
    links = (await client.get(f"{URL}/{pays}/rows/{row}/links", headers=other)).json()
    assert links["outgoing"] == []
    options = await client.get(f"{URL}/{pays}/columns/{ids['Заказ']}/options", headers=other)
    assert options.status_code == 404, options.text
    # участник с правом правки, не видящий заказы, копирует строку: связь не копируется, отказа нет
    await client.patch(f"{URL}/{pays}", json={"visibility": "restricted"}, headers=h)
    members = await client.put(
        f"{URL}/{pays}/members", json={"members": [{"user_id": world[1]["other"], "can_edit": True}]}, headers=h
    )
    assert members.status_code == 200, members.text
    copy = await client.post(f"{URL}/{pays}/rows/{row}/duplicate", headers=other)
    assert copy.status_code == 201 and copy.json()["warnings"], copy.text
    assert copy.json()["values"][k["Заказы"]] in (None, [])


async def test_copy_keeps_links_and_self_relation_stays_inside(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    orders, pays, k, _ids, _oid, (a, b) = await _setup(client, h)
    await _row(client, h, pays, {k["Кто"]: "x", k["Заказы"]: [a, b]})
    copy = await client.post(f"{URL}/{pays}/copy", json={"name": "Копия", "with_data": True}, headers=h)
    assert copy.status_code == 201, copy.text
    total = next(c["key"] for c in copy.json()["columns"] if c["name"] == "Итого")
    assert (await _rows(client, h, copy.json()["id"]))[0][total] == 150

    tree, tk, _ = await _table(client, h, "Дерево", [{"name": "Имя", "data_type": "text"}])
    parent = await _column(
        client, h, tree, {"name": "Родитель", "data_type": "relation", "relation": {"table_id": tree}}
    )
    root = await _row(client, h, tree, {tk["Имя"]: "корень"})
    await _row(client, h, tree, {tk["Имя"]: "лист", parent.json()["key"]: [root]})
    copy = await client.post(f"{URL}/{tree}/copy", json={"name": "Дерево 2", "with_data": True}, headers=h)
    assert copy.status_code == 201, copy.text
    column = copy.json()["columns"][1]
    assert column["config"]["table_id"] == copy.json()["id"]
    rows = await _rows(client, h, copy.json()["id"])
    assert rows[1][column["key"]] == [rows[0]["_id"]] and rows[1][column["key"] + "_name"] == "корень"
