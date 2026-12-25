# ruff: noqa: F811  (фикстуры world и ws импортируются из других тестов и подставляются по имени аргумента)
# tests/test_table_paste.py
"""Smart Tables, этап 10: вставка диапазона ячеек одной транзакцией (`POST /api/tables/{source}/paste`).

Главные риски: частично применённая вставка (часть строк записана, часть нет), запись в обход прав и проверок CRM,
затирание чужой правки (версия строки), потерянный аудит или лишнее событие `rows_changed`, ошибки только по первой
ячейке, вставка в чужую компанию, перегрузка огромной вставкой.
"""

import json

import pytest
from sqlalchemy import func, select

from src.db.deferred_commit import deferred_commit
from src.models.audit import AuditLog
from src.models.client import ClientModel
from tests.test_clients import _headers, world  # noqa: F401  (world — фикстура)
from tests.test_deal_items import _add_deal, _items_url, _stage_ids
from tests.test_rows_changed import _events, _quiet, _warm, ws  # noqa: F401  (ws — фикстура)
from tests.test_table_cells import _field, _row, _user_table

TABLES = "/api/tables"
URL = "/api/user-custom-tables"


def _paste(client, h, source, rows, dry_run=False, expect=200):
    async def run():
        resp = await client.post(f"{TABLES}/{source}/paste", json={"rows": rows, "dry_run": dry_run}, headers=h)
        assert resp.status_code == expect, resp.text
        return resp.json()

    return run()


def _row_of(row_id, values, version=None) -> dict:
    return {"row_id": row_id, "values": values} | ({"version": version} if version else {})


async def _owned_client(world_, who: str, name: str = "Свой клиент") -> int:
    """Клиент, ответственный за которого `who` (обычные пользователи клиентов не создают — вставляем в базу)."""
    maker, ids, _ = world_
    async with maker() as s:
        row = ClientModel(name=name, workspace_id=ids["a"], owner_id=ids[who])
        s.add(row)
        await s.commit()
        return row.id


async def _clients(client, h, count=3) -> list[int]:
    """Клиенты, которых создал менеджер (он же ответственный)."""
    made = []
    for i in range(count):
        resp = await client.post("/api/clients", json={"name": f"Клиент {i}", "client_type": "company"}, headers=h)
        assert resp.status_code == 201, resp.text
        made.append(resp.json()["id"])
    return made


async def _versions(client, h, source, ids_, column) -> dict[int, str]:
    out = {}
    for rid in ids_:
        out[rid] = (await _row(client, h, source, rid, column))["_version"]
    return out


async def _audit_count(maker, entity_type: str) -> int:
    async with maker() as s:
        return int(
            (await s.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.entity_type == entity_type))) or 0
        )


# ── успех ────────────────────────────────────────────────────────────────────
async def test_paste_applies_a_block_in_one_go_and_audits_every_change(client, world):
    maker, ids, logins = world
    h = await _headers(client, logins, "a_manager")
    rows = await _clients(client, h, 3)
    before = await _audit_count(maker, "clients")
    block = [
        _row_of(rid, {"name": f"Новое {i}", "phone": f"+38050000000{i}", "notes": f"заметка {i}"})
        for i, rid in enumerate(rows)
    ]

    result = await _paste(client, h, "clients", block)
    assert result == {
        "source": "clients",
        "dry_run": False,
        "valid": True,
        "applied": True,
        "rows": 3,
        "cells": 9,
        "errors": [],
        "warnings": [],
    }
    for i, rid in enumerate(rows):
        row = await _row(client, h, "clients", rid, "name", "phone", "notes")
        assert (row["name"], row["phone"], row["notes"]) == (f"Новое {i}", f"+38050000000{i}", f"заметка {i}")
    assert await _audit_count(maker, "clients") > before  # изменения пишутся в аудит, как при обычной правке
    async with maker() as s:
        rows_logs = (
            (await s.execute(select(AuditLog).where(AuditLog.entity_type == "clients", AuditLog.entity_id.in_(rows))))
            .scalars()
            .all()
        )
    updates = [r for r in rows_logs if r.action.value == "update"]
    assert {r.entity_id for r in updates} == set(rows)
    assert all(r.user_id == ids["a_manager"] and r.workspace_id == ids["a"] for r in updates)


async def test_paste_clears_with_null_and_repeats_idempotently(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_manager")
    (rid,) = await _clients(client, h, 1)
    await _paste(client, h, "clients", [_row_of(rid, {"phone": "+380501112233"})])
    cleared = await _paste(client, h, "clients", [_row_of(rid, {"phone": None})])
    assert cleared["applied"] is True and (await _row(client, h, "clients", rid, "phone"))["phone"] is None
    version = (await _row(client, h, "clients", rid, "phone"))["_version"]
    again = await _paste(client, h, "clients", [_row_of(rid, {"phone": None})])  # то же значение — ничего не меняется
    assert again["applied"] is True
    assert (await _row(client, h, "clients", rid, "phone"))["_version"] == version


async def test_paste_changes_only_pasted_rows_versions(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_manager")
    a, b, c = await _clients(client, h, 3)
    before = await _versions(client, h, "clients", [a, b, c], "name")
    await _paste(client, h, "clients", [_row_of(a, {"name": "A2"}), _row_of(c, {"name": "C2"})])
    after = await _versions(client, h, "clients", [a, b, c], "name")
    assert after[a] != before[a] and after[c] != before[c] and after[b] == before[b]


# ── пробный прогон ───────────────────────────────────────────────────────────
async def test_dry_run_validates_without_writing_audit_or_events(client, world, ws):
    maker, _, logins = world
    h = await _headers(client, logins, "a_manager")
    rows = await _clients(client, h, 2)
    await _warm(client, logins, ws)
    before_audit = await _audit_count(maker, "clients")
    before_versions = await _versions(client, h, "clients", rows, "name")
    await _quiet(ws)

    result = await _paste(client, h, "clients", [_row_of(r, {"name": f"Пробно {r}"}) for r in rows], dry_run=True)
    assert result["valid"] is True and result["applied"] is False and result["dry_run"] is True and result["cells"] == 2
    await _quiet(ws)
    assert await _audit_count(maker, "clients") == before_audit
    assert await _versions(client, h, "clients", rows, "name") == before_versions
    assert (await _row(client, h, "clients", rows[0], "name"))["name"] == "Клиент 0"
    assert _events(ws) == []  # пробный прогон ничего не рассылает


async def test_dry_run_reports_the_same_errors_as_a_real_paste(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_manager")
    (rid,) = await _clients(client, h, 1)
    block = [_row_of(rid, {"name": "", "phone": "+380501112233"})]
    dry = await _paste(client, h, "clients", block, dry_run=True)
    real = await _paste(client, h, "clients", block)
    assert dry["errors"] == real["errors"] and dry["errors"] and dry["valid"] is False and real["applied"] is False


# ── «всё или ничего» ─────────────────────────────────────────────────────────
async def test_one_bad_cell_rolls_back_the_whole_paste(client, world, ws):
    maker, _, logins = world
    h = await _headers(client, logins, "a_manager")
    rows = await _clients(client, h, 3)
    await _warm(client, logins, ws)
    before_audit = await _audit_count(maker, "clients")
    before_versions = await _versions(client, h, "clients", rows, "name")
    await _quiet(ws)

    block = [
        _row_of(rows[0], {"name": "Хорошо 0"}),
        _row_of(rows[1], {"name": "Хорошо 1"}),
        _row_of(rows[2], {"name": "   "}),  # пустое название не пройдёт
    ]
    result = await _paste(client, h, "clients", block)
    assert result["applied"] is False and result["valid"] is False and result["cells"] == 3
    assert [(e["row_id"], e["field"], e["code"]) for e in result["errors"]] == [(rows[2], "name", "invalid")]
    assert "название" in result["errors"][0]["message"].lower()

    for rid, version in before_versions.items():  # хорошие строки тоже не записаны
        row = await _row(client, h, "clients", rid, "name")
        assert row["_version"] == version and row["name"].startswith("Клиент")
    await _quiet(ws)
    assert await _audit_count(maker, "clients") == before_audit  # аудит откатился вместе с данными
    assert _events(ws) == []  # события при откате нет


async def test_errors_are_collected_per_cell_not_only_the_first(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_manager")
    rows = await _clients(client, h, 3)
    block = [
        _row_of(rows[0], {"name": "", "phone": "+380501112233", "нет_такой": "x"}),
        _row_of(rows[1], {"id": 5, "created_at": "2026-01-01"}),  # только для чтения
        _row_of(rows[2], {"name": "Нормально"}),
    ]
    result = await _paste(client, h, "clients", block)
    found = {(e["row_id"], e["field"]): e for e in result["errors"]}
    assert set(found) == {(rows[0], "name"), (rows[0], "нет_такой"), (rows[1], "id"), (rows[1], "created_at")}
    assert all(e["code"] == "invalid" for e in found.values())
    assert "только для чтения" in found[(rows[1], "id")]["message"]
    assert "Неизвестная колонка" in found[(rows[0], "нет_такой")]["message"]
    assert result["applied"] is False
    assert (await _row(client, h, "clients", rows[2], "name"))["name"] == "Клиент 2"


# ── права ────────────────────────────────────────────────────────────────────
async def test_paste_respects_card_permissions(client, world):
    _, ids, logins = world
    owner = await _headers(client, logins, "owner")  # обычный пользователь: ответственный за клиента ca
    other = await _headers(client, logins, "other")
    manager = await _headers(client, logins, "a_manager")
    own_row = await _owned_client(world, "owner")

    ok = await _paste(
        client, owner, "clients", [_row_of(own_row, {"name": "Моё"}), _row_of(ids["ca"], {"phone": "+380501112233"})]
    )
    assert ok["applied"] is True

    bad = await _paste(
        client, other, "clients", [_row_of(ids["ca"], {"name": "Чужое"}), _row_of(own_row, {"phone": "+380509998877"})]
    )
    assert bad["applied"] is False
    assert {(e["row_id"], e["code"]) for e in bad["errors"]} == {(ids["ca"], "forbidden"), (own_row, "forbidden")}
    assert (await _row(client, manager, "clients", ids["ca"], "name"))["name"] == "Ромашка"

    moved = await _paste(
        client, owner, "clients", [_row_of(own_row, {"owner_id": ids["other"]})]
    )  # ответственного меняет менеджер
    assert moved["errors"][0]["code"] == "forbidden"
    assert (await _paste(client, manager, "clients", [_row_of(own_row, {"owner_id": ids["other"]})]))["applied"] is True


async def test_deal_paste_forbids_process_fields_for_regular_users(client, world):
    _, ids, logins = world
    manager = await _headers(client, logins, "a_manager")
    owner = await _headers(client, logins, "owner")
    stages = await _stage_ids(client, manager)
    deals = [await _add_deal(world, stages["Новая"], "a", "owner", title=f"Сделка {i}") for i in range(2)]

    refused = await _paste(
        client,
        owner,
        "deals",
        [_row_of(deals[0], {"title": "Новое имя", "amount": 100}), _row_of(deals[1], {"title": "И это"})],
    )
    assert refused["applied"] is False
    assert [(e["row_id"], e["field"], e["code"]) for e in refused["errors"]] == [(deals[0], "amount", "forbidden")]
    assert (await _row(client, owner, "deals", deals[1], "title"))["title"] == "Сделка 1"  # хорошая строка не записана

    done = await _paste(
        client,
        manager,
        "deals",
        [
            _row_of(
                deals[0],
                {"title": "Роутер", "amount": "1500.50", "currency": "USD", "expected_close_date": "2026-12-31"},
            ),
            _row_of(deals[1], {"title": "Коммутатор", "amount": 20, "owner_id": ids["other"]}),
        ],
    )
    assert done["applied"] is True and done["cells"] == 7
    first = await _row(client, manager, "deals", deals[0], "title", "amount", "currency", "expected_close_date")
    assert (first["title"], first["amount"], first["currency"], first["expected_close_date"]) == (
        "Роутер",
        1500.5,
        "USD",
        "2026-12-31",
    )
    assert (await _row(client, manager, "deals", deals[1], "owner_name"))["owner_name"] == "other"


# ── версии ───────────────────────────────────────────────────────────────────
async def test_stale_version_marks_the_whole_row_and_rolls_everything_back(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_manager")
    a, b = await _clients(client, h, 2)
    versions = await _versions(client, h, "clients", [a, b], "name")
    other = await _headers(client, logins, "a_admin")
    await client.patch(
        f"{TABLES}/clients/{a}/cells", json={"field": "name", "value": "Правка коллеги"}, headers=other
    )  # строку a изменили

    result = await _paste(
        client,
        h,
        "clients",
        [
            _row_of(a, {"name": "Моя", "phone": "+380501112233", "notes": "x"}, versions[a]),
            _row_of(b, {"name": "Вторая"}, versions[b]),
        ],
    )
    assert result["applied"] is False
    assert {(e["row_id"], e["field"], e["code"]) for e in result["errors"]} == {
        (a, f, "conflict") for f in ("name", "phone", "notes")
    }
    assert (await _row(client, h, "clients", a, "name"))["name"] == "Правка коллеги"  # коллега не затёрт
    assert (await _row(client, h, "clients", b, "name"))["name"] == "Клиент 1"  # и строка b не записана


async def test_version_is_checked_once_per_row_so_multi_cell_rows_pass(client, world):
    """После первой записанной ячейки строка изменена нами самими: остальные не должны давать ложный конфликт."""
    _, _, logins = world
    h = await _headers(client, logins, "a_manager")
    (rid,) = await _clients(client, h, 1)
    version = (await _row(client, h, "clients", rid, "name"))["_version"]
    result = await _paste(
        client,
        h,
        "clients",
        [_row_of(rid, {"name": "Н", "phone": "+380501112233", "notes": "заметка", "address": "ул. Мира"}, version)],
    )
    assert result["applied"] is True, result["errors"]
    row = await _row(client, h, "clients", rid, "name", "phone", "notes", "address")
    assert (row["name"], row["phone"], row["notes"], row["address"]) == ("Н", "+380501112233", "заметка", "ул. Мира")
    stale = await _paste(client, h, "clients", [_row_of(rid, {"name": "Опять"}, version)])  # прежняя версия устарела
    assert stale["errors"][0]["code"] == "conflict" and stale["applied"] is False


async def test_malformed_version_is_an_error_for_that_row(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_manager")
    (rid,) = await _clients(client, h, 1)
    result = await _paste(client, h, "clients", [_row_of(rid, {"name": "Н"}, "не-версия")])
    assert result["applied"] is False and result["errors"][0]["code"] == "invalid"


# ── нет строки и чужая компания ──────────────────────────────────────────────
async def test_missing_and_foreign_rows_are_not_found(client, world):
    _, ids, logins = world
    h = await _headers(client, logins, "a_manager")
    (rid,) = await _clients(client, h, 1)
    result = await _paste(
        client,
        h,
        "clients",
        [
            _row_of(rid, {"name": "Ок"}),
            _row_of(99999, {"name": "а", "phone": "+380501112233"}),
            _row_of(ids["cb"], {"name": "Чужой"}),
        ],
    )
    assert result["applied"] is False
    assert {(e["row_id"], e["field"], e["code"]) for e in result["errors"]} == {
        (99999, "name", "not_found"),
        (99999, "phone", "not_found"),
        (ids["cb"], "name", "not_found"),
    }
    hb = await _headers(client, logins, "b_admin")
    assert (await _row(client, hb, "clients", ids["cb"], "name"))["name"] == "Лютик"  # компания B не затронута


async def test_foreign_company_cannot_paste_into_my_rows(client, world):
    _, ids, logins = world
    hb = await _headers(client, logins, "b_admin")
    result = await _paste(client, hb, "clients", [_row_of(ids["ca"], {"name": "Взлом"})])
    assert result["errors"][0]["code"] == "not_found" and result["applied"] is False
    ha = await _headers(client, logins, "a_manager")
    assert (await _row(client, ha, "clients", ids["ca"], "name"))["name"] == "Ромашка"


# ── другие источники ─────────────────────────────────────────────────────────
async def test_deal_items_paste(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_manager")
    stages = await _stage_ids(client, h)
    deal = await _add_deal(world, stages["Новая"], "a", "owner", title="Продажа")
    items = []
    for name in ("Роутер", "ONU"):
        items.append((await client.post(_items_url(deal), json={"name": name}, headers=h)).json()["id"])
    ok = await _paste(
        client,
        h,
        "deal_items",
        [_row_of(items[0], {"name": "Роутер X", "price": "500.50"}), _row_of(items[1], {"price": 20})],
    )
    assert ok["applied"] is True
    first = await _row(client, h, "deal_items", items[0], "name", "price")
    assert (first["name"], first["price"]) == ("Роутер X", 500.5)
    bad = await _paste(client, h, "deal_items", [_row_of(items[0], {"price": 1}), _row_of(items[1], {"price": -5})])
    assert bad["applied"] is False and bad["errors"][0]["row_id"] == items[1]
    assert (await _row(client, h, "deal_items", items[0], "price"))["price"] == 500.5


async def test_custom_field_paste(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_manager")
    note = await _field(client, h, "ЛС")
    kind = await _field(client, h, "Канал", field_type="select", options=["Сайт", "Звонок"])
    a, b = await _clients(client, h, 2)
    ok = await _paste(
        client,
        h,
        "clients",
        [
            _row_of(a, {f"cf_{note['id']}": "100", f"cf_{kind['id']}": "Сайт"}),
            _row_of(b, {f"cf_{kind['id']}": "Звонок"}),
        ],
    )
    assert ok["applied"] is True, ok["errors"]
    row = await _row(client, h, "clients", a, f"cf_{note['id']}", f"cf_{kind['id']}")
    assert row[f"cf_{note['id']}"] == "100" and row[f"cf_{kind['id']}"] == "Сайт"
    bad = await _paste(
        client, h, "clients", [_row_of(a, {f"cf_{kind['id']}": "Нет такого"}), _row_of(b, {"name": "Б2"})]
    )
    assert bad["applied"] is False and bad["errors"][0]["field"] == f"cf_{kind['id']}"
    assert (await _row(client, h, "clients", b, "name"))["name"] == "Клиент 1"


async def test_user_table_paste_types_and_all_or_nothing(client, world):
    maker, ids, logins = world
    h = await _headers(client, logins, "other")
    table = await _user_table(client, h)
    k, source = table["k"], f"uct_{table['id']}"
    rids = []
    for _ in range(3):
        rids.append((await client.post(f"{URL}/{table['id']}/rows", json={"values": {}}, headers=h)).json()["id"])

    ok = await _paste(
        client,
        h,
        source,
        [
            _row_of(
                rids[0],
                {k["Название"]: "Роутер", k["Количество"]: "15", k["Состояние"]: "Новый", k["Клиент"]: ids["ca"]},
            ),
            _row_of(rids[1], {k["Название"]: "ONU", k["Количество"]: 3.5}),
        ],
    )
    assert ok["applied"] is True, ok["errors"]
    first = await _row(
        client, h, source, rids[0], k["Название"], k["Количество"], k["Состояние"], f"{k['Клиент']}_name"
    )
    assert (first[k["Название"]], first[k["Количество"]], first[k["Состояние"]], first[f"{k['Клиент']}_name"]) == (
        "Роутер",
        15.0,
        "Новый",
        "Ромашка",
    )

    bad = await _paste(
        client,
        h,
        source,
        [
            _row_of(rids[2], {k["Название"]: "Кабель"}),
            _row_of(rids[0], {k["Количество"]: "abc", k["Состояние"]: "Нет такого", k["Клиент"]: ids["cb"], "id": 1}),
        ],
    )
    assert bad["applied"] is False
    assert {e["field"] for e in bad["errors"]} == {k["Количество"], k["Состояние"], k["Клиент"], "id"}
    assert (await _row(client, h, source, rids[2], k["Название"]))[k["Название"]] is None  # «Кабель» не записан


async def test_user_table_paste_follows_access_rules(client, world):
    _, _, logins = world
    owner = await _headers(client, logins, "owner")
    table = await _user_table(client, owner, visibility="private")
    source = f"uct_{table['id']}"
    rid = (await client.post(f"{URL}/{table['id']}/rows", json={"values": {}}, headers=owner)).json()["id"]
    other = await _headers(client, logins, "other")
    resp = await client.post(
        f"{TABLES}/{source}/paste", json={"rows": [_row_of(rid, {table["k"]["Название"]: "Взлом"})]}, headers=other
    )
    assert resp.status_code == 404  # скрытой таблицы для него нет


# ── события ──────────────────────────────────────────────────────────────────
async def test_paste_sends_one_rows_changed_event_for_the_whole_block(client, world, ws):
    _, ids, logins = world
    h = await _headers(client, logins, "a_manager")
    rows = await _clients(client, h, 3)
    await _warm(client, logins, ws)
    await _quiet(ws)

    await _paste(client, h, "clients", [_row_of(r, {"name": f"Новое {r}", "phone": "+380501112233"}) for r in rows])
    await _quiet_events(ws)
    events = [e for e in _events(ws) if e["source"] == "clients"]
    assert len(events) == 1, events  # одно событие на всю вставку, а не по событию на ячейку
    assert set(events[0]["ids"]) == set(rows) and events[0]["workspace"] == ids["a"]


async def _quiet_events(ws):
    from tests.test_rows_changed import _settle

    await _settle()


# ── границы запроса ──────────────────────────────────────────────────────────
async def test_paste_limits_and_shape(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_manager")
    url = f"{TABLES}/clients/paste"

    def post(rows, **extra):
        return client.post(url, json={"rows": rows, **extra}, headers=h)

    assert (await post([])).status_code == 422  # пустая вставка
    assert (await post([{"row_id": 1, "values": {}}])).status_code == 422  # пустая строка
    assert (await post([_row_of(1, {"name": "a"}), _row_of(1, {"phone": "b"})])).status_code == 422  # повтор строки
    too_many_rows = [_row_of(i, {"name": "x"}) for i in range(1, 502)]
    assert (await post(too_many_rows)).status_code == 422
    assert (await post([_row_of(i, {"name": "x"}) for i in range(1, 501)])).status_code == 200  # ровно 500 — можно
    wide = {f"c{i}": "x" for i in range(61)}
    assert (await post([_row_of(1, wide)])).status_code == 422  # больше 60 колонок в строке
    too_many_cells = [_row_of(i, {f"c{j}": "x" for j in range(60)}) for i in range(1, 100)]  # 99 * 60 = 5940 > 5000
    assert (await post(too_many_cells)).status_code == 422
    assert (
        await client.post(url, json={"rows": [_row_of(1, {"name": "x"})], "version": 1}, headers=h)
    ).status_code == 200


async def test_paste_unknown_source_and_auth(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_manager")
    resp = await client.post(f"{TABLES}/nope/paste", json={"rows": [_row_of(1, {"name": "x"})]}, headers=h)
    assert resp.status_code == 404
    anon = await client.post(f"{TABLES}/clients/paste", json={"rows": [_row_of(1, {"name": "x"})]})
    assert anon.status_code in (401, 403)


# ── deferred_commit ──────────────────────────────────────────────────────────
async def test_deferred_commit_turns_commit_into_flush_until_the_block_ends(world):
    maker, ids, _ = world
    async with maker() as writer, maker() as reader:
        async with deferred_commit(writer):
            writer.add(ClientModel(name="Отложенный", workspace_id=ids["a"], owner_id=ids["owner"]))
            transaction = writer.get_transaction()
            await writer.commit()  # внутри блока это только flush: транзакция остаётся открытой
            assert writer.get_transaction() is transaction and writer.in_transaction()
        assert "commit" not in writer.__dict__  # метод класса снова на месте
        await writer.rollback()
        gone = (await reader.execute(select(ClientModel).where(ClientModel.name == "Отложенный"))).scalars().all()
        assert gone == []  # откат отбросил запись целиком


async def test_deferred_commit_real_commit_after_the_block_persists_and_restores_on_error(world):
    maker, ids, _ = world
    async with maker() as writer, maker() as reader:
        async with deferred_commit(writer):
            writer.add(ClientModel(name="Сохранённый", workspace_id=ids["a"], owner_id=ids["owner"]))
            await writer.commit()
        await writer.commit()
        saved = (await reader.execute(select(ClientModel).where(ClientModel.name == "Сохранённый"))).scalars().all()
        assert len(saved) == 1
        with pytest.raises(RuntimeError, match="boom"):
            async with deferred_commit(writer):
                raise RuntimeError("boom")
        assert "commit" not in writer.__dict__  # и после ошибки commit восстановлен


async def test_deferred_commit_does_not_nest(world):
    maker, _, _ = world
    async with maker() as session:
        async with deferred_commit(session):
            with pytest.raises(RuntimeError, match="не вкладывается"):
                async with deferred_commit(session):
                    pass
        assert "commit" not in session.__dict__


def test_request_is_json_serializable_sanity():
    assert json.dumps({"rows": [_row_of(1, {"a": None}, "v")]})
