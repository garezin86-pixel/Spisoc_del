# ruff: noqa: F811  (фикстура world импортируется из test_clients и подставляется по имени аргумента)
# tests/test_table_column_rules.py
"""Запрет повторов, диапазон, поиск дубликатов, общие правила форматирования, IF / MIN / MAX."""

import json

from tests.test_clients import _headers, world  # noqa: F401

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


async def _table(client, h, columns, visibility="shared"):
    r = await client.post(URL, json={"name": "Проверки", "visibility": visibility, "columns": columns}, headers=h)
    assert r.status_code == 201, r.text
    data = r.json()
    return data["id"], {c["name"]: c["key"] for c in data["columns"]}, {c["name"]: c["id"] for c in data["columns"]}


async def _row(client, h, table_id, values):
    return await client.post(f"{URL}/{table_id}/rows", json={"values": values}, headers=h)


async def test_unique_and_range_on_create_update_restore(client, world):
    h = await _headers(client, world[2], "a_admin")
    tid, k, _ = await _table(
        client,
        h,
        [
            {"name": "ЛС", "data_type": "text", "is_unique": True},
            {"name": "Цена", "data_type": "number", "min_value": 0, "max_value": 100},
        ],
    )
    first = (await _row(client, h, tid, {k["ЛС"]: "Абв", k["Цена"]: 100})).json()
    assert (await _row(client, h, tid, {k["ЛС"]: "абв"})).status_code == 409
    assert (await _row(client, h, tid, {k["Цена"]: 101})).status_code == 422
    assert (await _row(client, h, tid, {k["Цена"]: -1})).status_code == 422
    second = (await _row(client, h, tid, {k["ЛС"]: "Где"})).json()
    url = f"{URL}/{tid}/rows/{second['id']}"
    assert (await client.patch(url, json={"values": {k["ЛС"]: "АБВ"}}, headers=h)).status_code == 409
    assert (await client.patch(url, json={"values": {k["ЛС"]: "где"}}, headers=h)).status_code == 200
    # правка ячейки через общий движок проходит те же проверки
    r = await client.patch(
        f"{TABLES}/uct_{tid}/{second['id']}/cells", json={"field": k["ЛС"], "value": "абв"}, headers=h
    )
    assert r.status_code == 409, r.text
    # удалённую строку не вернуть, если значение заняли
    assert (await client.delete(f"{URL}/{tid}/rows/{first['id']}", headers=h)).status_code == 200
    assert (await _row(client, h, tid, {k["ЛС"]: "абв"})).status_code == 201
    assert (await client.post(f"{URL}/{tid}/rows/{first['id']}/restore", headers=h)).status_code == 409


async def test_rules_cannot_be_enabled_over_bad_data_and_duplicates(client, world):
    h = await _headers(client, world[2], "a_admin")
    tid, k, ids = await _table(client, h, [{"name": "Имя", "data_type": "text"}, {"name": "N", "data_type": "number"}])
    for name, n in (("Иван", 5), ("иван", 500), ("Пётр", 1), (None, None)):
        assert (await _row(client, h, tid, {k["Имя"]: name, k["N"]: n})).status_code == 201
    col = f"{URL}/{tid}/columns"
    assert (await client.patch(f"{col}/{ids['Имя']}", json={"is_unique": True}, headers=h)).status_code == 409
    assert (await client.patch(f"{col}/{ids['N']}", json={"max_value": 100}, headers=h)).status_code == 409
    assert (await client.patch(f"{col}/{ids['Имя']}", json={"min_value": 1}, headers=h)).status_code == 422
    ok = await client.patch(f"{col}/{ids['N']}", json={"min_value": 0, "max_value": 1000}, headers=h)
    assert ok.json()["max_value"] == 1000
    cleared = await client.patch(f"{col}/{ids['N']}", json={"max_value": None}, headers=h)
    assert cleared.json()["max_value"] is None and cleared.json()["min_value"] == 0
    report = (await client.get(f"{URL}/{tid}/duplicates?columns={k['Имя']}", headers=h)).json()
    assert report["total_groups"] == 1 and report["total_rows"] == 2
    both = (await client.get(f"{URL}/{tid}/duplicates?columns={k['Имя']},{k['N']}", headers=h)).json()
    assert both["total_groups"] == 0
    assert (await client.get(f"{URL}/{tid}/duplicates?columns=c999", headers=h)).status_code == 422
    assert (
        await client.get(
            f"{URL}/{tid}/duplicates?columns={k['Имя']}", headers=await _headers(client, world[2], "other")
        )
    ).status_code == 200


async def test_import_skips_repeated_and_out_of_range_values(client, world):
    h = await _headers(client, world[2], "a_admin")
    tid, k, _ = await _table(
        client,
        h,
        [{"name": "ЛС", "data_type": "text", "is_unique": True}, {"name": "N", "data_type": "number", "max_value": 10}],
    )
    await _row(client, h, tid, {k["ЛС"]: "a1"})
    content = "ЛС;N\nA1;5\nb2;50\nB2;7\n".encode()
    r = await client.post(
        f"{URL}/{tid}/import",
        files={"file": ("f.csv", content, "text/csv")},
        data={"mapping": json.dumps({k["ЛС"]: 0, k["N"]: 1})},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 3 and len(r.json()["warnings"]) == 3


async def test_shared_format_rules(client, world):
    h, reader = await _headers(client, world[2], "a_admin"), await _headers(client, world[2], "other")
    tid, k, _ = await _table(client, h, [{"name": "N", "data_type": "number"}])
    url = f"{TABLES}/uct_{tid}/rules"
    rule = {"id": "r1", "column": k["N"], "op": "gt", "value": 5, "color": "red"}
    assert (await client.put(url, json={"rules": [rule]}, headers=h)).status_code == 200
    seen = (await client.get(url, headers=reader)).json()
    assert seen["can_edit"] is False and seen["rules"][0]["value"] == 5
    assert (await client.put(url, json={"rules": []}, headers=reader)).status_code == 403
    assert (await client.put(url, json={"rules": [{**rule, "column": "c999"}]}, headers=h)).status_code == 422
    assert (await client.put(url, json={"rules": []}, headers=h)).json()["rules"] == []


async def test_if_min_max_formulas(client, world):
    h = await _headers(client, world[2], "a_admin")
    tid, k, _ = await _table(client, h, [{"name": "A", "data_type": "number"}, {"name": "B", "data_type": "number"}])
    formulas = {
        "если": "ЕСЛИ({A} >= 10; {A} * 2; {B})",
        "мин": "MIN({A}; {B}; 7)",
        "макс": "MAX({A}; {B})",
    }
    keys = {}
    for name, text in formulas.items():
        r = await client.post(
            f"{URL}/{tid}/columns", json={"name": name, "data_type": "formula", "formula": text}, headers=h
        )
        assert r.status_code == 201, r.text
        keys[name] = r.json()["key"]
    for a, b in ((12, 3), (2, 9), (5, None)):
        await _row(client, h, tid, {k["A"]: a, k["B"]: b})
    items = (await client.get(f"{TABLES}/uct_{tid}/rows", headers=h)).json()["items"]
    assert [i[keys["если"]] for i in items] == [24, 9, None]
    assert [i[keys["мин"]] for i in items] == [3, 2, None]
    assert [i[keys["макс"]] for i in items] == [12, 9, None]
    meta = (await client.get(f"{TABLES}/uct_{tid}/meta", headers=h)).json()
    assert next(c for c in meta["columns"] if c["key"] == keys["мин"])["formula"] == "MIN({A}; {B}; 7)"
    for bad in ("IF({A}; 1; 2)", "MIN({A})", "{A} > 1"):
        r = await client.post(
            f"{URL}/{tid}/columns", json={"name": "x", "data_type": "formula", "formula": bad}, headers=h
        )
        assert r.status_code == 422, bad
