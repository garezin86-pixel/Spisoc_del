# tests/test_table_filter_tree.py
"""Фильтры AND/OR с вложенными группами и новые операции."""

import json
from datetime import date, timedelta

from src.services.table_filters import relative_range, today_local
from tests.test_clients import _headers, world  # noqa: F401

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


def cond(field, op, value=None):
    return {"field": field, "op": op, "value": value}


def group(op, *items):
    return {"op": op, "items": list(items)}


async def _setup(client, h):
    columns = [
        {"name": "Статус", "data_type": "select", "options": ["Активный", "Новый", "Архив"]},
        {"name": "Сумма", "data_type": "number"},
        {"name": "Кто", "data_type": "text"},
        {"name": "Дата", "data_type": "date"},
    ]
    r = await client.post(URL, json={"name": "Дерево", "visibility": "shared", "columns": columns}, headers=h)
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    k = {c["name"]: c["key"] for c in r.json()["columns"]}
    today = today_local()
    rows = [
        ("Активный", 20000, "Пётр", today),
        ("Активный", 5000, "Иван", today - timedelta(days=400)),
        ("Новый", 1, "Иван", None),
        ("Новый", 2, "Пётр", None),
        (None, 50000, "100% Иван", None),
    ]
    for status, amount, who, day in rows:
        values = {k["Статус"]: status, k["Сумма"]: amount, k["Кто"]: who, k["Дата"]: day and day.isoformat()}
        assert (await client.post(f"{URL}/{tid}/rows", json={"values": values}, headers=h)).status_code == 201
    return tid, k


async def _sums(client, h, tid, k, filters):
    r = await client.get(f"{TABLES}/uct_{tid}/rows", params={"filters": json.dumps(filters)}, headers=h)
    assert r.status_code == 200, r.text
    return sorted(i[k["Сумма"]] for i in r.json()["items"])


async def test_tree_in_rows_totals_export_and_search(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k = await _setup(client, h)
    tree = group(
        "or",
        group("and", cond(k["Статус"], "eq", "Активный"), cond(k["Сумма"], "gt", 10000)),
        group("and", cond(k["Статус"], "eq", "Новый"), cond(k["Кто"], "eq", "Иван")),
    )
    assert await _sums(client, h, tid, k, tree) == [1, 20000]
    query = {"filters": json.dumps(tree), "columns": k["Сумма"]}
    totals = await client.get(f"{TABLES}/uct_{tid}/totals", params=query, headers=h)
    assert totals.status_code == 200 and totals.json()["rows"] == 2
    export = await client.get(f"{TABLES}/uct_{tid}/export", params={**query, "format": "csv"}, headers=h)
    assert export.status_code == 200 and len(export.text.strip().splitlines()) == 3
    searched = await client.get(
        f"{TABLES}/uct_{tid}/rows", params={**query, "search": "пётр", "columns": k["Кто"]}, headers=h
    )
    assert searched.status_code == 200
    # удалённая строка не возвращается через ветку OR
    rows = (await client.get(f"{TABLES}/uct_{tid}/rows", headers=h)).json()["items"]
    gone = next(r["_id"] for r in rows if r[k["Сумма"]] == 1)
    assert (await client.delete(f"{URL}/{tid}/rows/{gone}", headers=h)).status_code == 200
    assert await _sums(client, h, tid, k, tree) == [20000]
    # плоский список по-прежнему «И», пустое дерево — без условий
    assert await _sums(client, h, tid, k, [cond(k["Статус"], "eq", "Активный")]) == [5000, 20000]
    assert len(await _sums(client, h, tid, k, group("or"))) == 4


async def test_new_operations(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k = await _setup(client, h)

    async def check(flt, expected):
        assert await _sums(client, h, tid, k, [flt]) == expected, flt

    await check(cond(k["Кто"], "starts_with", "100%"), [50000])
    await check(cond(k["Кто"], "ends_with", "ван"), [1, 5000, 50000])
    await check(cond(k["Статус"], "not_in", ["Новый"]), [5000, 20000, 50000])
    for op in ("today", "this_week", "this_month"):
        await check(cond(k["Дата"], op), [20000])
    today = today_local()
    await check(
        cond(k["Дата"], "between", [(today - timedelta(days=500)).isoformat(), today.isoformat()]), [5000, 20000]
    )


async def test_limits_and_saved_views(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k = await _setup(client, h)
    one = cond(k["Сумма"], "gt", 0)
    bad = [
        group("and", group("or", group("and", group("or", one)))),  # 4 уровня
        group("or", *[group("and", one, one, one) for _ in range(7)]),  # 21 условие
        group("or", group("and")),
        group("xor", one),
        group("or", cond("нет", "eq", 1)),
        [cond(k["Дата"], "between", ["2026-02-02", "2026-01-01"])],
    ]
    for filters in bad:
        r = await client.get(f"{TABLES}/uct_{tid}/rows", params={"filters": json.dumps(filters)}, headers=h)
        assert r.status_code == 422, filters

    tree = group("or", one, group("and", cond(k["Кто"], "eq", "Иван")))
    body = {"name": "Д", "source": f"uct_{tid}", "filters": tree}
    created = await client.post("/api/table-views", json=body, headers=h)
    assert created.status_code == 201, created.text
    assert created.json()["filters"]["items"][1]["op"] == "and"
    view_url = f"/api/table-views/{created.json()['id']}"
    renamed = await client.patch(view_url, json={"name": "Д2"}, headers=h)
    assert renamed.status_code == 200 and renamed.json()["filters"]["op"] == "or"
    flat = await client.patch(view_url, json={"filters": [one]}, headers=h)
    assert flat.json()["filters"] == [one]
    assert (await client.patch(view_url, json={"filters": bad[0]}, headers=h)).status_code == 422


def test_relative_ranges():
    assert relative_range("this_week", date(2026, 12, 24)) == (date(2026, 12, 21), date(2026, 12, 27))
    assert relative_range("this_month", date(2026, 12, 24)) == (date(2026, 12, 1), date(2026, 12, 31))
    assert relative_range("this_month", date(2028, 2, 10)) == (date(2028, 2, 1), date(2028, 2, 29))
