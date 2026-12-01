# ruff: noqa: F811  (фикстура world импортируется из test_clients и подставляется по имени аргумента)
# tests/test_table_reports.py
"""Smart Tables, этап 9: сводка по группам (количество и суммы отдельно по валютам) и выгрузка в CSV.

Главные риски: сложение денег в разных валютах, слияние разных людей с одним именем, утечка данных другой компании,
формулы в ячейках CSV, выгрузка таблиц без права, молча обрезанная выгрузка, группировка по произвольной колонке.
"""

import csv
import io
from datetime import datetime, timezone
from decimal import Decimal

from src.models.client import ClientModel
from tests.test_clients import _headers, world  # noqa: F401  (world — фикстура)
from tests.test_tables_query import _add_deal, _q, _stage_ids
from tests.test_user_custom_table_query import _add, _warehouse

TABLES = "/api/tables"
WON = {"field": "stage_kind", "op": "eq", "value": "won"}
NOW = datetime(2026, 11, 20, tzinfo=timezone.utc)


async def _seed(client, world) -> dict:
    """Компания A: четыре выигранные сделки (разные менеджеры и валюты), две открытые, одна без менеджера.
    Компания B: одна выигранная сделка на 999 USD, которой в данных A быть не должно."""
    _, ids, logins = world
    stages = await _stage_ids(client, await _headers(client, logins, "a_admin"))
    deals = {
        "w1": ("a_manager", "Роутер", "100.10", "USD"),
        "w2": ("a_manager", "Коммутатор", "200.20", "USD"),
        "w3": ("a_manager", "Монтаж", "1000", "UAH"),
        "w4": ("owner", "ONU", "50", "USD"),
    }
    made = {}
    for key, (who, title, amount, currency) in deals.items():
        made[key] = await _add_deal(
            world,
            stages["Успех"],
            ids["ca"],
            "a",
            who,
            title=title,
            amount=Decimal(amount),
            currency=currency,
            closed_at=NOW,
        )
    made["o1"] = await _add_deal(
        world, stages["Новая"], ids["ca"], "a", "owner", title="Открытая", amount=Decimal("7"), currency="EUR"
    )
    made["o2"] = await _add_deal(world, stages["Новая"], ids["ca"], "a", None, title="Без менеджера")
    stages_b = await _stage_ids(client, await _headers(client, logins, "b_admin"))
    made["b1"] = await _add_deal(
        world,
        stages_b["Успех"],
        ids["cb"],
        "b",
        "b_admin",
        title="Чужая",
        amount=Decimal("999"),
        currency="USD",
        closed_at=NOW,
    )
    return made


async def _report(client, h, source="deals", expect=200, **params):
    resp = await client.get(f"{TABLES}/{source}/report", params=_q(**params), headers=h)
    assert resp.status_code == expect, resp.text
    return resp.json()


def _csv(resp) -> list[list[str]]:
    assert resp.status_code == 200, resp.text
    assert resp.content.startswith(b"\xef\xbb\xbf"), "нужен BOM, иначе Excel покажет кракозябры"
    return list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig")), delimiter=";"))


def _group(report: dict, label) -> dict:
    return next(g for g in report["groups"] if g["label"] == label)


def _totals(group: dict) -> list[tuple]:
    return [(t["currency"], t["sum"], t["count"]) for t in group["totals"]]


# ── сводка: суммы по валютам ─────────────────────────────────────────────────
async def test_report_by_manager_sums_each_currency_separately(client, world):
    _, ids, logins = world
    await _seed(client, world)
    h = await _headers(client, logins, "other")  # читать сводку может и обычный пользователь
    report = await _report(client, h, group_by="owner_name", filters=[WON])

    assert report["source"] == "deals" and report["group_by"] == "owner_name" and report["group_label"] == "Менеджер"
    assert report["measure"] == {"key": "amount", "label": "Сумма", "currency_key": "currency"}
    assert [g["label"] for g in report["groups"]] == ["a_manager", "owner"]
    manager = _group(report, "a_manager")
    assert manager["key"] == ids["a_manager"] and manager["count"] == 3
    assert _totals(manager) == [("UAH", 1000.0, 1), ("USD", 300.3, 2)]  # доллары и гривны не сложены
    assert _totals(_group(report, "owner")) == [("USD", 50.0, 1)]
    assert report["total"]["label"] == "Итого" and report["total"]["count"] == 4
    assert _totals(report["total"]) == [("UAH", 1000.0, 1), ("USD", 350.3, 3)]  # чужие 999 USD не вошли
    assert report["total_groups"] == 2 and report["truncated"] is False


async def test_report_without_filters_has_unassigned_group_last(client, world):
    _, ids, logins = world
    await _seed(client, world)
    h = await _headers(client, logins, "a_manager")
    report = await _report(client, h, group_by="owner_name")
    assert [g["label"] for g in report["groups"]] == ["a_manager", "owner", None]
    none = report["groups"][-1]
    assert none["key"] is None and none["count"] == 1 and none["totals"] == []  # сумма не указана — итогов нет
    assert _totals(_group(report, "owner")) == [("EUR", 7.0, 1), ("USD", 50.0, 1)]
    assert report["total"]["count"] == 6  # четыре выигранные, две открытые; чужая сделка компании B не считается


async def test_report_counts_rows_with_empty_amount_without_adding_totals(client, world):
    _, _, logins = world
    await _seed(client, world)
    h = await _headers(client, logins, "a_admin")
    report = await _report(client, h, group_by="stage_kind")
    assert {g["label"]: g["count"] for g in report["groups"]} == {"open": 2, "won": 4}
    assert _totals(_group(report, "open")) == [("EUR", 7.0, 1)]  # вторая открытая сделка без суммы в итог не входит


async def test_report_money_is_exact(client, world):
    """0.1 + 0.2 не должно стать 0.30000000000000004."""
    _, ids, logins = world
    stages = await _stage_ids(client, await _headers(client, logins, "a_admin"))
    for amount in ("0.10", "0.20"):
        await _add_deal(
            world,
            stages["Успех"],
            ids["ca"],
            "a",
            "owner",
            title="x",
            amount=Decimal(amount),
            currency="USD",
            closed_at=NOW,
        )
    report = await _report(client, await _headers(client, logins, "a_admin"), group_by="owner_name")
    assert _totals(report["total"]) == [("USD", 0.3, 2)]


# ── сводка: группы по id, а не по подписи (клиенты-тёзки допустимы) ──────────
async def test_clients_with_same_name_are_separate_groups(client, world):
    maker, ids, logins = world
    async with maker() as s:
        twin = ClientModel(name="Ромашка", workspace_id=ids["a"], owner_id=ids["owner"])  # тёзка клиента ca
        s.add(twin)
        await s.commit()
        twin_id = twin.id
    stages = await _stage_ids(client, await _headers(client, logins, "a_admin"))
    await _add_deal(
        world, stages["Успех"], ids["ca"], "a", "owner", title="1", amount=Decimal("1"), currency="USD", closed_at=NOW
    )
    await _add_deal(
        world, stages["Успех"], twin_id, "a", "owner", title="2", amount=Decimal("2"), currency="USD", closed_at=NOW
    )
    report = await _report(client, await _headers(client, logins, "a_admin"), group_by="client_name")
    romashka = [g for g in report["groups"] if g["label"] == "Ромашка"]
    assert len(romashka) == 2 and {g["key"] for g in romashka} == {ids["ca"], twin_id}


async def test_report_groups_by_currency(client, world):
    _, _, logins = world
    await _seed(client, world)
    report = await _report(client, await _headers(client, logins, "a_admin"), group_by="currency", filters=[WON])
    assert {g["label"]: g["count"] for g in report["groups"]} == {"UAH": 1, "USD": 3}
    assert _totals(_group(report, "USD")) == [("USD", 350.3, 3)]  # в группе «USD» суммы только в долларах


# ── сводка: проверки ─────────────────────────────────────────────────────────
async def test_report_rejects_bad_requests(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_admin")
    for column in ("amount", "title", "нет_такой", "created_at"):  # суммы, текст и даты не группируем
        assert (
            await client.get(f"{TABLES}/deals/report", params={"group_by": column}, headers=h)
        ).status_code == 422, column
    assert (await client.get(f"{TABLES}/deals/report", headers=h)).status_code == 422  # group_by обязателен
    bad_op = [{"field": "title", "op": "gt", "value": "x"}]
    assert (
        await client.get(f"{TABLES}/deals/report", params=_q(group_by="owner_name", filters=bad_op), headers=h)
    ).status_code == 422
    too_many = [WON] * 21
    assert (
        await client.get(f"{TABLES}/deals/report", params=_q(group_by="owner_name", filters=too_many), headers=h)
    ).status_code == 422
    resp = await client.get(
        f"{TABLES}/deals/report", params={"group_by": "owner_name", "filters": "{не json"}, headers=h
    )
    assert resp.status_code == 422
    assert (await client.get(f"{TABLES}/nope/report", params={"group_by": "x"}, headers=h)).status_code == 404


async def test_report_is_scoped_to_company(client, world):
    _, _, logins = world
    await _seed(client, world)
    report = await _report(client, await _headers(client, logins, "b_admin"), group_by="owner_name", filters=[WON])
    assert [g["label"] for g in report["groups"]] == ["b_admin"]
    assert _totals(report["total"]) == [("USD", 999.0, 1)]


async def test_report_truncates_groups_but_not_the_total(client, world, monkeypatch):
    _, _, logins = world
    await _seed(client, world)
    monkeypatch.setattr("src.services.table_query_service.MAX_REPORT_GROUPS", 1)
    report = await _report(client, await _headers(client, logins, "a_admin"), group_by="owner_name", filters=[WON])
    assert len(report["groups"]) == 1 and report["truncated"] is True and report["total_groups"] == 2
    assert report["total"]["count"] == 4  # итог по всем группам, а не по показанным


# ── сводка: другие источники ─────────────────────────────────────────────────
async def test_clients_report_has_only_counts(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_admin")
    await client.post("/api/clients", json={"name": "Второй", "client_type": "person"}, headers=h)
    report = await _report(client, h, source="clients", group_by="client_type")
    assert report["measure"] is None and report["total"]["totals"] == []
    assert {g["label"]: g["count"] for g in report["groups"]} == {"company": 1, "person": 1}


async def test_equipment_report_sums_prices_in_deal_currency(client, world):
    _, _, logins = world
    made = await _seed(client, world)
    h = await _headers(client, logins, "a_admin")
    for deal, name, price in [
        ("w1", "Роутер X", 500),
        ("w1", "Кабель", 10.5),
        ("w3", "Монтаж", 700),
        ("w4", "ONU", 20),
        ("w4", "Без цены", None),
    ]:
        resp = await client.post(f"/api/deals/{made[deal]}/items", json={"name": name, "price": price}, headers=h)
        assert resp.status_code == 201, resp.text
    report = await _report(client, h, source="deal_items", group_by="owner_name")
    assert report["measure"] == {"key": "price", "label": "Цена", "currency_key": "currency"}
    manager = _group(report, "a_manager")
    assert manager["count"] == 3 and _totals(manager) == [("UAH", 700.0, 1), ("USD", 510.5, 2)]
    owner = _group(report, "owner")
    assert owner["count"] == 2 and _totals(owner) == [("USD", 20.0, 1)]  # позиция без цены посчитана, но не в сумме
    by_name = await _report(
        client, h, source="deal_items", group_by="name", filters=[{"field": "stage_kind", "op": "eq", "value": "won"}]
    )
    assert {g["label"] for g in by_name["groups"]} == {"Роутер X", "Кабель", "Монтаж", "ONU", "Без цены"}


async def test_report_by_custom_select_field(client, world):
    _, _, logins = world
    made = await _seed(client, world)
    h = await _headers(client, logins, "a_manager")
    channel = (
        await client.post(
            "/api/custom-fields",
            json={"entity_type": "deal", "name": "Канал", "field_type": "select", "options": ["Сайт", "Звонок"]},
            headers=h,
        )
    ).json()
    note = (
        await client.post(
            "/api/custom-fields", json={"entity_type": "deal", "name": "Пометка", "field_type": "text"}, headers=h
        )
    ).json()
    key = f"cf_{channel['id']}"
    for deal in ("w1", "w2", "w4"):
        resp = await client.patch(f"{TABLES}/deals/{made[deal]}/cells", json={"field": key, "value": "Сайт"}, headers=h)
        assert resp.status_code == 200, resp.text
    await client.patch(f"{TABLES}/deals/{made['w3']}/cells", json={"field": key, "value": "Звонок"}, headers=h)

    meta = {c["key"]: c for c in (await client.get(f"{TABLES}/deals/meta", headers=h)).json()["columns"]}
    assert (
        meta[key]["groupable"] is True and meta[f"cf_{note['id']}"]["groupable"] is False
    )  # у текста слишком много значений
    report = await _report(client, h, group_by=key, filters=[WON])
    assert {g["label"]: g["count"] for g in report["groups"]} == {"Звонок": 1, "Сайт": 3}
    assert (
        await client.get(f"{TABLES}/deals/report", params={"group_by": f"cf_{note['id']}"}, headers=h)
    ).status_code == 422


async def test_report_of_user_table_by_select_and_boolean(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    table = await _warehouse(client, h, visibility="shared")
    for state, in_stock in [("Новый", True), ("Новый", True), ("БУ", False), (None, None)]:
        values = {"Название": "x"}
        if state:
            values["Состояние"] = state
        if in_stock is not None:
            values["На складе"] = in_stock
        await _add(client, h, table, **values)
    source = f"uct_{table['id']}"
    report = await _report(client, h, source=source, group_by=table["k"]["Состояние"])
    assert report["measure"] is None
    assert {g["label"]: g["count"] for g in report["groups"]} == {"Новый": 2, "БУ": 1, None: 1}
    assert report["groups"][-1]["label"] is None  # «не указан» в конце
    stock = await _report(client, h, source=source, group_by=table["k"]["На складе"])
    assert {g["label"]: g["count"] for g in stock["groups"]} == {"Да": 2, "Нет": 1, None: 1}
    quantity = table["k"]["Количество"]  # число и текст не группируются
    assert (await client.get(f"{TABLES}/{source}/report", params={"group_by": quantity}, headers=h)).status_code == 422


async def test_report_of_hidden_user_table_is_404(client, world):
    _, _, logins = world
    mgr = await _headers(client, logins, "a_manager")
    table = await _warehouse(client, mgr, visibility="private")
    plain = await _headers(client, logins, "other")
    resp = await client.get(
        f"{TABLES}/uct_{table['id']}/report", params={"group_by": table["k"]["Состояние"]}, headers=plain
    )
    assert resp.status_code == 404


async def test_meta_marks_groupable_columns_and_measure(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    deals = (await client.get(f"{TABLES}/deals/meta", headers=h)).json()
    groupable = {c["key"] for c in deals["columns"] if c["groupable"]}
    assert {"owner_name", "stage_name", "stage_kind", "client_name", "client_type", "currency"} <= groupable
    assert not groupable & {"amount", "title", "created_at", "notes", "id"}
    assert deals["measure"] == {"key": "amount", "label": "Сумма", "currency_key": "currency"}
    clients = (await client.get(f"{TABLES}/clients/meta", headers=h)).json()
    assert clients["measure"] is None and {"owner_name", "client_type", "status"} <= {
        c["key"] for c in clients["columns"] if c["groupable"]
    }
    items = (await client.get(f"{TABLES}/deal_items/meta", headers=h)).json()
    assert items["measure"]["key"] == "price"


# ── выгрузка таблицы ─────────────────────────────────────────────────────────
async def _export(client, h, source="deals", expect=200, **params):
    resp = await client.get(f"{TABLES}/{source}/export", params=_q(**params), headers=h)
    assert resp.status_code == expect, resp.text
    return resp


async def test_export_follows_columns_filters_and_sort(client, world):
    _, _, logins = world
    await _seed(client, world)
    h = await _headers(client, logins, "a_manager")
    resp = await _export(
        client,
        h,
        columns="title,stage_kind,amount,currency,closed_at",
        filters=[WON],
        sort=[{"field": "amount", "direction": "desc"}],
    )
    assert resp.headers["content-type"].startswith("text/csv")
    assert (
        'filename="table_deals_' in resp.headers["content-disposition"]
        and ".csv" in resp.headers["content-disposition"]
    )
    assert _csv(resp) == [
        ["Сделка", "Вид стадии", "Сумма", "Валюта", "Закрыта"],
        ["Монтаж", "Выиграна", "1000.00", "UAH", "20.11.2026"],
        ["Коммутатор", "Выиграна", "200.20", "USD", "20.11.2026"],
        ["Роутер", "Выиграна", "100.10", "USD", "20.11.2026"],
        ["ONU", "Выиграна", "50.00", "USD", "20.11.2026"],
    ]


async def test_export_default_columns_and_empty_cells(client, world):
    _, _, logins = world
    await _seed(client, world)
    rows = _csv(
        await _export(
            client,
            await _headers(client, logins, "a_admin"),
            filters=[{"field": "title", "op": "eq", "value": "Без менеджера"}],
        )
    )
    assert rows[0] == ["Сделка", "Клиент", "Стадия", "Сумма", "Валюта", "Менеджер", "Закрыта"]
    assert rows[1] == ["Без менеджера", "Ромашка", "Новая", "", "UAH", "", ""]  # пустые значения — пустые ячейки


async def test_export_is_scoped_to_company(client, world):
    _, _, logins = world
    await _seed(client, world)
    text = (await _export(client, await _headers(client, logins, "a_admin"), columns="title")).content.decode(
        "utf-8-sig"
    )
    assert "Чужая" not in text and "Роутер" in text
    foreign = _csv(await _export(client, await _headers(client, logins, "b_admin"), columns="title"))
    assert foreign == [["Сделка"], ["Чужая"]]


async def test_export_neutralizes_formulas(client, world):
    maker, ids, logins = world
    stages = await _stage_ids(client, await _headers(client, logins, "a_admin"))
    await _add_deal(
        world, stages["Новая"], ids["ca"], "a", "owner", title='=HYPERLINK("http://evil","click")', notes="@SUM(A1)"
    )
    rows = _csv(await _export(client, await _headers(client, logins, "a_admin"), columns="title,notes"))
    assert rows[1] == ['\'=HYPERLINK("http://evil","click")', "'@SUM(A1)"]


async def test_export_requires_manager_for_crm_tables(client, world):
    _, _, logins = world
    await _seed(client, world)
    plain = await _headers(client, logins, "owner")
    for source in ("deals", "clients", "deal_items"):
        assert (await client.get(f"{TABLES}/{source}/export", headers=plain)).status_code == 403, source
    assert (
        await client.get(f"{TABLES}/deals/report/export", params={"group_by": "owner_name"}, headers=plain)
    ).status_code == 403
    for who in ("a_manager", "a_admin"):
        assert (
            await client.get(f"{TABLES}/deals/export", headers=await _headers(client, logins, who))
        ).status_code == 200


async def test_export_rejects_bad_requests(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_admin")
    assert (await client.get(f"{TABLES}/deals/export", params={"columns": "нет_такой"}, headers=h)).status_code == 422
    assert (
        await client.get(
            f"{TABLES}/deals/export", params=_q(filters=[{"field": "title", "op": "gt", "value": 1}]), headers=h
        )
    ).status_code == 422
    assert (await client.get(f"{TABLES}/deals/export", params={"sort": "[1,2"}, headers=h)).status_code == 422
    assert (await client.get(f"{TABLES}/nope/export", headers=h)).status_code == 404


async def test_export_refuses_to_truncate(client, world, monkeypatch):
    _, _, logins = world
    await _seed(client, world)
    monkeypatch.setattr("src.services.table_query_service.MAX_EXPORT_ROWS", 3)
    h = await _headers(client, logins, "a_admin")
    resp = await client.get(f"{TABLES}/deals/export", headers=h)
    assert resp.status_code == 409 and "3" in resp.json()["detail"]
    ok = await client.get(
        f"{TABLES}/deals/export", params=_q(filters=[{"field": "title", "op": "eq", "value": "ONU"}]), headers=h
    )
    assert ok.status_code == 200  # сузили условия — выгружается


async def test_export_pages_through_all_rows(client, world, monkeypatch):
    """Выгрузка идёт постранично и не теряет строки на границах страниц."""
    _, _, logins = world
    await _seed(client, world)
    monkeypatch.setattr("src.services.table_query_service.EXPORT_PAGE", 2)
    rows = _csv(
        await _export(
            client, await _headers(client, logins, "a_admin"), columns="id", sort=[{"field": "id", "direction": "asc"}]
        )
    )
    ids_ = [int(r[0]) for r in rows[1:]]
    assert len(ids_) == 6 and ids_ == sorted(set(ids_))


async def test_export_of_user_table_for_viewer_formats_values(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")  # обычный пользователь выгружает таблицу, которую видит
    table = await _warehouse(client, h, visibility="shared")
    await _add(
        client,
        h,
        table,
        Название="Роутер",
        Количество=15,
        Поступило="2026-03-01",
        Состояние="Новый",
        **{"На складе": True},
    )
    await _add(client, h, table, Название="-кабель", Количество=12.5, **{"На складе": False})
    source = f"uct_{table['id']}"
    rows = _csv(await _export(client, h, source=source, columns=",".join(table["k"].values())))
    assert rows[0] == ["Название", "Количество", "Поступило", "На складе", "Состояние"]
    assert rows[1] == ["Роутер", "15", "01.03.2026", "Да", "Новый"]
    assert rows[2] == ["'-кабель", "12.5", "", "Нет", ""]  # дробное без лишних нулей, текст с «-» защищён от формулы
    assert (
        f'filename="table_{source}_'
        in (await client.get(f"{TABLES}/{source}/export", headers=h)).headers["content-disposition"]
    )


async def test_export_of_hidden_user_table_is_404(client, world):
    _, _, logins = world
    mgr = await _headers(client, logins, "a_manager")
    table = await _warehouse(client, mgr, visibility="private")
    plain = await _headers(client, logins, "other")
    assert (await client.get(f"{TABLES}/uct_{table['id']}/export", headers=plain)).status_code == 404
    assert (
        await client.get(
            f"{TABLES}/uct_{table['id']}/report/export", params={"group_by": table["k"]["Состояние"]}, headers=plain
        )
    ).status_code == 404


# ── выгрузка сводки ──────────────────────────────────────────────────────────
async def _report_export(client, h, source="deals", expect=200, **params):
    resp = await client.get(f"{TABLES}/{source}/report/export", params=_q(**params), headers=h)
    assert resp.status_code == expect, resp.text
    return resp


async def test_report_export_has_column_per_currency_and_total_row(client, world):
    _, _, logins = world
    await _seed(client, world)
    h = await _headers(client, logins, "a_manager")
    resp = await _report_export(client, h, group_by="owner_name", filters=[WON])
    assert 'filename="report_deals_' in resp.headers["content-disposition"]
    assert _csv(resp) == [
        ["Менеджер", "Количество", "Сумма, UAH", "Сумма, USD"],
        ["a_manager", "3", "1000.00", "300.30"],
        ["owner", "1", "", "50.00"],
        ["Итого", "4", "1000.00", "350.30"],
    ]


async def test_report_export_unassigned_and_truncation(client, world, monkeypatch):
    _, _, logins = world
    await _seed(client, world)
    h = await _headers(client, logins, "a_admin")
    rows = _csv(await _report_export(client, h, group_by="owner_name"))
    assert [r[0] for r in rows] == ["Менеджер", "a_manager", "owner", "Не указан", "Итого"]
    monkeypatch.setattr("src.services.table_query_service.MAX_REPORT_GROUPS", 1)
    rows = _csv(await _report_export(client, h, group_by="owner_name"))
    assert rows[-2][0] == "…ещё групп: 2" and rows[-1][0] == "Итого" and rows[-1][1] == "6"


async def test_report_export_neutralizes_formulas_in_group_labels(client, world):
    maker, ids, logins = world
    async with maker() as s:
        evil = ClientModel(name="=cmd|' /C calc'!A0", workspace_id=ids["a"], owner_id=ids["owner"])
        s.add(evil)
        await s.commit()
        evil_id = evil.id
    stages = await _stage_ids(client, await _headers(client, logins, "a_admin"))
    await _add_deal(world, stages["Новая"], evil_id, "a", "owner", title="y")
    rows = _csv(await _report_export(client, await _headers(client, logins, "a_admin"), group_by="client_name"))
    labels = [r[0] for r in rows]
    assert rows[0][0] == "Клиент"
    assert "'=cmd|' /C calc'!A0" in labels and "=cmd|' /C calc'!A0" not in labels


async def test_report_export_of_user_table_for_viewer(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    table = await _warehouse(client, h, visibility="shared")
    await _add(client, h, table, Название="a", Состояние="Новый")
    await _add(client, h, table, Название="b", Состояние="Новый")
    rows = _csv(await _report_export(client, h, source=f"uct_{table['id']}", group_by=table["k"]["Состояние"]))
    assert rows == [["Состояние", "Количество"], ["Новый", "2"], ["Итого", "2"]]  # без денег — только количество


async def test_report_export_rejects_bad_group(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "a_admin")
    assert (
        await client.get(f"{TABLES}/deals/report/export", params={"group_by": "amount"}, headers=h)
    ).status_code == 422
    assert (await client.get(f"{TABLES}/deals/report/export", headers=h)).status_code == 422
    assert (await client.get(f"{TABLES}/nope/report/export", params={"group_by": "x"}, headers=h)).status_code == 404
