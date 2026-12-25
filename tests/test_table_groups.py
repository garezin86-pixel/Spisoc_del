# tests/test_table_groups.py
"""Этап 4: группировка по 1–3 колонкам с агрегатами и строками групп."""

import json

from tests.test_clients import _headers, world  # noqa: F401

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


async def _setup(client, h):
    columns = [
        {"name": "Статус", "data_type": "select", "options": ["А", "Б"]},
        {"name": "Дата", "data_type": "date"},
        {"name": "Сумма", "data_type": "number"},
        {"name": "Код", "data_type": "text"},
    ]
    r = await client.post(URL, json={"name": "Группы", "visibility": "shared", "columns": columns}, headers=h)
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    k = {c["name"]: c["key"] for c in r.json()["columns"]}
    double = await client.post(
        f"{URL}/{tid}/columns",
        json={"name": "Дважды", "data_type": "formula", "formula": "{Сумма} * 2"},
        headers=h,
    )
    k["Дважды"] = double.json()["key"]
    rows = [
        ("А", "2026-11-01", 10, "x"),
        ("А", "2026-12-24", 20, "y"),
        ("Б", "2026-12-25", 5, "x"),
        ("Б", None, None, "x"),
        (None, "2025-01-31", 100, "y"),
    ]
    for status, day, amount, code in rows:
        values = {k["Статус"]: status, k["Дата"]: day, k["Сумма"]: amount, k["Код"]: code}
        assert (await client.post(f"{URL}/{tid}/rows", json={"values": values}, headers=h)).status_code == 201
    return tid, k


async def _groups(client, h, tid, group_by, path=None, **extra):
    params = {"group_by": group_by, **extra}
    if path is not None:
        params["path"] = json.dumps(path)
    r = await client.get(f"{TABLES}/uct_{tid}/groups", params=params, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def test_levels_aggregates_and_rows(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k = await _setup(client, h)
    cols = f"{k['Сумма']},{k['Дважды']}"
    top = await _groups(client, h, tid, f"{k['Статус']},{k['Дата']}:month", columns=cols)
    assert [(g["label"], g["count"]) for g in top["items"]] == [("А", 2), ("Б", 2), (None, 1)]
    # приёмка: сумма итогов групп равна общему итогу
    for key in (k["Сумма"], k["Дважды"]):
        assert sum(g["columns"][key]["sum"] or 0 for g in top["items"]) == top["total"]["columns"][key]["sum"]
    first = top["items"][0]["columns"][k["Сумма"]]
    assert (first["count"], first["avg"], first["min"], first["max"]) == (2, 15, 10, 20)
    inner = await _groups(client, h, tid, f"{k['Статус']},{k['Дата']}:month", path=["Б"], columns=cols)
    assert [(g["label"], g["key"]) for g in inner["items"]] == [("12.2026", 202612), (None, None)]
    rows = await client.get(
        f"{TABLES}/uct_{tid}/rows",
        params={"group_by": f"{k['Статус']},{k['Дата']}:month", "group_path": json.dumps(["Б", None])},
        headers=h,
    )
    assert rows.status_code == 200, rows.text
    assert [i[k["Код"]] for i in rows.json()["items"]] == ["x"] and rows.json()["total"] == 1
    years = await _groups(client, h, tid, f"{k['Дата']}:year", columns=cols)
    assert [(g["label"], g["count"]) for g in years["items"]] == [("2025", 1), ("2026", 3), (None, 1)]


async def test_filters_apply_and_bad_requests(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    tid, k = await _setup(client, h)
    flt = json.dumps([{"field": k["Код"], "op": "eq", "value": "x"}])
    top = await _groups(client, h, tid, k["Статус"], columns=k["Сумма"], filters=flt)
    assert top["total"]["count"] == 3 and top["total"]["columns"][k["Сумма"]]["sum"] == 15
    s, d = k["Статус"], k["Дата"]
    for params in (
        {"group_by": k["Сумма"]},
        {"group_by": f"{s},{s}"},
        {"group_by": f"{s}:month"},
        {"group_by": f"{d}:week"},
        {"group_by": "нет"},
        {"group_by": s, "path": json.dumps(["А", "лишний"])},
        {"group_by": s, "path": "{"},
    ):
        r = await client.get(f"{TABLES}/uct_{tid}/groups", params=params, headers=h)
        assert r.status_code == 422, (params, r.text)


async def test_tasks_and_currencies(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    for title in ("a", "b"):
        assert (await client.post("/api/tasks", json={"title": title}, headers=h)).status_code == 201
    r = await client.get(f"{TABLES}/tasks/groups", params={"group_by": "status,created_at:day,user_name"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["items"][0]["label"] == "Новые" and r.json()["items"][0]["count"] == 2
    deals = await client.get(
        f"{TABLES}/deals/groups", params={"group_by": "owner_name", "columns": "amount"}, headers=h
    )
    assert deals.status_code == 200, deals.text
