# ruff: noqa: F811  (фикстура world импортируется из test_clients и подставляется по имени аргумента)
# tests/test_table_views.py
"""Сохранённые виды таблиц (Smart Tables, этап 8): личные и общие наборы колонок, фильтров и сортировки.

Главные риски: чужие личные виды, права на общие виды, сохранение вида с колонкой или операцией вне реестра,
утечка между компаниями, показ видов скрытых таблиц, потеря вида при удалении поля, устаревшие готовые виды.
"""

import json

import pytest
from sqlalchemy import select

from src.models.audit import AuditLog
from src.models.table_view import TableViewModel
from tests.test_clients import _headers, _user, world  # noqa: F401  (world — фикстура)

URL = "/api/table-views"
TABLES = "/api/tables"

WON = {"field": "stage_kind", "op": "eq", "value": "won"}


def _body(name="Мои продажи", source="deals", **extra) -> dict:
    return {
        "name": name,
        "source": source,
        "columns": ["owner_name", "title", "amount"],
        "filters": [WON],
        "sort": [{"field": "owner_name", "direction": "asc"}],
        **extra,
    }


async def _create(client, h, expect=201, **kwargs) -> dict:
    resp = await client.post(URL, json=_body(**kwargs), headers=h)
    assert resp.status_code == expect, resp.text
    return resp.json()


async def _names(client, h, **params) -> list[str]:
    resp = await client.get(URL, params=params, headers=h)
    assert resp.status_code == 200, resp.text
    return [v["name"] for v in resp.json() if not v["builtin"]]


# ── готовые виды ─────────────────────────────────────────────────────────────
async def test_builtin_views_listed_for_everyone(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")  # обычный пользователь
    views = (await client.get(URL, headers=h)).json()
    builtin = [v for v in views if v["builtin"]]
    assert "Продажи по менеджерам" in [v["name"] for v in builtin]
    assert all(v["can_edit"] is False and v["id"] is None and v["key"].startswith("builtin:") for v in builtin)
    assert all(v["visibility"] == "shared" for v in builtin)
    only_items = (await client.get(URL, params={"source": "deal_items"}, headers=h)).json()
    assert [v["source"] for v in only_items] and {v["source"] for v in only_items} == {"deal_items"}


async def test_every_builtin_view_is_valid_for_the_registry(client, world):
    """Готовый вид нельзя оставить устаревшим: каждый открывается реальным запросом строк без ошибок."""
    _, _, logins = world
    h = await _headers(client, logins, "a_admin")
    builtin = [v for v in (await client.get(URL, headers=h)).json() if v["builtin"]]
    assert len(builtin) >= 4
    for view in builtin:
        params = {
            "columns": ",".join(view["columns"]),
            "filters": json.dumps(view["filters"]),
            "sort": json.dumps(view["sort"]),
        }
        resp = await client.get(f"{TABLES}/{view['source']}/rows", params=params, headers=h)
        assert resp.status_code == 200, (view["key"], resp.text)
        assert resp.json()["columns"] == view["columns"]


async def test_unknown_source_filter_is_404(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    assert (await client.get(URL, params={"source": "nope"}, headers=h)).status_code == 404


# ── личные виды ──────────────────────────────────────────────────────────────
async def test_personal_view_roundtrip(client, world):
    _, ids, logins = world
    h = await _headers(client, logins, "other")
    view = await _create(client, h, name="  Мои продажи  ")
    assert view["name"] == "Мои продажи"
    assert view["key"] == f"view:{view['id']}" and view["builtin"] is False
    assert view["visibility"] == "private" and view["owner_id"] == ids["other"] and view["can_edit"] is True
    assert view["columns"] == ["owner_name", "title", "amount"]
    assert view["filters"] == [{"field": "stage_kind", "op": "eq", "value": "won"}]
    assert view["sort"] == [{"field": "owner_name", "direction": "asc"}]

    assert await _names(client, h) == ["Мои продажи"]
    got = (await client.get(f"{URL}/{view['id']}", headers=h)).json()
    assert got["id"] == view["id"] and got["columns"] == view["columns"]


async def test_personal_view_is_invisible_to_everyone_else(client, world):
    _, _, logins = world
    owner_h = await _headers(client, logins, "owner")
    view = await _create(client, owner_h)
    for who in ("other", "a_manager", "a_admin"):  # даже admin и manager своей компании
        h = await _headers(client, logins, who)
        assert await _names(client, h) == [], who
        assert (await client.get(f"{URL}/{view['id']}", headers=h)).status_code == 404, who
        assert (await client.patch(f"{URL}/{view['id']}", json={"name": "взлом"}, headers=h)).status_code == 404, who
        assert (await client.delete(f"{URL}/{view['id']}", headers=h)).status_code == 404, who
    assert await _names(client, owner_h) == ["Мои продажи"]  # и ничего не изменилось


async def test_empty_columns_means_source_defaults(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    view = await _create(client, h, columns=[], filters=[], sort=[])
    assert view["columns"] == [] and view["filters"] == [] and view["sort"] == []


async def test_duplicate_column_keys_are_collapsed(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    view = await _create(client, h, columns=["title", "amount", "title"])
    assert view["columns"] == ["title", "amount"]


# ── общие виды и права ───────────────────────────────────────────────────────
async def test_only_managers_create_shared_views(client, world):
    _, _, logins = world
    plain = await _headers(client, logins, "other")
    assert (await client.post(URL, json=_body(visibility="shared"), headers=plain)).status_code == 403
    for who in ("a_manager", "a_admin"):
        h = await _headers(client, logins, who)
        view = await _create(client, h, name=f"Общий {who}", visibility="shared")
        assert view["visibility"] == "shared"


async def test_shared_view_visible_to_company_editable_by_author_and_managers(client, world):
    _, ids, logins = world
    mgr = await _headers(client, logins, "a_manager")
    view = await _create(client, mgr, name="Для всех", visibility="shared")
    vid = view["id"]

    plain = await _headers(client, logins, "other")
    seen = (await client.get(f"{URL}/{vid}", headers=plain)).json()
    assert seen["name"] == "Для всех" and seen["can_edit"] is False
    assert await _names(client, plain) == ["Для всех"]
    # обычный пользователь не может ни менять, ни удалять чужой общий вид
    assert (await client.patch(f"{URL}/{vid}", json={"name": "X"}, headers=plain)).status_code == 403
    assert (await client.delete(f"{URL}/{vid}", headers=plain)).status_code == 403

    admin = await _headers(client, logins, "a_admin")  # admin правит общий вид другого человека
    assert (await client.get(f"{URL}/{vid}", headers=admin)).json()["can_edit"] is True
    resp = await client.patch(f"{URL}/{vid}", json={"name": "Переименован админом"}, headers=admin)
    assert resp.status_code == 200 and resp.json()["name"] == "Переименован админом"
    assert (await client.delete(f"{URL}/{vid}", headers=mgr)).status_code == 200
    assert await _names(client, plain) == []


# ── проверка по реестру ──────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "patch",
    [
        {"columns": ["owner_name", "нет_такой"]},
        {"filters": [{"field": "нет_такой", "op": "eq", "value": 1}]},
        {"filters": [{"field": "title", "op": "gt", "value": "x"}]},  # операция не для текста
        {"filters": [{"field": "stage_kind", "op": "eq", "value": "bogus"}]},  # значение не из списка
        {"filters": [{"field": "title", "op": "in", "value": []}]},
        {"sort": [{"field": "нет_такой", "direction": "asc"}]},
        {"sort": [{"field": "owner_name"}] * 4},  # больше трёх ключей
        {"filters": [WON] * 21},  # больше двадцати условий
    ],
)
async def test_definition_is_validated_against_the_registry(client, world, patch):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    resp = await client.post(URL, json={**_body(), **patch}, headers=h)
    assert resp.status_code == 422, resp.text
    assert await _names(client, h) == []  # ничего не сохранилось


@pytest.mark.parametrize("payload", [{"name": ""}, {"name": "   "}, {"name": "x" * 101}, {"source": ""}])
async def test_create_field_validation(client, world, payload):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    assert (await client.post(URL, json={**_body(), **payload}, headers=h)).status_code == 422


async def test_unknown_source_is_404(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    assert (await client.post(URL, json=_body(source="nope"), headers=h)).status_code == 404
    assert (await client.post(URL, json=_body(source="uct_99999"), headers=h)).status_code == 404


# ── уникальность названий и лимиты ───────────────────────────────────────────
async def test_names_unique_per_scope_case_insensitive(client, world):
    _, _, logins = world
    a = await _headers(client, logins, "owner")
    b = await _headers(client, logins, "other")
    await _create(client, a, name="Продажи")
    assert (await client.post(URL, json=_body(name="продажи"), headers=a)).status_code == 409
    await _create(client, a, name="Продажи", source="clients", columns=["name"], filters=[], sort=[])  # другой источник
    await _create(client, b, name="Продажи")  # у другого человека личные виды независимы

    mgr = await _headers(client, logins, "a_manager")
    await _create(client, mgr, name="Продажи", visibility="shared")  # личные и общие не пересекаются
    assert (await client.post(URL, json=_body(name="ПРОДАЖИ", visibility="shared"), headers=mgr)).status_code == 409


async def test_limits(client, world, monkeypatch):
    _, _, logins = world
    monkeypatch.setattr("src.services.table_view_service.MAX_PRIVATE_VIEWS_PER_USER", 2)
    monkeypatch.setattr("src.services.table_view_service.MAX_SHARED_VIEWS", 1)
    h = await _headers(client, logins, "other")
    await _create(client, h, name="1")
    await _create(client, h, name="2")
    assert (await client.post(URL, json=_body(name="3"), headers=h)).status_code == 409
    other = await _headers(client, logins, "owner")
    await _create(client, other, name="1")  # лимит личных — на человека

    mgr = await _headers(client, logins, "a_manager")
    await _create(client, mgr, name="S1", visibility="shared")
    assert (await client.post(URL, json=_body(name="S2", visibility="shared"), headers=mgr)).status_code == 409


# ── изменение ────────────────────────────────────────────────────────────────
async def test_update_changes_only_sent_fields_and_validates(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    view = await _create(client, h)
    url = f"{URL}/{view['id']}"

    resp = await client.patch(url, json={"name": "Новое имя"}, headers=h)
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "Новое имя" and body["columns"] == view["columns"] and body["filters"] == view["filters"]

    resp = await client.patch(url, json={"filters": [], "sort": [], "columns": ["title"]}, headers=h)
    assert resp.json()["filters"] == [] and resp.json()["sort"] == [] and resp.json()["columns"] == ["title"]

    # неверное определение отклоняется, вид остаётся прежним
    assert (await client.patch(url, json={"columns": ["нет_такой"]}, headers=h)).status_code == 422
    assert (await client.get(url, headers=h)).json()["columns"] == ["title"]


async def test_update_cannot_clear_required_fields_or_change_source(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    view = await _create(client, h)
    url = f"{URL}/{view['id']}"
    for payload in ({"name": None}, {"name": "  "}, {"columns": None}, {"visibility": None}, {"filters": None}):
        assert (await client.patch(url, json=payload, headers=h)).status_code == 422, payload
    # источник не меняется: лишнее поле игнорируется
    resp = await client.patch(url, json={"source": "clients", "name": "Тот же источник"}, headers=h)
    assert resp.status_code == 200 and resp.json()["source"] == "deals"


async def test_update_rename_collision(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    await _create(client, h, name="Первый")
    second = await _create(client, h, name="Второй")
    assert (await client.patch(f"{URL}/{second['id']}", json={"name": "первый"}, headers=h)).status_code == 409
    # то же имя самому себе — не конфликт
    assert (await client.patch(f"{URL}/{second['id']}", json={"name": "Второй"}, headers=h)).status_code == 200


async def test_visibility_changes(client, world):
    _, _, logins = world
    plain = await _headers(client, logins, "other")
    mgr = await _headers(client, logins, "a_manager")
    admin = await _headers(client, logins, "a_admin")

    own = await _create(client, plain)
    # обычный пользователь не может сделать вид общим
    assert (await client.patch(f"{URL}/{own['id']}", json={"visibility": "shared"}, headers=plain)).status_code == 403

    shared = await _create(client, mgr, name="Общий менеджера", visibility="shared")
    # чужой admin не может «спрятать» общий вид автора
    assert (
        await client.patch(f"{URL}/{shared['id']}", json={"visibility": "private"}, headers=admin)
    ).status_code == 403
    resp = await client.patch(f"{URL}/{shared['id']}", json={"visibility": "private"}, headers=mgr)  # автор может
    assert resp.status_code == 200 and resp.json()["visibility"] == "private"
    assert await _names(client, plain) == ["Мои продажи"]  # свой личный; общего больше нет

    resp = await client.patch(f"{URL}/{shared['id']}", json={"visibility": "shared"}, headers=mgr)  # и обратно
    assert resp.status_code == 200 and resp.json()["visibility"] == "shared"


async def test_visibility_change_checks_name_collision(client, world):
    _, _, logins = world
    mgr = await _headers(client, logins, "a_manager")
    await _create(client, mgr, name="Дубль", visibility="shared")
    personal = await _create(client, mgr, name="дубль")
    resp = await client.patch(f"{URL}/{personal['id']}", json={"visibility": "shared"}, headers=mgr)
    assert resp.status_code == 409


# ── удаление и аудит ─────────────────────────────────────────────────────────
async def test_delete_is_soft_and_frees_the_name(client, world):
    maker, _, logins = world
    h = await _headers(client, logins, "other")
    view = await _create(client, h, name="На удаление")
    assert (await client.delete(f"{URL}/{view['id']}", headers=h)).status_code == 200
    assert await _names(client, h) == []
    assert (await client.get(f"{URL}/{view['id']}", headers=h)).status_code == 404
    assert (await client.delete(f"{URL}/{view['id']}", headers=h)).status_code == 404
    async with maker() as s:  # строка на месте, но помечена
        row = (await s.execute(select(TableViewModel).where(TableViewModel.id == view["id"]))).scalar_one()
        assert row.deleted_at is not None
    await _create(client, h, name="На удаление")  # имя снова свободно


async def test_audit_events_carry_workspace_and_user(client, world):
    maker, ids, logins = world
    h = await _headers(client, logins, "a_manager")
    view = await _create(client, h, name="Аудит", visibility="shared")
    await client.patch(f"{URL}/{view['id']}", json={"name": "Аудит 2"}, headers=h)
    await client.delete(f"{URL}/{view['id']}", headers=h)
    async with maker() as s:
        rows = (
            (
                await s.execute(
                    select(AuditLog).where(AuditLog.entity_type == "table_views", AuditLog.entity_id == view["id"])
                )
            )
            .scalars()
            .all()
        )
    actions = {r.action.value if hasattr(r.action, "value") else r.action for r in rows}
    assert {"create", "update", "delete"} <= actions
    assert all(r.workspace_id == ids["a"] and r.user_id == ids["a_manager"] for r in rows)


# ── изоляция компаний ────────────────────────────────────────────────────────
async def test_views_are_isolated_between_companies(client, world):
    _, _, logins = world
    mgr = await _headers(client, logins, "a_manager")
    shared = await _create(client, mgr, name="Общий A", visibility="shared")
    personal = await _create(client, mgr, name="Личный A")

    foreign = await _headers(client, logins, "b_admin")  # админ другой компании: максимум прав
    assert await _names(client, foreign) == []
    for view in (shared, personal):
        url = f"{URL}/{view['id']}"
        assert (await client.get(url, headers=foreign)).status_code == 404
        assert (await client.patch(url, json={"name": "взлом"}, headers=foreign)).status_code == 404
        assert (await client.delete(url, headers=foreign)).status_code == 404
    # у компании B то же имя свободно, и виды A не затронуты
    await _create(client, foreign, name="Общий A", visibility="shared")
    assert sorted(await _names(client, mgr)) == ["Личный A", "Общий A"]


# ── скрытые источники ────────────────────────────────────────────────────────
async def _private_table(client, h) -> int:
    resp = await client.post(
        "/api/user-custom-tables",
        json={"name": "Секретная", "visibility": "private", "columns": [{"name": "Название", "data_type": "text"}]},
        headers=h,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_view_of_hidden_user_table_is_hidden(client, world):
    _, _, logins = world
    mgr = await _headers(client, logins, "a_manager")
    plain = await _headers(client, logins, "other")
    table_id = await _private_table(client, mgr)
    source = f"uct_{table_id}"

    # обычный пользователь не может сохранить вид скрытой таблицы: неотличимо от несуществующей
    assert (await client.post(URL, json={"name": "X", "source": source}, headers=plain)).status_code == 404
    assert (await client.get(URL, params={"source": source}, headers=plain)).status_code == 404

    view = await _create(
        client, mgr, name="Вид секретной", source=source, columns=[], filters=[], sort=[], visibility="shared"
    )
    assert await _names(client, plain) == []
    assert (await client.get(f"{URL}/{view['id']}", headers=plain)).status_code == 404
    assert await _names(client, mgr, source=source) == ["Вид секретной"]

    # таблицу открыли всем — вид появился
    resp = await client.patch(f"/api/user-custom-tables/{table_id}", json={"visibility": "shared"}, headers=mgr)
    assert resp.status_code == 200
    assert await _names(client, plain) == ["Вид секретной"]


async def test_user_table_view_uses_table_columns(client, world):
    _, _, logins = world
    h = await _headers(client, logins, "other")
    created = (
        await client.post(
            "/api/user-custom-tables",
            json={"name": "Склад", "visibility": "shared", "columns": [{"name": "Название", "data_type": "text"}]},
            headers=h,
        )
    ).json()
    key = created["columns"][0]["key"]
    source = f"uct_{created['id']}"
    view = await _create(
        client,
        h,
        name="Вид склада",
        source=source,
        columns=[key],
        filters=[{"field": key, "op": "contains", "value": "а"}],
        sort=[],
    )
    assert view["columns"] == [key]
    # колонка с таким ключом есть только у своей таблицы: в другой источник она не подходит
    assert (await client.post(URL, json=_body(name="Чужие колонки", columns=[key]), headers=h)).status_code == 422


# ── устаревшие определения ───────────────────────────────────────────────────
async def test_view_survives_deleted_custom_field(client, world):
    """Вид со ссылкой на удалённое поле не пропадает и не ломает список: интерфейс сам отбрасывает лишнее."""
    _, _, logins = world
    mgr = await _headers(client, logins, "a_manager")
    field = (
        await client.post(
            "/api/custom-fields", json={"entity_type": "deal", "name": "ЛС", "field_type": "text"}, headers=mgr
        )
    ).json()
    key = f"cf_{field['id']}"
    view = await _create(client, mgr, name="С полем", columns=["title", key], filters=[], sort=[])
    assert view["columns"] == ["title", key]

    assert (await client.delete(f"/api/custom-fields/{field['id']}", headers=mgr)).status_code == 200
    listed = [v for v in (await client.get(URL, headers=mgr)).json() if v["name"] == "С полем"]
    assert listed and listed[0]["columns"] == ["title", key]
    assert (await client.get(f"{URL}/{view['id']}", headers=mgr)).status_code == 200
    # но сохранить заново то же определение уже нельзя, а исправленное — можно
    assert (await client.patch(f"{URL}/{view['id']}", json={"columns": ["title", key]}, headers=mgr)).status_code == 422
    resp = await client.patch(f"{URL}/{view['id']}", json={"columns": ["title"]}, headers=mgr)
    assert resp.status_code == 200 and resp.json()["columns"] == ["title"]


async def test_deleted_author_keeps_shared_view(client, world):
    maker, ids, logins = world
    async with maker() as s:  # менеджер-автор «уволен»: owner_id обнуляется (ON DELETE SET NULL на уровне модели)
        extra = _user("m2", ids["a"], "manager")
        s.add(extra)
        await s.commit()
        extra_login, extra_id = extra.login, extra.id
    logins = {**logins, "m2": extra_login}
    h = await _headers(client, logins, "m2")
    view = await _create(client, h, name="Осиротеет", visibility="shared")
    async with maker() as s:
        row = (await s.execute(select(TableViewModel).where(TableViewModel.id == view["id"]))).scalar_one()
        row.owner_id = None
        await s.commit()
    assert extra_id != row.owner_id
    admin = await _headers(client, logins, "a_admin")
    got = (await client.get(f"{URL}/{view['id']}", headers=admin)).json()
    assert got["owner_id"] is None and got["can_edit"] is True  # общий вид без автора правят admin и manager
    plain = await _headers(client, logins, "other")
    assert (
        await _names(client, plain) == ["Осиротеет"]
        and (await client.get(f"{URL}/{view['id']}", headers=plain)).json()["can_edit"] is False
    )
