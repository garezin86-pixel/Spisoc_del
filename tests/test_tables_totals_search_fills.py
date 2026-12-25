# ruff: noqa: F811  (фикстура world импортируется из test_clients и подставляется по имени аргумента)
# tests/test_tables_totals_search_fills.py
"""Smart Tables: поиск по таблице, итоги числовых колонок и заливка ячеек.

Главные риски: итоги по странице вместо всех строк, сложение денег разных валют, утечка строк и заливок между
компаниями, заливка от того, кто не вправе править таблицу, цвет вне белого списка, поиск с символами % и _.
"""

import json
from decimal import Decimal

from sqlalchemy import select

from src.models.client import ClientModel
from src.models.table_cell_fill import TableCellFillModel
from tests.test_clients import _headers, world  # noqa: F401  (world — фикстура)
from tests.test_tables_query import _add_deal, _stage_ids

TABLES = "/api/tables"
URL = "/api/user-custom-tables"


def _q(**params) -> dict:
    return {k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in params.items()}


async def _clients(world_, *names: str) -> list[int]:
    maker, ids, _ = world_
    async with maker() as s:
        rows = [ClientModel(name=n, workspace_id=ids["a"], owner_id=ids["owner"], status="active") for n in names]
        s.add_all(rows)
        await s.commit()
        return [r.id for r in rows]


# ── поиск ────────────────────────────────────────────────────────────────────
async def test_search_matches_text_columns_case_insensitively(client, world):
    _, ids, logins = world
    h = await _headers(client, logins, "a_manager")
    await _clients(world, "Alfa Stroy", "Beta Torg", "alfa-servis", "Альфа Строй")

    # Регистр латиницы не важен. Кириллицу без учёта регистра сравнивает PostgreSQL (ILIKE); SQLite, на котором идут
    # тесты, делает это только для латиницы, поэтому кириллицу ищем в том же регистре.
    latin = (
        await client.get(f"{TABLES}/clients/rows", params=_q(columns="name,phone", search="ALFA"), headers=h)
    ).json()
    assert sorted(r["name"] for r in latin["items"]) == ["Alfa Stroy", "alfa-servis"]
    cyrillic = (await client.get(f"{TABLES}/clients/rows", params=_q(columns="name", search="Альфа"), headers=h)).json()
    assert [r["name"] for r in cyrillic["items"]] == ["Альфа Строй"]
    assert cyrillic["total"] == 1


async def test_search_treats_percent_and_underscore_literally(client, world):
    h = await _headers(client, world[2], "a_manager")
    await _clients(world, "Скидка 50% всем", "Скидка 5000 всем", "Фирма_А", "ФирмаXА")

    percent = (await client.get(f"{TABLES}/clients/rows", params=_q(columns="name", search="50%"), headers=h)).json()
    assert [r["name"] for r in percent["items"]] == ["Скидка 50% всем"]  # % не «любая строка»: «5000» не подходит
    # «_» в LIKE — любой один символ: без экранирования «а_А» нашло бы и «ФирмаXА»
    underscore = (await client.get(f"{TABLES}/clients/rows", params=_q(columns="name", search="а_А"), headers=h)).json()
    assert [r["name"] for r in underscore["items"]] == ["Фирма_А"]


async def test_search_works_together_with_filters_and_never_crosses_companies(client, world):
    maker, ids, logins = world
    h = await _headers(client, logins, "a_manager")
    await _clients(world, "Лютик плюс")  # в компании A; «Лютик» из компании B виден не должен быть
    body = (await client.get(f"{TABLES}/clients/rows", params=_q(columns="name", search="Лютик"), headers=h)).json()
    assert [r["name"] for r in body["items"]] == ["Лютик плюс"]

    narrowed = await client.get(
        f"{TABLES}/clients/rows",
        params=_q(columns="name", search="Лютик", filters=[{"field": "name", "op": "eq", "value": "нет такого"}]),
        headers=h,
    )
    assert narrowed.json()["total"] == 0


async def test_search_is_validated(client, world):
    h = await _headers(client, world[2], "a_manager")
    too_long = await client.get(f"{TABLES}/clients/rows", params={"search": "я" * 101}, headers=h)
    assert too_long.status_code == 422
    blank = await client.get(f"{TABLES}/clients/rows", params={"search": "   "}, headers=h)
    assert blank.status_code == 200  # пустой поиск — без условия


async def test_search_applies_to_totals_and_export(client, world):
    h = await _headers(client, world[2], "a_manager")
    stages = await _stage_ids(client, h)
    ids = world[1]
    await _add_deal(
        world, stages["Новая"], ids["ca"], "a", "owner", title="Роутер", amount=Decimal("100"), currency="USD"
    )
    await _add_deal(
        world, stages["Новая"], ids["ca"], "a", "owner", title="Кабель", amount=Decimal("40"), currency="USD"
    )

    totals = (
        await client.get(f"{TABLES}/deals/totals", params=_q(columns="title,amount", search="Роутер"), headers=h)
    ).json()
    assert totals["rows"] == 1
    assert totals["currencies"]["amount"][0]["sum"] == 100.0

    export = await client.get(f"{TABLES}/deals/export", params=_q(columns="title,amount", search="Кабель"), headers=h)
    assert export.status_code == 200
    assert "Кабель" in export.text and "Роутер" not in export.text


# ── итоги ────────────────────────────────────────────────────────────────────
async def test_totals_cover_all_rows_and_split_currencies(client, world):
    h = await _headers(client, world[2], "a_manager")
    ids = world[1]
    stages = await _stage_ids(client, h)
    for title, amount, currency in [
        ("Д1", "100", "USD"),
        ("Д2", "50.5", "USD"),
        ("Д3", "70", "EUR"),
        ("Д4", None, "USD"),
    ]:
        await _add_deal(
            world, stages["Новая"], ids["ca"], "a", "owner", title=title,
            amount=Decimal(amount) if amount else None, currency=currency,
        )  # fmt: skip

    resp = await client.get(f"{TABLES}/deals/totals", params=_q(columns="title,amount,currency,id"), headers=h)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["rows"] == 4
    assert (
        "id" not in body["columns"] and "amount" not in body["columns"]
    )  # идентификатор не считаем, деньги — по валютам
    by_currency = {c["currency"]: c for c in body["currencies"]["amount"]}
    assert set(by_currency) == {"USD", "EUR"}  # валюты не смешиваются
    usd = by_currency["USD"]
    assert (usd["sum"], usd["count"], usd["min"], usd["max"]) == (150.5, 2, 50.5, 100.0)  # строка без суммы не в счёте
    assert usd["avg"] == 75.25
    assert by_currency["EUR"]["sum"] == 70.0


async def test_totals_respect_filters_not_only_the_page(client, world):
    h = await _headers(client, world[2], "a_manager")
    ids = world[1]
    stages = await _stage_ids(client, h)
    for i in range(60):  # больше страницы в 50 строк
        await _add_deal(
            world, stages["Новая"], ids["ca"], "a", "owner", title=f"Д{i}", amount=Decimal("10"), currency="USD"
        )
    body = (await client.get(f"{TABLES}/deals/totals", params=_q(columns="amount"), headers=h)).json()
    assert body["rows"] == 60 and body["currencies"]["amount"][0]["sum"] == 600.0

    narrowed = (
        await client.get(
            f"{TABLES}/deals/totals",
            params=_q(columns="amount", filters=[{"field": "title", "op": "eq", "value": "Д7"}]),
            headers=h,
        )
    ).json()
    assert narrowed["rows"] == 1 and narrowed["currencies"]["amount"][0]["sum"] == 10.0


async def test_totals_empty_table_and_isolation(client, world):
    ha = await _headers(client, world[2], "a_manager")
    empty = (await client.get(f"{TABLES}/deals/totals", params=_q(columns="amount"), headers=ha)).json()
    assert empty["rows"] == 0 and empty["currencies"]["amount"] == []

    ids = world[1]
    stages = await _stage_ids(client, ha)
    await _add_deal(
        world, stages["Новая"], ids["ca"], "a", "owner", title="Только A", amount=Decimal("5"), currency="USD"
    )
    hb = await _headers(client, world[2], "b_admin")
    other = (await client.get(f"{TABLES}/deals/totals", params=_q(columns="amount"), headers=hb)).json()
    assert other["rows"] == 0  # итоги чужой компании не видны


async def test_totals_unknown_column_and_auth(client, world):
    h = await _headers(client, world[2], "a_manager")
    assert (await client.get(f"{TABLES}/deals/totals", params={"columns": "nope"}, headers=h)).status_code == 422
    assert (await client.get(f"{TABLES}/nope/totals", headers=h)).status_code == 404
    assert (await client.get(f"{TABLES}/deals/totals")).status_code in (401, 403)


# ── заливка ──────────────────────────────────────────────────────────────────
def _fill(*cells) -> dict:
    return {"cells": [{"row_id": r, "field": f, "color": c} for r, f, c in cells]}


async def test_fill_is_saved_returned_with_rows_and_cleared(client, world):
    h = await _headers(client, world[2], "a_manager")
    ca = world[1]["ca"]

    ok = await client.put(
        f"{TABLES}/clients/fills", json=_fill((ca, "name", "yellow"), (ca, "phone", "red")), headers=h
    )
    assert ok.status_code == 200, ok.text
    assert ok.json() == {"source": "clients", "cells": 2}

    rows = (await client.get(f"{TABLES}/clients/rows", params=_q(columns="name,phone"), headers=h)).json()
    assert rows["fills"] == {str(ca): {"name": "yellow", "phone": "red"}}

    await client.put(f"{TABLES}/clients/fills", json=_fill((ca, "name", "green")), headers=h)  # перекраска
    await client.put(f"{TABLES}/clients/fills", json=_fill((ca, "phone", None)), headers=h)  # снятие
    rows = (await client.get(f"{TABLES}/clients/rows", params=_q(columns="name,phone"), headers=h)).json()
    assert rows["fills"] == {str(ca): {"name": "green"}}

    shown = (await client.get(f"{TABLES}/clients/rows", params=_q(columns="phone"), headers=h)).json()
    assert shown["fills"] == {}  # заливки колонок, которых нет на экране, не приходят


async def test_fill_visible_to_all_company_users_but_not_to_other_companies(client, world):
    maker, ids, logins = world
    manager = await _headers(client, logins, "a_manager")
    await client.put(f"{TABLES}/clients/fills", json=_fill((ids["ca"], "name", "blue")), headers=manager)

    plain = await _headers(client, logins, "other")
    seen = (await client.get(f"{TABLES}/clients/rows", params=_q(columns="name"), headers=plain)).json()
    assert seen["fills"] == {str(ids["ca"]): {"name": "blue"}}

    b = await _headers(client, logins, "b_admin")
    foreign = (await client.get(f"{TABLES}/clients/rows", params=_q(columns="name"), headers=b)).json()
    assert foreign["fills"] == {}
    # заливку чужой строки поставить нельзя: строки компании A для B не существуют
    attack = await client.put(f"{TABLES}/clients/fills", json=_fill((ids["ca"], "name", "red")), headers=b)
    assert attack.status_code == 404
    async with maker() as s:
        colors = (await s.execute(select(TableCellFillModel.color))).scalars().all()
    assert colors == ["blue"]


async def test_fill_permissions_for_crm_sources(client, world):
    ids, logins = world[1], world[2]
    plain = await _headers(client, logins, "other")
    denied = await client.put(f"{TABLES}/clients/fills", json=_fill((ids["ca"], "name", "red")), headers=plain)
    assert denied.status_code == 403
    for role in ("a_manager", "a_admin"):
        h = await _headers(client, logins, role)
        assert (
            await client.put(f"{TABLES}/clients/fills", json=_fill((ids["ca"], "name", "red")), headers=h)
        ).status_code == 200
    assert (await client.put(f"{TABLES}/clients/fills", json=_fill((ids["ca"], "name", "red")))).status_code in (
        401,
        403,
    )


async def test_fill_validation(client, world):
    h = await _headers(client, world[2], "a_manager")
    ca = world[1]["ca"]
    url = f"{TABLES}/clients/fills"
    assert (await client.put(url, json=_fill((ca, "name", "#ff0000")), headers=h)).status_code == 422  # не из списка
    assert (await client.put(url, json=_fill((ca, "name", "red;background:url(x)")), headers=h)).status_code == 422
    assert (await client.put(url, json=_fill((ca, "nope", "red")), headers=h)).status_code == 422  # колонки нет
    assert (await client.put(url, json=_fill((999999, "name", "red")), headers=h)).status_code == 404  # строки нет
    assert (await client.put(url, json=_fill((ca, "name", "red"), (ca, "name", "blue")), headers=h)).status_code == 422
    assert (await client.put(url, json={"cells": []}, headers=h)).status_code == 422
    assert (await client.put(f"{TABLES}/nope/fills", json=_fill((ca, "name", "red")), headers=h)).status_code == 404
    async with world[0]() as s:
        assert (await s.execute(select(TableCellFillModel))).scalars().all() == []  # ничего не записано


async def test_fill_in_user_table_follows_edit_rights(client, world):
    maker, ids, logins = world
    owner = await _headers(client, logins, "owner")
    created = await client.post(
        URL,
        json={"name": "Склад", "visibility": "shared", "columns": [{"name": "Название", "data_type": "text"}]},
        headers=owner,
    )
    assert created.status_code == 201, created.text
    table = created.json()
    col, source = table["columns"][0]["key"], f"uct_{table['id']}"
    row = await client.post(f"{URL}/{table['id']}/rows", json={"values": {col: "Болт"}}, headers=owner)
    assert row.status_code in (200, 201), row.text
    row_id = row.json()["id"]

    assert (
        await client.put(f"{TABLES}/{source}/fills", json=_fill((row_id, col, "green")), headers=owner)
    ).status_code == 200
    other = await _headers(client, logins, "other")  # в общей таблице остальные только читают
    assert (
        await client.put(f"{TABLES}/{source}/fills", json=_fill((row_id, col, "red")), headers=other)
    ).status_code == 403
    seen = (await client.get(f"{TABLES}/{source}/rows", params=_q(columns=col), headers=other)).json()
    assert seen["fills"] == {str(row_id): {col: "green"}}  # читать заливку можно


async def test_search_and_totals_in_user_table(client, world):
    maker, ids, logins = world
    owner = await _headers(client, logins, "owner")
    created = await client.post(
        URL,
        json={
            "name": "Заказы",
            "visibility": "shared",
            "columns": [{"name": "Товар", "data_type": "text"}, {"name": "Кол-во", "data_type": "number"}],
        },
        headers=owner,
    )
    table = created.json()
    text_key, num_key = table["columns"][0]["key"], table["columns"][1]["key"]
    for name, qty in [("Болт", 10), ("Гайка", 5), ("Болт М8", 2.5)]:
        r = await client.post(
            f"{URL}/{table['id']}/rows", json={"values": {text_key: name, num_key: qty}}, headers=owner
        )
        assert r.status_code in (200, 201), r.text
    source = f"uct_{table['id']}"
    cols = f"{text_key},{num_key}"

    found = (await client.get(f"{TABLES}/{source}/rows", params=_q(columns=cols, search="Болт"), headers=owner)).json()
    assert found["total"] == 2
    totals = (
        await client.get(f"{TABLES}/{source}/totals", params=_q(columns=cols, search="Болт"), headers=owner)
    ).json()
    assert totals["rows"] == 2
    assert totals["columns"][num_key]["sum"] == 12.5 and totals["columns"][num_key]["count"] == 2
    assert totals["columns"][num_key]["avg"] == 6.25


async def test_groups_keep_currencies_apart_and_add_up(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    ids = world[1]
    stages = await _stage_ids(client, h)
    for title, amount, currency in [("Г1", "100", "USD"), ("Г2", "50", "EUR"), ("Г3", "25", "USD")]:
        await _add_deal(
            world, stages["Новая"], ids["ca"], "a", "owner", title=title, amount=Decimal(amount), currency=currency
        )
    r = await client.get(f"{TABLES}/deals/groups", params={"group_by": "client_name", "columns": "amount"}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    total = {c["currency"]: c["sum"] for c in body["total"]["currencies"]["amount"]}
    parts: dict = {}
    for group in body["items"]:
        for c in group["currencies"]["amount"]:
            parts[c["currency"]] = parts.get(c["currency"], 0) + c["sum"]
    assert total == parts == {"USD": 125, "EUR": 50}
