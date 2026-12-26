# tests/test_table_new_types.py
"""Этап 6: новые типы колонок и смена типа."""

import io
import json

from tests.test_clients import _headers, world  # noqa: F401

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


async def _table(client, h, columns):
    r = await client.post(URL, json={"name": "Типы", "visibility": "shared", "columns": columns}, headers=h)
    assert r.status_code == 201, r.text
    d = r.json()
    return d["id"], {c["name"]: c["key"] for c in d["columns"]}, {c["name"]: c["id"] for c in d["columns"]}


COLUMNS = [
    {"name": "Заметка", "data_type": "long_text"},
    {"name": "Цена", "data_type": "money", "currency": "USD", "min_value": 0},
    {"name": "Доля", "data_type": "percent"},
    {"name": "Звонок", "data_type": "datetime"},
    {"name": "Метки", "data_type": "multiselect", "options": ["A", "AB", "B"]},
    {"name": "Почта", "data_type": "email", "is_unique": True},
    {"name": "Тел", "data_type": "phone"},
    {"name": "Сайт", "data_type": "url"},
]


async def _row(client, h, tid, values):
    return await client.post(f"{URL}/{tid}/rows", json={"values": values}, headers=h)


async def _rows(client, h, tid, **params):
    r = await client.get(f"{TABLES}/uct_{tid}/rows", params=params, headers=h)
    assert r.status_code == 200, r.text
    return r.json()["items"]


async def test_values_validation_filters_and_export(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k, _ = await _table(client, h, COLUMNS)
    long_value = "".join(chr(1040 + (i * 37) % 60) for i in range(9000))  # плохо сжимается: проверка индекса
    values = {
        k["Заметка"]: long_value,
        k["Цена"]: 10.5,
        k["Доля"]: 15,
        k["Звонок"]: "2026-12-25T10:30:00Z",
        k["Метки"]: ["B", "A"],
        k["Почта"]: "a@b.ua",
        k["Тел"]: "+38 (050) 123-45-67",
        k["Сайт"]: "example.com/a",
    }
    created = await _row(client, h, tid, values)
    assert created.status_code == 201, created.text
    got = created.json()["values"]
    assert got[k["Метки"]] == ["A", "B"] and got[k["Сайт"]] == "https://example.com/a"
    await _row(client, h, tid, {k["Метки"]: ["AB"], k["Цена"]: 2})
    for key, bad in (
        ("Цена", -1),
        ("Почта", "не почта"),
        ("Почта", "A@B.UA"),
        ("Тел", "abc"),
        ("Сайт", "javascript:alert(1)"),
        ("Сайт", "data:text/html,x"),
        ("Метки", ["нет"]),
        ("Звонок", "завтра"),
    ):
        r = await _row(client, h, tid, {k[key]: bad})
        assert r.status_code in (409, 422), (key, bad, r.text)

    def flt(field, op, value=None):
        return json.dumps([{"field": k[field], "op": op, "value": value}])

    async def prices(**params):
        return [i[k["Цена"]] for i in await _rows(client, h, tid, **params)]

    assert await prices(filters=flt("Метки", "in", ["A"])) == [10.5]  # «A» не совпадает с «AB»
    assert await prices(filters=flt("Метки", "not_in", ["A"])) == [2]
    assert await prices(filters=flt("Цена", "gt", 5)) == [10.5]
    assert await prices(filters=flt("Звонок", "between", ["2026-12-25", "2026-12-25"])) == [10.5]
    assert await prices(sort=json.dumps([{"field": k["Цена"], "direction": "asc"}])) == [2, 10.5]
    meta = (await client.get(f"{TABLES}/uct_{tid}/meta", headers=h)).json()
    by_key = {c["key"]: c for c in meta["columns"]}
    assert (by_key[k["Цена"]]["type"], by_key[k["Цена"]]["format"], by_key[k["Цена"]]["currency"]) == (
        "number",
        "money",
        "USD",
    )
    assert by_key[k["Метки"]]["type"] == "multiselect"
    params = {"format": "csv", "columns": f"{k['Метки']},{k['Звонок']}"}
    export = await client.get(f"{TABLES}/uct_{tid}/export", params=params, headers=h)
    assert "A, B" in export.text and "25.12.2026 12:30" in export.text, export.text
    cell = await client.patch(
        f"{TABLES}/uct_{tid}/{created.json()['id']}/cells", json={"field": k["Метки"], "value": ["AB"]}, headers=h
    )
    assert cell.status_code == 200 and cell.json()["row"][k["Метки"]] == ["AB"], cell.text
    history = await client.get(
        f"{TABLES}/uct_{tid}/{created.json()['id']}/history", params={"field": k["Метки"]}, headers=h
    )
    assert history.status_code == 200 and history.json()["items"][0]["new"] == "AB", history.text


async def test_import_new_types(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k, _ = await _table(client, h, COLUMNS)
    text = "Цена;Доля;Звонок;Метки;Сайт\n1 200,50 грн;15%;25.12.2026 10:30;a, b;example.com\n3;x;нет;Я;ftp://x.y\n"
    mapping = {k[n]: i for i, n in enumerate(["Цена", "Доля", "Звонок", "Метки", "Сайт"])}
    r = await client.post(
        f"{URL}/{tid}/import",
        files={"file": ("f.csv", io.BytesIO(text.encode()), "text/csv")},
        data={"mapping": json.dumps(mapping)},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2 and len(r.json()["warnings"]) == 4, r.text
    first = (await _rows(client, h, tid))[0]
    assert (first[k["Цена"]], first[k["Доля"]], first[k["Метки"]]) == (1200.5, 15, ["A", "B"])


async def test_convert_type_reports_before_changing(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k, ids = await _table(client, h, [{"name": "V", "data_type": "text", "max_length": 20}])
    for value in ("10", "2,5", "abc"):
        await _row(client, h, tid, {k["V"]: value})
    url = f"{URL}/{tid}/columns/{ids['V']}/convert"
    report = await client.post(url, json={"data_type": "number"}, headers=h)
    assert report.status_code == 200, report.text
    body = report.json()
    assert (body["total"], body["converted"], body["failed"], body["applied"]) == (3, 2, 1, False)
    assert body["examples"][0]["value"] == "abc" and body["resets"]
    assert [i[k["V"]] for i in await _rows(client, h, tid)] == ["10", "2,5", "abc"]
    refused = await client.post(url, json={"data_type": "number", "dry_run": False}, headers=h)
    assert refused.status_code == 409
    done = await client.post(url, json={"data_type": "number", "dry_run": False, "confirm_loss": True}, headers=h)
    assert done.status_code == 200 and done.json()["applied"], done.text
    assert [i[k["V"]] for i in await _rows(client, h, tid)] == [10, 2.5, None]
    back = await client.post(url, json={"data_type": "multiselect", "dry_run": False}, headers=h)
    assert back.status_code == 200, back.text
    assert [i[k["V"]] for i in await _rows(client, h, tid)] == [["10"], ["2.5"], []]
    other = await _headers(client, world[2], "other")
    assert (await client.post(url, json={"data_type": "text"}, headers=other)).status_code == 403
    assert (await client.post(url, json={"data_type": "client"}, headers=h)).status_code == 422
