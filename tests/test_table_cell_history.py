# ruff: noqa: F811  (фикстура world импортируется из test_clients)
# tests/test_table_cell_history.py
"""История изменений ячейки: кто, когда и что поменял.

Главные риски: показать историю чужой компании или таблицы без прав, потерять тип значения (число стало строкой),
показать историю вычисляемой колонки как настоящую, перепутать порядок записей."""

import json

from tests.test_clients import _headers, world  # noqa: F401
from tests.test_custom_fields import _field, _put

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


def _col(name, data_type="text", **extra):
    return {"name": name, "data_type": data_type} | extra


async def _table(client, h, name="История"):
    columns = [
        _col("Название"),
        _col("Сумма", "number"),
        _col("Срок", "date"),
        _col("Готово", "boolean"),
        _col("Клиент", "client"),
    ]
    resp = await client.post(URL, json={"name": name, "columns": columns}, headers=h)
    assert resp.status_code == 201, resp.text
    table = resp.json()
    table["k"] = {c["name"]: c["key"] for c in table["columns"]}
    return table


async def _row(client, h, table, **by_name):
    values = {table["k"][n]: v for n, v in by_name.items()}
    resp = await client.post(f"{URL}/{table['id']}/rows", json={"values": values}, headers=h)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _set(client, h, source, row_id, field, value):
    """Правка ячейки так же, как из интерфейса: с актуальной версией строки."""
    page = await client.get(
        f"{TABLES}/{source}/rows",
        params={"filters": json.dumps([{"field": "id", "op": "eq", "value": row_id}])},
        headers=h,
    )
    version = page.json()["items"][0]["_version"]
    resp = await client.patch(
        f"{TABLES}/{source}/{row_id}/cells",
        json={"field": field, "value": value, "version": version},
        headers=h,
    )
    assert resp.status_code == 200, resp.text


async def _history(client, h, source, row_id, field, **params):
    return await client.get(f"{TABLES}/{source}/{row_id}/history", params={"field": field, **params}, headers=h)


# ─── Своя таблица ────────────────────────────────────────────────────────────────────────────────
async def test_history_lists_changes_newest_first_with_user_and_time(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _table(client, h)
    name = table["k"]["Название"]
    row = await _row(client, h, table, Название="Роутер")
    await _set(client, h, f"uct_{table['id']}", row, name, "Роутер Про")
    await _set(client, h, f"uct_{table['id']}", row, name, None)

    resp = await _history(client, h, f"uct_{table['id']}", row, name)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["supported"] is True and body["label"] == "Название"
    triples = [(i["action"], i["old"], i["new"]) for i in body["items"]]
    assert triples == [("update", "Роутер Про", None), ("update", "Роутер", "Роутер Про"), ("create", None, "Роутер")]
    assert {i["user_name"] for i in body["items"]} == {"owner"}
    assert all(i["at"] for i in body["items"])
    assert body["truncated"] is False


async def test_history_keeps_value_types_number_date_boolean(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _table(client, h)
    src = f"uct_{table['id']}"
    row = await _row(client, h, table, Сумма=100, Срок="2026-12-18", Готово=False)
    await _set(client, h, src, row, table["k"]["Сумма"], "250.5")
    await _set(client, h, src, row, table["k"]["Срок"], "2027-01-05")
    await _set(client, h, src, row, table["k"]["Готово"], True)

    money = (await _history(client, h, src, row, table["k"]["Сумма"])).json()["items"]
    assert (money[0]["old"], money[0]["new"]) == (100, 250.5)  # числа, а не строки «100.0000»
    assert isinstance(money[0]["new"], float) and isinstance(money[0]["old"], int)
    date_items = (await _history(client, h, src, row, table["k"]["Срок"])).json()["items"]
    assert (date_items[0]["old"], date_items[0]["new"]) == ("2026-12-18", "2027-01-05")
    done = (await _history(client, h, src, row, table["k"]["Готово"])).json()["items"]
    assert (done[0]["old"], done[0]["new"]) == (False, True)


async def test_unfilled_cell_has_empty_history_and_limit_truncates(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _table(client, h)
    src = f"uct_{table['id']}"
    row = await _row(client, h, table, Название="а")
    empty = (await _history(client, h, src, row, table["k"]["Срок"])).json()
    assert empty["supported"] is True and empty["items"] == []
    for text in ("б", "в", "г"):
        await _set(client, h, src, row, table["k"]["Название"], text)
    page = (await _history(client, h, src, row, table["k"]["Название"], limit=2)).json()
    assert [i["new"] for i in page["items"]] == ["г", "в"]
    assert page["truncated"] is True


async def test_link_values_come_with_names(client, world):
    _, ids, logins = world
    h = await _headers(client, logins, "owner")
    table = await _table(client, h)
    src = f"uct_{table['id']}"
    row = await _row(client, h, table, Название="x")
    await _set(client, h, src, row, table["k"]["Клиент"], ids["ca"])
    await _set(client, h, src, row, table["k"]["Клиент"], None)
    items = (await _history(client, h, src, row, table["k"]["Клиент"])).json()["items"]
    assert (items[0]["old"], items[0]["old_label"], items[0]["new"], items[0]["new_label"]) == (
        ids["ca"],
        "Ромашка",
        None,
        None,
    )
    assert (items[1]["new"], items[1]["new_label"]) == (ids["ca"], "Ромашка")


async def test_formula_column_has_no_history_and_says_why(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _table(client, h)
    formula = await client.post(
        f"{URL}/{table['id']}/columns", json=_col("Итого", "formula", formula="{Сумма} * 2"), headers=h
    )
    row = await _row(client, h, table, Сумма=5)
    body = (await _history(client, h, f"uct_{table['id']}", row, formula.json()["key"])).json()
    assert body["supported"] is False and "формул" in body["reason"] and body["items"] == []


async def test_deleted_row_keeps_its_history(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _table(client, h)
    src = f"uct_{table['id']}"
    row = await _row(client, h, table, Название="было")
    await _set(client, h, src, row, table["k"]["Название"], "стало")
    assert (await client.delete(f"{URL}/{table['id']}/rows/{row}", headers=h)).status_code == 200
    resp = await _history(client, h, src, row, table["k"]["Название"])
    assert resp.status_code == 200 and len(resp.json()["items"]) == 2


async def test_history_errors_and_isolation(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "owner")
    table = await _table(client, h)
    other = await _table(client, h, "Другая")
    src = f"uct_{table['id']}"
    row = await _row(client, h, table, Название="x")
    name = table["k"]["Название"]
    assert (await _history(client, h, src, row, "c999999")).status_code == 422  # неизвестная колонка
    assert (await _history(client, h, src, 999999, name)).status_code == 404  # неизвестная строка
    assert (
        await _history(client, h, f"uct_{other['id']}", row, other["k"]["Название"])
    ).status_code == 404  # строка чужой таблицы
    assert (await _history(client, h, "uct_999999", row, name)).status_code == 404
    stranger = await _headers(client, logins, "b_admin")  # другая компания
    assert (await _history(client, stranger, src, row, name)).status_code == 404
    assert (await client.get(f"{TABLES}/{src}/{row}/history", params={"field": name})).status_code in (401, 403)
    assert (await client.get(f"{TABLES}/{src}/{row}/history", headers=h)).status_code == 422  # field обязателен


# ─── CRM ───────────────────────────────────────────────────────────────────────────────────────────
async def test_crm_simple_field_history_for_manager(client, world):
    _, ids, logins = world
    hm = await _headers(client, logins, "a_manager")
    await _set(client, hm, "clients", ids["ca"], "name", "Ромашка плюс")
    await _set(client, hm, "clients", ids["ca"], "name", "Ромашка 3")
    body = (await _history(client, hm, "clients", ids["ca"], "name")).json()
    assert body["supported"] is True
    assert [(i["old"], i["new"]) for i in body["items"][:2]] == [
        ("Ромашка плюс", "Ромашка 3"),
        ("Ромашка", "Ромашка плюс"),
    ]
    assert body["items"][0]["user_name"] == "a_manager"


async def test_crm_history_rights_and_isolation(client, world):
    _, ids, logins = world
    hm = await _headers(client, logins, "a_manager")
    plain = await _headers(client, logins, "owner")
    assert (await _history(client, plain, "clients", ids["ca"], "name")).status_code == 403
    foreign = await _headers(client, logins, "b_admin")
    assert (await _history(client, foreign, "clients", ids["ca"], "name")).status_code == 404  # клиент другой компании
    assert (await _history(client, hm, "clients", 999999, "name")).status_code == 404
    assert (await _history(client, hm, "clients", ids["ca"], "нет такой")).status_code == 422
    assert (await _history(client, hm, "нет_такого_источника", ids["ca"], "name")).status_code == 404


async def test_crm_derived_columns_have_no_history(client, world):
    _, ids, logins = world
    hm = await _headers(client, logins, "a_manager")
    body = (await _history(client, hm, "clients", ids["ca"], "owner_name")).json()
    assert body["supported"] is False and body["items"] == [] and body["reason"]


async def test_custom_field_value_history(client, world):
    _, ids, logins = world
    hm = await _headers(client, logins, "a_manager")
    field = await _field(client, hm, "Лицевой счёт", "client", "text")
    key = f"cf_{field['id']}"
    assert (await _history(client, hm, "clients", ids["ca"], key)).json()["items"] == []  # значения ещё не было
    assert (await _put(client, hm, field["id"], ids["ca"], "111")).status_code == 200
    assert (await _put(client, hm, field["id"], ids["ca"], "222")).status_code == 200
    body = (await _history(client, hm, "clients", ids["ca"], key)).json()
    assert [(i["action"], i["old"], i["new"]) for i in body["items"]] == [
        ("update", "111", "222"),
        ("create", None, "111"),
    ]
    assert body["label"] == "Лицевой счёт"
