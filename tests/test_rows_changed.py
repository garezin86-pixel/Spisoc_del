# ruff: noqa: F811  (фикстура world импортируется из test_clients и подставляется по имени аргумента)
# tests/test_rows_changed.py
"""Smart Tables, этап 6: событие WebSocket `rows_changed`.

WebSocket-менеджер — моки: проверяем, КОМУ, КОГДА и С ЧЕМ уходит событие. Главные риски: событие по личной таблице
уходит всей компании, событие уходит при откате (ошибка, 409), события нет там, где данные изменились, или оно уходит
в чужую компанию.
"""

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.db import dashboard_invalidation, rows_changed
from src.db.rows_changed import EVENT_NAME
from src.models.deal import StageModel
from tests.test_clients import _headers, world  # noqa: F401  (world — фикстура)
from tests.test_deal_items import _add_deal, _items_url, _stage_ids
from tests.test_user_table_import import _csv, _file

TABLES = "/api/tables"
URL = "/api/user-custom-tables"


@pytest.fixture
def ws():
    with patch("src.core.ws_manager.ws_manager.broadcast_to_users", new=AsyncMock()) as to_users:
        with patch("src.core.ws_manager.ws_manager.broadcast_all", new=AsyncMock()) as to_all:
            yield to_users, to_all


async def _settle():
    await dashboard_invalidation.wait_idle()
    await rows_changed.wait_idle()


async def _warm(client, logins, ws):
    """Первое обращение создаёт воронку компании (это тоже коммит); сначала воронка, потом сброс моков."""
    assert (await client.get("/api/pipeline", headers=await _headers(client, logins, "a_manager"))).status_code == 200
    await _settle()
    for mock in ws:
        mock.reset_mock()


async def _quiet(ws):
    await _settle()
    for mock in ws:
        mock.reset_mock()


def _events(ws) -> list[dict]:
    """События rows_changed: {'to': 'all'|'users', 'workspace' | 'users', **payload}."""
    to_users, to_all = ws
    found = []
    for call in to_all.await_args_list:
        if call.args[0] == EVENT_NAME:
            found.append({"to": "all", "workspace": call.kwargs["workspace_id"], **call.args[1]})
    for call in to_users.await_args_list:
        if call.args[1] == EVENT_NAME:
            found.append({"to": "users", "users": set(call.args[0]), **call.args[2]})
    return found


def _by_source(ws) -> dict[str | None, dict]:
    events = _events(ws)
    result = {e["source"]: e for e in events}
    assert len(result) == len(events), f"две рассылки по одному источнику: {events}"  # события склеиваются в одно
    return result


def _patch(client, h, source, row_id, field, value=None, version=None):
    body = {"field": field, "value": value} | ({"version": version} if version is not None else {})
    return client.patch(f"{TABLES}/{source}/{row_id}/cells", json=body, headers=h)


async def _version(client, h, source, row_id) -> str:
    resp = await client.get(
        f"{TABLES}/{source}/rows",
        params={"columns": "id", "filters": json.dumps([{"field": "id", "op": "eq", "value": row_id}])},
        headers=h,
    )
    return resp.json()["items"][0]["_version"]


# ── клиенты и сделки ─────────────────────────────────────────────────────────
async def test_client_edit_notifies_company_with_related_tables(client, world, ws):
    _, ids, logins = world
    h = await _headers(client, logins, "owner")
    await _warm(client, logins, ws)

    phone = await client.patch(f"/api/clients/{ids['ca']}", json={"phone": "+380501112233"}, headers=h)
    assert phone.status_code == 200, phone.text
    await _settle()
    events = _by_source(ws)
    assert set(events) == {"clients"}  # телефон не виден в сделках и оборудовании: соседние таблицы не трогаем
    assert events["clients"] == {
        "to": "all",
        "workspace": ids["a"],
        "source": "clients",
        "ids": [ids["ca"]],
        "reload": False,
        "meta": False,
        "sources": False,
    }

    await _quiet(ws)
    renamed = await client.patch(f"/api/clients/{ids['ca']}", json={"name": "Ромашка 2"}, headers=h)
    assert renamed.status_code == 200
    await _settle()
    events = _by_source(ws)
    assert set(events) == {"clients", "deals", "deal_items"}  # имя клиента видно в колонках «Клиент»
    assert events["clients"]["ids"] == [ids["ca"]] and events["clients"]["reload"] is False
    assert events["deals"]["reload"] is True and events["deal_items"]["reload"] is True
    assert {e["workspace"] for e in events.values()} == {ids["a"]}  # только своя компания


async def test_cell_edit_and_custom_values_notify(client, world, ws):
    _, ids, logins = world
    owner_h = await _headers(client, logins, "owner")
    manager_h = await _headers(client, logins, "a_manager")
    field = (
        await client.post(
            "/api/custom-fields", json={"entity_type": "client", "name": "ЛС", "field_type": "text"}, headers=manager_h
        )
    ).json()
    await _warm(client, logins, ws)

    cell = await _patch(client, owner_h, "clients", ids["ca"], "phone", "123")  # правка из таблицы
    assert cell.status_code == 200
    await _settle()
    assert _by_source(ws)["clients"]["ids"] == [ids["ca"]]

    await _quiet(ws)
    custom = await _patch(client, owner_h, "clients", ids["ca"], f"cf_{field['id']}", "123456")  # своё поле
    assert custom.status_code == 200
    await _settle()
    assert _by_source(ws)["clients"]["ids"] == [ids["ca"]]  # версия записи обновилась — таблица узнаёт о правке

    await _quiet(ws)
    put = await client.put(
        f"/api/custom-fields/{field['id']}/values/{ids['ca']}", json={"value": "654321"}, headers=owner_h
    )
    assert put.status_code == 200  # то же значение через обычный эндпоинт значений
    await _settle()
    assert _by_source(ws)["clients"]["ids"] == [ids["ca"]]

    await _quiet(ws)
    same = await client.put(
        f"/api/custom-fields/{field['id']}/values/{ids['ca']}", json={"value": "654321"}, headers=owner_h
    )
    assert same.status_code == 200
    await _settle()
    assert _events(ws) == []  # значение не изменилось — никто ничего не перечитывает


async def test_custom_value_changes_row_version(client, world, ws):
    _, ids, logins = world
    manager_h = await _headers(client, logins, "a_manager")
    field = (
        await client.post(
            "/api/custom-fields", json={"entity_type": "client", "name": "ЛС", "field_type": "text"}, headers=manager_h
        )
    ).json()
    before = await _version(client, manager_h, "clients", ids["ca"])
    await client.put(f"/api/custom-fields/{field['id']}/values/{ids['ca']}", json={"value": "1"}, headers=manager_h)
    after = await _version(client, manager_h, "clients", ids["ca"])
    assert after != before  # свои поля теперь меняют версию строки и через обычный эндпоинт значений
    await client.put(f"/api/custom-fields/{field['id']}/values/{ids['ca']}", json={"value": "1"}, headers=manager_h)
    assert await _version(client, manager_h, "clients", ids["ca"]) == after  # без изменений — версия прежняя


async def test_failed_requests_send_nothing(client, world, ws):
    _, ids, logins = world
    owner_h = await _headers(client, logins, "owner")
    other_h = await _headers(client, logins, "other")
    await _warm(client, logins, ws)
    version = await _version(client, owner_h, "clients", ids["ca"])
    assert (await _patch(client, owner_h, "clients", ids["ca"], "phone", "1", version)).status_code == 200
    await _quiet(ws)

    assert (await _patch(client, owner_h, "clients", ids["ca"], "phone", "2", version)).status_code == 409  # устарела
    assert (await _patch(client, owner_h, "clients", ids["ca"], "email", "не-почта")).status_code == 422
    assert (await _patch(client, other_h, "clients", ids["ca"], "phone", "3")).status_code == 403
    assert (await _patch(client, owner_h, "clients", ids["ca"], "id", 5)).status_code == 422
    await _settle()
    assert _events(ws) == []  # откат и отказы: событий нет


async def test_deal_and_item_events(client, world, ws):
    _, ids, logins = world
    manager_h = await _headers(client, logins, "a_manager")
    stages = await _stage_ids(client, manager_h)
    deal = await _add_deal(world, stages["Новая"], "a", "owner", title="Продажа")
    await _warm(client, logins, ws)

    amount = await _patch(client, manager_h, "deals", deal, "amount", 100)  # сумма не видна в оборудовании
    assert amount.status_code == 200
    await _settle()
    assert set(_by_source(ws)) == {"deals"} and _by_source(ws)["deals"]["ids"] == [deal]

    await _quiet(ws)
    assert (await _patch(client, manager_h, "deals", deal, "title", "Продажа 2")).status_code == 200
    await _settle()
    events = _by_source(ws)  # название сделки видно в колонке «Сделка» оборудования
    assert set(events) == {"deals", "deal_items"} and events["deal_items"]["reload"] is True

    await _quiet(ws)
    item = await client.post(_items_url(deal), json={"name": "Роутер"}, headers=manager_h)
    assert item.status_code == 201
    await _settle()
    events = _by_source(ws)
    assert set(events) == {"deal_items"} and events["deal_items"]["ids"] == [item.json()["id"]]

    await _quiet(ws)
    assert (await client.delete(f"/api/deals/{deal}", headers=manager_h)).status_code == 200
    await _settle()
    events = _by_source(ws)  # сделку удалили: пропали и её позиции
    assert events["deals"]["ids"] == [deal] and events["deal_items"]["reload"] is True


async def test_stage_and_field_definition_changes(client, world, ws):
    maker, ids, logins = world
    manager_h = await _headers(client, logins, "a_manager")
    stages = await _stage_ids(client, manager_h)
    await _warm(client, logins, ws)

    async with maker() as s:  # стадию переименовали: название стадии видно в сделках и оборудовании
        stage = await s.get(StageModel, stages["Новая"])
        stage.name = "Свежая"
        await s.commit()
    await _settle()
    events = _by_source(ws)
    assert set(events) == {"deals", "deal_items"} and all(e["reload"] for e in events.values())

    await _quiet(ws)
    client_field = await client.post(
        "/api/custom-fields", json={"entity_type": "client", "name": "ЛС", "field_type": "text"}, headers=manager_h
    )
    assert client_field.status_code == 201
    await _settle()
    events = _by_source(ws)  # поле клиента видно в трёх таблицах (в двух — только чтение)
    assert set(events) == {"clients", "deals", "deal_items"} and all(e["meta"] for e in events.values())

    await _quiet(ws)
    deal_field = await client.post(
        "/api/custom-fields", json={"entity_type": "deal", "name": "Результат", "field_type": "text"}, headers=manager_h
    )
    assert deal_field.status_code == 201
    await _settle()
    events = _by_source(ws)
    assert set(events) == {"deals", "deal_items"} and all(e["meta"] for e in events.values())  # клиенты не затронуты

    await _quiet(ws)
    assert (
        await client.delete(f"/api/custom-fields/{client_field.json()['id']}", headers=manager_h)
    ).status_code == 200
    await _settle()
    assert set(_by_source(ws)) == {"clients", "deals", "deal_items"}


async def test_other_company_events_stay_in_their_company(client, world, ws):
    _, ids, logins = world
    hb = await _headers(client, logins, "b_admin")
    await _warm(client, logins, ws)
    assert (await _patch(client, hb, "clients", ids["cb"], "phone", "999")).status_code == 200
    await _settle()
    events = _events(ws)
    assert (
        [e["source"] for e in events] == ["clients"]
        and events[0]["workspace"] == ids["b"]
        and events[0]["ids"] == [ids["cb"]]
    )


# ── самостоятельные таблицы: кому уходит ─────────────────────────────────────
async def _table(client, h, **extra) -> dict:
    resp = await client.post(
        URL, json={"name": "Склад", "columns": [{"name": "Название", "data_type": "text"}]} | extra, headers=h
    )
    assert resp.status_code == 201, resp.text
    table = resp.json()
    table["col"] = table["columns"][0]["key"]
    return table


async def test_shared_table_events_go_to_company(client, world, ws):
    _, ids, logins = world
    owner_h = await _headers(client, logins, "owner")
    await _warm(client, logins, ws)

    table = await _table(client, owner_h)
    await _settle()
    events = _events(ws)
    assert {e["source"] for e in events} == {f"uct_{table['id']}", None}  # сама таблица и список таблиц
    own = next(e for e in events if e["source"] == f"uct_{table['id']}")
    assert own["to"] == "all" and own["workspace"] == ids["a"] and own["meta"] is True
    listing = next(e for e in events if e["source"] is None)
    assert listing["sources"] is True and listing["to"] == "all" and listing["ids"] == []

    await _quiet(ws)
    row = await client.post(f"{URL}/{table['id']}/rows", json={"values": {table["col"]: "Роутер"}}, headers=owner_h)
    await _settle()
    event = _by_source(ws)[f"uct_{table['id']}"]
    assert event["ids"] == [row.json()["id"]] and event["meta"] is False and event["to"] == "all"

    await _quiet(ws)
    manager_h = await _headers(client, logins, "a_manager")  # в общей таблице правят владелец, admin и manager
    cell = await _patch(client, manager_h, f"uct_{table['id']}", row.json()["id"], table["col"], "ONU")
    assert cell.status_code == 200
    await _settle()
    assert _by_source(ws)[f"uct_{table['id']}"]["ids"] == [row.json()["id"]]  # правка ячейки — тот же путь

    await _quiet(ws)
    column = await client.post(
        f"{URL}/{table['id']}/columns", json={"name": "Цена", "data_type": "number"}, headers=owner_h
    )
    assert column.status_code == 201
    await _settle()
    assert _by_source(ws)[f"uct_{table['id']}"]["meta"] is True  # колонки изменились

    await _quiet(ws)
    assert (await client.delete(f"{URL}/{table['id']}/rows/{row.json()['id']}", headers=owner_h)).status_code == 200
    await _settle()
    assert _by_source(ws)[f"uct_{table['id']}"]["ids"] == [row.json()["id"]]


async def test_private_table_events_do_not_reach_everyone(client, world, ws):
    _, ids, logins = world
    owner_h = await _headers(client, logins, "owner")
    await _warm(client, logins, ws)
    managers = {ids["owner"], ids["a_manager"], ids["a_admin"]}  # владелец, manager и admin; other — не входит

    table = await _table(client, owner_h, visibility="private")
    await _settle()
    source = f"uct_{table['id']}"
    events = _events(ws)
    own = next(e for e in events if e["source"] == source)
    assert own["to"] == "users" and own["users"] == managers  # только те, кто видит таблицу
    listing = next(e for e in events if e["source"] is None)
    assert listing["to"] == "all" and listing["sources"] is True  # список таблиц обновляют все, но название не раскрыто
    assert not any(e["to"] == "all" and e["source"] == source for e in events)

    await _quiet(ws)
    await client.post(f"{URL}/{table['id']}/rows", json={}, headers=owner_h)
    await _settle()
    events = _events(ws)
    assert len(events) == 1 and events[0]["to"] == "users" and events[0]["users"] == managers
    assert ids["other"] not in events[0]["users"]


async def test_restricted_table_events_reach_members(client, world, ws):
    _, ids, logins = world
    owner_h = await _headers(client, logins, "owner")
    await _warm(client, logins, ws)
    table = await _table(client, owner_h, visibility="restricted")
    source = f"uct_{table['id']}"
    await _quiet(ws)

    put = await client.put(
        f"{URL}/{table['id']}/members",
        json={"members": [{"user_id": ids["other"], "can_edit": False}]},
        headers=owner_h,
    )
    assert put.status_code == 200
    await _settle()
    events = _events(ws)
    assert [e["source"] for e in events] == [None] and events[0]["sources"] is True  # у кого-то появился доступ

    await _quiet(ws)
    await client.post(f"{URL}/{table['id']}/rows", json={}, headers=owner_h)
    await _settle()
    event = _by_source(ws)[source]
    assert event["to"] == "users" and event["users"] == {ids["owner"], ids["a_manager"], ids["a_admin"], ids["other"]}

    await _quiet(ws)
    assert (
        await client.patch(f"{URL}/{table['id']}", json={"visibility": "shared"}, headers=owner_h)
    ).status_code == 200
    await _settle()
    events = _events(ws)
    assert {e["source"] for e in events} == {source, None}  # сменился доступ: все перечитывают список таблиц
    assert next(e for e in events if e["source"] == source)["to"] == "all"  # теперь таблица общая


async def test_big_import_asks_to_reload_instead_of_listing_rows(client, world, ws, monkeypatch):
    _, ids, logins = world
    h = await _headers(client, logins, "owner")
    table = await _table(client, h)
    await _warm(client, logins, ws)
    monkeypatch.setattr(rows_changed, "MAX_IDS", 2)

    content = _csv("Название", "А", "Б", "В")
    resp = await client.post(
        f"{URL}/{table['id']}/import",
        files=_file(content),
        data={"mapping": json.dumps({table["col"]: 0})},
        headers=h,
    )
    assert resp.status_code == 200 and resp.json()["created"] == 3
    await _settle()
    events = _events(ws)
    assert len(events) == 1  # три новые строки — одно событие
    assert events[0]["source"] == f"uct_{table['id']}" and events[0]["ids"] == [] and events[0]["reload"] is True

    await _quiet(ws)
    dry = await client.post(
        f"{URL}/{table['id']}/import",
        files=_file(content),
        data={"mapping": json.dumps({table["col"]: 0}), "dry_run": "true"},
        headers=h,
    )
    assert dry.status_code == 200
    await _settle()
    assert _events(ws) == []  # предпросмотр ничего не записал


def test_event_name_and_payload_shape():
    assert EVENT_NAME == "rows_changed"
    assert rows_changed._payload("clients", rows_changed._Change(ids={3, 1}, meta=True)) == {
        "source": "clients",
        "ids": [1, 3],
        "reload": False,
        "meta": True,
        "sources": False,
    }
    assert rows_changed._payload(None, None, sources=True) == {
        "source": None,
        "ids": [],
        "reload": False,
        "meta": False,
        "sources": True,
    }
