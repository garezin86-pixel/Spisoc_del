# tests/test_table_formula_types.py
"""Этап 7: логика, текст, даты, типы результата и формулы на формулы."""

import json
from datetime import timedelta

from src.services.table_filters import today_local
from tests.test_clients import _headers, world  # noqa: F401

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


async def _setup(client, h):
    columns = [
        {"name": "Сумма", "data_type": "number"},
        {"name": "Город", "data_type": "text"},
        {"name": "Срок", "data_type": "date"},
        {"name": "Закрыт", "data_type": "boolean"},
        {"name": "Звонок", "data_type": "datetime"},
    ]
    r = await client.post(URL, json={"name": "Ф", "visibility": "shared", "columns": columns}, headers=h)
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    k = {c["name"]: c["key"] for c in r.json()["columns"]}
    ids = {c["name"]: c["id"] for c in r.json()["columns"]}
    due = today_local() + timedelta(days=10)
    for values in (
        {
            k["Сумма"]: 2.5,
            k["Город"]: "  Харьков ",
            k["Срок"]: due.isoformat(),
            k["Закрыт"]: False,
            k["Звонок"]: "2026-12-31T23:30:00Z",
        },
        {k["Сумма"]: 100},
    ):
        assert (await client.post(f"{URL}/{tid}/rows", json={"values": values}, headers=h)).status_code == 201
    return tid, k, ids, due


async def _formula(client, h, tid, name, text):
    return await client.post(
        f"{URL}/{tid}/columns", json={"name": name, "data_type": "formula", "formula": text}, headers=h
    )


async def test_results_are_the_same_in_rows_filters_totals_and_export(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k, _ids, due = await _setup(client, h)
    formulas = {
        "флаг": 'IF(AND({Сумма} > 1; NOT({Закрыт})); "должен"; "ок")',
        "или": 'ЕСЛИ(ИЛИ({Сумма} > 50; {Закрыт}); "да"; "нет")',
        "склейка": 'CONCAT(TRIM({Город}); " {c1}: "; {Сумма}; " до "; {Срок})',
        "дни": "{Срок} - TODAY()",
        "плюс": "{Срок} + 5",
        "год": "YEAR({Звонок}) * 10000 + MONTH({Звонок}) * 100 + DAY({Звонок})",
        "мин": "MIN({Срок}; TODAY())",
        "двойная": "{дни} * 2",
    }
    keys = {}
    for name, text in formulas.items():
        r = await _formula(client, h, tid, name, text)
        assert r.status_code == 201, (name, r.text)
        keys[name] = r.json()["key"]
        assert r.json()["formula"] == text
    items = (await client.get(f"{TABLES}/uct_{tid}/rows", headers=h)).json()["items"]
    first, second = items
    assert first[keys["флаг"]] == "должен" and second[keys["флаг"]] is None
    assert first[keys["или"]] == "нет" and second[keys["или"]] is None
    assert first[keys["склейка"]] == f"Харьков {{c1}}: 2.5 до {due:%d.%m.%Y}"
    assert second[keys["склейка"]] == " {c1}: 100 до "
    assert (first[keys["дни"]], first[keys["двойная"]]) == (10, 20)
    assert first[keys["плюс"]] == (due + timedelta(days=5)).isoformat()
    assert first[keys["год"]] == 20270101, "полночь по Киеву уже наступила"
    assert first[keys["мин"]] == today_local().isoformat() and second[keys["мин"]] is None

    meta = (await client.get(f"{TABLES}/uct_{tid}/meta", headers=h)).json()
    types = {c["label"]: c["type"] for c in meta["columns"]}
    assert (types["флаг"], types["дни"], types["плюс"]) == ("text", "number", "date")

    async def count(field, op, value):
        flt = json.dumps([{"field": keys[field], "op": op, "value": value}])
        r = await client.get(f"{TABLES}/uct_{tid}/rows", params={"filters": flt}, headers=h)
        assert r.status_code == 200, r.text
        return r.json()["total"]

    assert await count("флаг", "eq", "должен") == 1
    assert await count("плюс", "gt", today_local().isoformat()) == 1
    assert await count("двойная", "gte", 20) == 1
    totals = await client.get(f"{TABLES}/uct_{tid}/totals", params={"columns": keys["двойная"]}, headers=h)
    assert totals.json()["columns"][keys["двойная"]]["sum"] == 20, totals.text
    params = {"format": "csv", "columns": f"{keys['флаг']},{keys['плюс']}"}
    export = await client.get(f"{TABLES}/uct_{tid}/export", params=params, headers=h)
    assert "должен" in export.text, export.text
    groups = await client.get(f"{TABLES}/uct_{tid}/groups", params={"group_by": keys["плюс"] + ":month"}, headers=h)
    assert groups.status_code == 200, groups.text
    sorted_rows = await client.get(
        f"{TABLES}/uct_{tid}/rows",
        params={"sort": json.dumps([{"field": keys["склейка"], "direction": "desc"}])},
        headers=h,
    )
    assert sorted_rows.status_code == 200, sorted_rows.text


async def test_errors_cycles_and_dependencies(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, _k, ids, _due = await _setup(client, h)
    for bad, fragment in (
        ("{Сумма} > 1", "условие"),
        ('{Сумма} + "a"', "позиция 11"),
        ("IF({Сумма}; 1; 2)", "нужно условие"),
        ('IF({Закрыт}; 1; "x")', "разные типы"),
        ("UPPER({Сумма})", "нужно текст"),
        ('"abc', "кавычка"),
        ("TODAY(1)", "аргументов 0"),
        ("{Нет} + 1", "нет в таблице"),
    ):
        r = await _formula(client, h, tid, "bad", bad)
        assert r.status_code == 422 and fragment in r.text, (bad, r.text)
    a = (await _formula(client, h, tid, "A", "{Сумма} * 2")).json()
    b = (await _formula(client, h, tid, "B", "{A} + 1")).json()
    cycle = await client.patch(f"{URL}/{tid}/columns/{a['id']}", json={"formula": "{B} + 1"}, headers=h)
    assert cycle.status_code == 422 and "икл" in cycle.text, cycle.text
    retype = await client.patch(f"{URL}/{tid}/columns/{a['id']}", json={"formula": '"текст"&1'}, headers=h)
    assert retype.status_code == 422
    retype = await client.patch(f"{URL}/{tid}/columns/{a['id']}", json={"formula": "CONCAT({Сумма})"}, headers=h)
    assert retype.status_code == 422 and "«B»" in retype.text, retype.text
    assert (await client.delete(f"{URL}/{tid}/columns/{a['id']}", headers=h)).status_code == 409
    previous = "{B}"
    statuses = []
    for i in range(5):
        r = await _formula(client, h, tid, f"C{i}", f"{previous} + 1")
        statuses.append(r.status_code)
        previous = f"{{C{i}}}"
    assert statuses == [201, 201, 201, 422, 422], statuses
    convert = await client.post(f"{URL}/{tid}/columns/{ids['Сумма']}/convert", json={"data_type": "text"}, headers=h)
    assert convert.status_code == 409 and b["name"] in convert.text or "A" in convert.text, convert.text
