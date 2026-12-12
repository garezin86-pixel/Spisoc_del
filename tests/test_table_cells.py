# ruff: noqa: F811  (фикстура world импортируется из test_clients и подставляется по имени аргумента)
# tests/test_table_cells.py
"""Правка ячеек таблиц (Smart Tables, этап 5): один способ для клиентов, сделок, оборудования, своих полей и
самостоятельных таблиц.

Главные риски: правка в обход прав и проверок CRM, затирание чужой правки (версия строки), ложные конфликты при
правке «без изменений», запись в только читаемые колонки, утечка между компаниями.
"""

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from src.models.audit import AuditLog
from src.models.client import ClientModel
from tests.test_clients import _headers, world  # noqa: F401  (world — фикстура)
from tests.test_deal_items import _add_deal, _items_url, _stage_ids

TABLES = "/api/tables"
URL = "/api/user-custom-tables"


def _patch(client, h, source, row_id, field, value=None, version=None, **body):
    payload = {"field": field, "value": value} | ({"version": version} if version is not None else {}) | body
    return client.patch(f"{TABLES}/{source}/{row_id}/cells", json=payload, headers=h)


async def _row(client, h, source, row_id, *columns) -> dict:
    resp = await client.get(
        f"{TABLES}/{source}/rows",
        params={"columns": ",".join(columns), "filters": json.dumps([{"field": "id", "op": "eq", "value": row_id}])},
        headers=h,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["items"][0]


async def _field(client, h, name, entity_type="client", field_type="text", **extra) -> dict:
    resp = await client.post(
        "/api/custom-fields",
        json={"entity_type": entity_type, "name": name, "field_type": field_type, **extra},
        headers=h,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# ── клиенты: родные колонки ──────────────────────────────────────────────────
async def test_client_cell_edit_returns_row_and_is_audited(client, world):
    maker, ids, logins = world
    h = await _headers(client, logins, "owner")  # обычный пользователь, ответственный за клиента ca
    before = await _row(client, h, "clients", ids["ca"], "name", "phone")

    resp = await _patch(client, h, "clients", ids["ca"], "phone", "  +380501112233  ", before["_version"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["source"], body["id"], body["field"]) == ("clients", ids["ca"], "phone")
    assert body["row"]["phone"] == "+380501112233" and body["row"]["_id"] == ids["ca"]
    assert body["version"] == body["row"]["_version"] and body["version"] != before["_version"]

    shown = await _row(client, h, "clients", ids["ca"], "phone")
    assert shown["phone"] == "+380501112233" and shown["_version"] == body["version"]  # то же, что отдаёт таблица
    async with maker() as s:
        logs = (
            (
                await s.execute(
                    select(AuditLog).where(AuditLog.entity_type == "clients", AuditLog.entity_id == ids["ca"])
                )
            )
            .scalars()
            .all()
        )
    assert any(r.action.value == "update" and (r.new_values or {}).get("phone") == "+380501112233" for r in logs)

    cleared = await _patch(client, h, "clients", ids["ca"], "phone", None)  # null очищает необязательное поле
    assert cleared.status_code == 200 and cleared.json()["row"]["phone"] is None


async def test_client_cell_permissions_match_the_card(client, world):
    _, ids, logins = world
    owner_h = await _headers(client, logins, "owner")
    other_h = await _headers(client, logins, "other")
    manager_h = await _headers(client, logins, "a_manager")

    assert (await _patch(client, other_h, "clients", ids["ca"], "name", "Чужой")).status_code == 403  # не его клиент
    assert (await _patch(client, manager_h, "clients", ids["ca"], "name", "Менеджер")).status_code == 200
    assert (await _patch(client, owner_h, "clients", ids["ca"], "owner_id", ids["other"])).status_code == 403
    assert (await _row(client, owner_h, "clients", ids["ca"], "owner_id"))["owner_id"] == ids["owner"]  # не изменился

    moved = await _patch(client, manager_h, "clients", ids["ca"], "owner_id", ids["other"])
    assert moved.status_code == 200
    assert moved.json()["row"]["owner_id"] == ids["other"] and moved.json()["row"]["owner_name"] == "other"  # и подпись
    assert (await _patch(client, manager_h, "clients", ids["ca"], "owner_id", 99999)).status_code in (404, 422)
    freed = await _patch(client, manager_h, "clients", ids["ca"], "owner_id", None)
    assert freed.status_code == 200 and freed.json()["row"]["owner_name"] is None


async def test_client_cell_validation_and_read_only_columns(client, world):
    _, ids, logins = world
    h = await _headers(client, logins, "a_manager")
    cid = ids["ca"]

    for field, value in (
        ("name", ""),
        ("name", "   "),
        ("name", None),
        ("email", "не-почта"),
        ("client_type", "компания"),
        ("status", "unknown"),
        ("next_contact_at", "вчера"),
        ("phone", "9" * 60),
    ):
        resp = await _patch(client, h, "clients", cid, field, value)
        assert resp.status_code == 422, (field, value, resp.text)
    assert (await _patch(client, h, "clients", cid, "status", "inactive")).json()["row"]["status"] == "inactive"
    # дата следующего контакта не может быть в прошлом, поэтому берём дату от сегодняшней, а не фиксированную
    future = (date.today() + timedelta(days=30)).isoformat()
    assert (await _patch(client, h, "clients", cid, "next_contact_at", future)).json()["row"][
        "next_contact_at"
    ] == future
    assert (await _patch(client, h, "clients", cid, "name", "  Новое имя ")).json()["row"]["name"] == "Новое имя"

    assert (await _patch(client, h, "clients", cid, "no_such_column", "x")).status_code == 422
    for read_only in ("id", "created_at", "updated_at", "last_interaction_at", "owner_name"):
        resp = await _patch(client, h, "clients", cid, read_only, "x")
        assert resp.status_code == 422 and "только для чтения" in resp.json()["detail"], read_only
    assert (await client.patch(f"{TABLES}/clients/{cid}/cells", json={"value": 1}, headers=h)).status_code == 422
    assert (await _patch(client, h, "clients", 99999, "name", "X")).status_code == 404
    assert (await _patch(client, h, "no_such_source", cid, "name", "X")).status_code == 404

    maker = world[0]
    async with maker() as s:
        row = await s.get(ClientModel, cid)
        row.deleted_at = datetime.now(timezone.utc)
        await s.commit()
    assert (
        await _patch(client, h, "clients", cid, "name", "X")
    ).status_code == 404  # удалённого клиента править нельзя


# ── версия строки ────────────────────────────────────────────────────────────
async def test_row_version_protects_against_lost_updates(client, world):
    _, ids, logins = world
    owner_h = await _headers(client, logins, "owner")
    manager_h = await _headers(client, logins, "a_manager")
    cid = ids["ca"]
    opened = (await _row(client, owner_h, "clients", cid, "name", "phone"))["_version"]  # оба открыли таблицу

    first = await _patch(client, manager_h, "clients", cid, "phone", "111", opened)  # первый сохраняет
    assert first.status_code == 200 and first.json()["version"] != opened

    stale = await _patch(client, owner_h, "clients", cid, "name", "Перезапись", opened)  # второй — на старой версии
    assert stale.status_code == 409
    current = await _row(client, owner_h, "clients", cid, "name", "phone")
    assert current["phone"] == "111" and current["name"] != "Перезапись"  # правка первого цела, чужая не прошла

    again = await _patch(client, owner_h, "clients", cid, "name", "Перезапись", current["_version"])  # обновил — прошла
    assert again.status_code == 200 and again.json()["version"] != current["_version"]
    assert (
        await _patch(client, owner_h, "clients", cid, "name", "Без версии")
    ).status_code == 200  # без version — как есть
    assert (await _patch(client, owner_h, "clients", cid, "name", "X", "не дата")).status_code == 422


async def test_no_op_edit_keeps_version(client, world):
    _, ids, logins = world
    h = await _headers(client, logins, "a_manager")
    cid = ids["ca"]
    row = await _row(client, h, "clients", cid, "name")
    same = await _patch(client, h, "clients", cid, "name", row["name"], row["_version"])
    assert same.status_code == 200 and same.json()["version"] == row["_version"]  # ничего не менялось — версия прежняя
    # а значит, чужая правка, начатая на этой версии, не получит ложного конфликта
    assert (await _patch(client, h, "clients", cid, "phone", "5", row["_version"])).status_code == 200


# ── сделки ───────────────────────────────────────────────────────────────────
async def test_deal_cells(client, world):
    _, ids, logins = world
    owner_h = await _headers(client, logins, "owner")
    other_h = await _headers(client, logins, "other")
    manager_h = await _headers(client, logins, "a_manager")
    stages = await _stage_ids(client, manager_h)
    deal = await _add_deal(world, stages["Новая"], "a", "owner", title="Продажа")

    ok = await _patch(client, owner_h, "deals", deal, "title", "Продажа роутера")  # справочное поле: ответственный
    assert ok.status_code == 200 and ok.json()["row"]["title"] == "Продажа роутера"
    assert (await _patch(client, other_h, "deals", deal, "title", "Чужая")).status_code == 403
    assert (await _patch(client, owner_h, "deals", deal, "amount", 100)).status_code == 403  # процессное поле
    assert (await _patch(client, owner_h, "deals", deal, "owner_id", ids["other"])).status_code == 403

    amount = await _patch(client, manager_h, "deals", deal, "amount", "1500.50")
    assert amount.status_code == 200 and amount.json()["row"]["amount"] == 1500.5
    assert (await _patch(client, manager_h, "deals", deal, "currency", "USD")).json()["row"]["currency"] == "USD"
    day = await _patch(client, manager_h, "deals", deal, "expected_close_date", "2026-12-31")
    assert day.json()["row"]["expected_close_date"] == "2026-12-31"
    moved = await _patch(client, manager_h, "deals", deal, "owner_id", ids["other"])
    assert moved.json()["row"]["owner_name"] == "other" and moved.json()["row"]["owner_id"] == ids["other"]

    for field, value in (
        ("amount", -5),
        ("amount", "abc"),
        ("currency", "XXX"),
        ("title", ""),
        ("expected_close_date", "x"),
    ):
        assert (await _patch(client, manager_h, "deals", deal, field, value)).status_code == 422, (field, value)
    for read_only in ("client_name", "stage_name", "stage_kind", "closed_at", "client_type", "owner_name"):
        assert (await _patch(client, manager_h, "deals", deal, read_only, "x")).status_code == 422, read_only

    version = (await _row(client, manager_h, "deals", deal, "title"))["_version"]
    assert (await _patch(client, manager_h, "deals", deal, "title", "A", version)).status_code == 200
    assert (await _patch(client, manager_h, "deals", deal, "title", "B", version)).status_code == 409  # версия устарела

    won = await _add_deal(
        world,
        stages["Успех"],
        "a",
        "owner",
        amount=Decimal("500"),
        currency="UAH",
        closed_at=datetime.now(timezone.utc),
    )
    assert (
        await _patch(client, manager_h, "deals", won, "amount", None)
    ).status_code == 422  # у выигранной сумма обязательна
    assert (await _row(client, manager_h, "deals", won, "amount"))["amount"] == 500.0


# ── оборудование сделки ──────────────────────────────────────────────────────
async def test_deal_item_cells(client, world):
    _, _, logins = world
    owner_h = await _headers(client, logins, "owner")
    manager_h = await _headers(client, logins, "a_manager")
    stages = await _stage_ids(client, manager_h)
    deal = await _add_deal(world, stages["Новая"], "a", "owner", title="Продажа")
    item = (await client.post(_items_url(deal), json={"name": "Роутер", "price": 100}, headers=owner_h)).json()
    iid = item["id"]

    renamed = await _patch(client, owner_h, "deal_items", iid, "name", "  Роутер X  ")
    assert renamed.status_code == 200 and renamed.json()["row"]["name"] == "Роутер X"
    priced = await _patch(client, owner_h, "deal_items", iid, "price", "99.5")
    assert priced.json()["row"]["price"] == 99.5
    assert (await _patch(client, owner_h, "deal_items", iid, "price", None)).json()["row"]["price"] is None
    for field, value in (("name", ""), ("name", None), ("price", -1), ("price", "abc")):
        assert (await _patch(client, owner_h, "deal_items", iid, field, value)).status_code == 422, (field, value)
    for read_only in ("deal_title", "client_name", "owner_name", "stage_kind", "currency", "closed_at"):
        assert (await _patch(client, owner_h, "deal_items", iid, read_only, "x")).status_code == 422, read_only

    version = (await _row(client, owner_h, "deal_items", iid, "name"))["_version"]
    assert (await _patch(client, owner_h, "deal_items", iid, "name", "A", version)).status_code == 200
    assert (await _patch(client, owner_h, "deal_items", iid, "name", "B", version)).status_code == 409

    closed = await _add_deal(
        world, stages["Успех"], "a", "owner", amount=Decimal("5"), closed_at=datetime.now(timezone.utc)
    )
    closed_item = (await client.post(_items_url(closed), json={"name": "Роутер"}, headers=manager_h)).json()["id"]
    assert (await _patch(client, owner_h, "deal_items", closed_item, "name", "X")).status_code == 403  # закрытая сделка
    assert (await _patch(client, manager_h, "deal_items", closed_item, "name", "X")).status_code == 200
    assert (await _patch(client, manager_h, "deal_items", 99999, "name", "X")).status_code == 404


# ── свои поля ────────────────────────────────────────────────────────────────
async def test_custom_field_cells(client, world):
    _, ids, logins = world
    manager_h = await _headers(client, logins, "a_manager")
    owner_h = await _headers(client, logins, "owner")
    other_h = await _headers(client, logins, "other")
    ls = await _field(client, manager_h, "ЛС")
    points = await _field(client, manager_h, "Баллы", field_type="number")
    tariff = await _field(client, manager_h, "Тариф", field_type="select", options=["Старт", "Премиум"])
    vip = await _field(client, manager_h, "VIP", field_type="boolean")
    key = {f["name"]: f"cf_{f['id']}" for f in (ls, points, tariff, vip)}
    cid = ids["ca"]

    first = await _patch(client, owner_h, "clients", cid, key["ЛС"], " 123456 ")  # ответственный правит своё поле
    assert first.status_code == 200, first.text
    assert first.json()["row"][key["ЛС"]] == "123456"
    opened = (await _row(client, owner_h, "clients", cid, key["ЛС"]))["_version"]
    assert opened == first.json()["version"]  # версия записи отражает правку своего поля

    # две правки одной записи: вторая на старой версии получает 409, значение первой цело
    second = await _patch(client, manager_h, "clients", cid, key["Баллы"], "12.5", opened)
    assert second.status_code == 200 and second.json()["row"][key["Баллы"]] == 12.5
    assert second.json()["version"] != opened
    stale = await _patch(client, owner_h, "clients", cid, key["ЛС"], "999999", opened)
    assert stale.status_code == 409
    assert (await _row(client, owner_h, "clients", cid, key["ЛС"]))[key["ЛС"]] == "123456"

    # правка «без изменений» версию не трогает
    version = (await _row(client, owner_h, "clients", cid, key["ЛС"]))["_version"]
    same = await _patch(client, owner_h, "clients", cid, key["ЛС"], "123456", version)
    assert same.status_code == 200 and same.json()["version"] == version
    assert (await _patch(client, owner_h, "clients", cid, key["Тариф"], "Премиум", version)).status_code == 200

    # отказы не меняют версию записи
    version = (await _row(client, owner_h, "clients", cid, key["ЛС"]))["_version"]
    assert (await _patch(client, owner_h, "clients", cid, key["Тариф"], "Нет такого", version)).status_code == 422
    assert (await _patch(client, owner_h, "clients", cid, key["Баллы"], "abc", version)).status_code == 422
    assert (await _patch(client, other_h, "clients", cid, key["ЛС"], "X", version)).status_code == 403
    assert (
        await _patch(client, owner_h, "clients", cid, key["VIP"], "да", version)
    ).status_code == 422  # нужно true/false
    assert (await _row(client, owner_h, "clients", cid, key["ЛС"]))["_version"] == version

    assert (await _patch(client, owner_h, "clients", cid, key["VIP"], True)).json()["row"][key["VIP"]] is True
    cleared = await _patch(client, owner_h, "clients", cid, key["ЛС"], None)
    assert cleared.status_code == 200 and cleared.json()["row"][key["ЛС"]] is None

    deleted = await client.delete(f"/api/custom-fields/{ls['id']}", headers=manager_h)
    assert deleted.status_code == 200
    assert (await _patch(client, owner_h, "clients", cid, key["ЛС"], "1")).status_code == 422  # колонки больше нет


async def test_custom_fields_of_deals_and_linked_columns(client, world):
    _, ids, logins = world
    manager_h = await _headers(client, logins, "a_manager")
    owner_h = await _headers(client, logins, "owner")
    stages = await _stage_ids(client, manager_h)
    deal = await _add_deal(world, stages["Новая"], "a", "owner", title="Продажа")
    result = await _field(client, manager_h, "Результат", entity_type="deal")
    client_ls = await _field(client, manager_h, "ЛС", entity_type="client")

    ok = await _patch(client, owner_h, "deals", deal, f"cf_{result['id']}", "Согласился")
    assert ok.status_code == 200 and ok.json()["row"][f"cf_{result['id']}"] == "Согласился"
    assert (
        await _patch(client, owner_h, "deals", deal, f"cf_{client_ls['id']}", "1")
    ).status_code == 422  # поле клиента: чтение
    item = (await client.post(_items_url(deal), json={"name": "Роутер"}, headers=manager_h)).json()["id"]
    assert (await _patch(client, manager_h, "deal_items", item, f"cf_{result['id']}", "x")).status_code == 422
    # поле клиента нельзя править и из таблицы клиентов под полем сделки
    assert (await _patch(client, manager_h, "clients", ids["ca"], f"cf_{result['id']}", "x")).status_code == 422


# ── самостоятельные таблицы ──────────────────────────────────────────────────
async def _user_table(client, h, **extra) -> dict:
    resp = await client.post(
        URL,
        json={
            "name": "Склад",
            "columns": [
                {"name": "Название", "data_type": "text"},
                {"name": "Количество", "data_type": "number"},
                {"name": "Состояние", "data_type": "select", "options": ["Новый", "БУ"]},
                {"name": "Клиент", "data_type": "client"},
            ],
        }
        | extra,
        headers=h,
    )
    assert resp.status_code == 201, resp.text
    table = resp.json()
    table["k"] = {c["name"]: c["key"] for c in table["columns"]}
    return table


async def test_user_table_cells(client, world):
    _, ids, logins = world
    owner_h = await _headers(client, logins, "owner")
    other_h = await _headers(client, logins, "a_manager")  # в общей таблице правят владелец, admin и manager
    table = await _user_table(client, owner_h)
    k, source = table["k"], f"uct_{table['id']}"
    created = await client.post(
        f"{URL}/{table['id']}/rows", json={"values": {k["Название"]: "Роутер"}}, headers=owner_h
    )
    rid = created.json()["id"]

    name = await _patch(client, other_h, source, rid, k["Название"], "  ONU  ")  # manager правит общую таблицу
    assert name.status_code == 200 and name.json()["row"][k["Название"]] == "ONU"
    qty = await _patch(client, other_h, source, rid, k["Количество"], "15")
    assert qty.json()["row"][k["Количество"]] == 15.0
    assert (await _patch(client, other_h, source, rid, k["Состояние"], "БУ")).json()["row"][k["Состояние"]] == "БУ"
    for field, value in (
        (k["Количество"], "abc"),
        (k["Состояние"], "Нет такого"),
        (k["Клиент"], 99999),
        (k["Клиент"], ids["cb"]),
    ):
        assert (await _patch(client, other_h, source, rid, field, value)).status_code == 422, (field, value)

    linked = await _patch(client, other_h, source, rid, k["Клиент"], ids["ca"])  # связь: в ответе и название
    assert linked.status_code == 200
    assert linked.json()["row"][k["Клиент"]] == ids["ca"] and linked.json()["row"][f"{k['Клиент']}_name"] == "Ромашка"
    assert (await _patch(client, other_h, source, rid, k["Клиент"], None)).json()["row"][f"{k['Клиент']}_name"] is None

    for read_only in (f"{k['Клиент']}_name", "id", "created_at", "updated_at", "created_by_name"):
        resp = await _patch(client, other_h, source, rid, read_only, "x")
        assert resp.status_code == 422 and "только для чтения" in resp.json()["detail"], read_only

    version = (await _row(client, owner_h, source, rid, k["Название"]))["_version"]
    assert (await _patch(client, owner_h, source, rid, k["Название"], "A", version)).status_code == 200
    assert (await _patch(client, other_h, source, rid, k["Название"], "B", version)).status_code == 409  # устарела
    current = await _row(client, owner_h, source, rid, k["Название"])
    same = await _patch(client, owner_h, source, rid, k["Название"], current[k["Название"]], current["_version"])
    assert same.json()["version"] == current["_version"]  # без изменений — версия прежняя
    assert (await _patch(client, owner_h, source, 99999, k["Название"], "X")).status_code == 404


async def test_user_table_cell_access_rules(client, world):
    _, ids, logins = world
    owner_h = await _headers(client, logins, "owner")
    other_h = await _headers(client, logins, "other")

    private = await _user_table(client, owner_h, visibility="private")
    row = await client.post(f"{URL}/{private['id']}/rows", json={}, headers=owner_h)
    source, key = f"uct_{private['id']}", private["k"]["Название"]
    assert (await _patch(client, other_h, source, row.json()["id"], key, "X")).status_code == 404  # чужая личная

    readonly = await _user_table(client, owner_h, visibility="restricted")
    row = await client.post(f"{URL}/{readonly['id']}/rows", json={}, headers=owner_h)
    put = await client.put(
        f"{URL}/{readonly['id']}/members",
        json={"members": [{"user_id": ids["other"], "can_edit": False}]},
        headers=owner_h,
    )
    assert put.status_code == 200
    source, key = f"uct_{readonly['id']}", readonly["k"]["Название"]
    assert (await _patch(client, other_h, source, row.json()["id"], key, "X")).status_code == 403  # только чтение
    assert (await _patch(client, owner_h, source, row.json()["id"], key, "X")).status_code == 200

    hb = await _headers(client, logins, "b_admin")
    assert (await _patch(client, hb, source, row.json()["id"], key, "X")).status_code == 404

    deleted_row = await client.post(f"{URL}/{readonly['id']}/rows", json={}, headers=owner_h)
    await client.delete(f"{URL}/{readonly['id']}/rows/{deleted_row.json()['id']}", headers=owner_h)
    assert (await _patch(client, owner_h, source, deleted_row.json()["id"], key, "X")).status_code == 404


# ── изоляция и вход ──────────────────────────────────────────────────────────
async def test_cells_isolation_and_auth(client, world):
    _, ids, logins = world
    ha = await _headers(client, logins, "a_manager")
    hb = await _headers(client, logins, "b_admin")
    stages = await _stage_ids(client, ha)
    deal = await _add_deal(world, stages["Новая"], "a", "owner", title="Продажа")
    item = (await client.post(_items_url(deal), json={"name": "Роутер"}, headers=ha)).json()["id"]

    assert (await _patch(client, hb, "clients", ids["ca"], "name", "Чужой")).status_code == 404
    assert (await _patch(client, hb, "deals", deal, "title", "Чужая")).status_code == 404
    assert (await _patch(client, hb, "deal_items", item, "name", "Чужая")).status_code == 404
    assert (await _row(client, ha, "clients", ids["ca"], "name"))["name"] == "Ромашка"  # у компании A всё цело
    assert (
        await client.patch(f"{TABLES}/clients/{ids['ca']}/cells", json={"field": "name", "value": "X"})
    ).status_code in (401, 403)


async def test_shared_user_table_cells_are_read_only_for_plain_users(client, world):
    _, _, logins = world
    owner_h = await _headers(client, logins, "owner")
    other_h = await _headers(client, logins, "other")
    table = await _user_table(client, owner_h)
    k, source = table["k"], f"uct_{table['id']}"
    rid = (
        await client.post(f"{URL}/{table['id']}/rows", json={"values": {k["Название"]: "Роутер"}}, headers=owner_h)
    ).json()["id"]

    resp = await _patch(client, other_h, source, rid, k["Название"], "ONU")

    assert resp.status_code == 403
    assert (await _row(client, owner_h, source, rid, k["Название"]))[k["Название"]] == "Роутер"  # не изменилось
