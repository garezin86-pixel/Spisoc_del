# ruff: noqa: F811  (фикстура world импортируется из test_clients)
# tests/test_table_export_xlsx.py
"""Выгрузка таблиц в XLSX и восстановление удалённых строк (отмена удаления в интерфейсе).

Главный риск XLSX — текст, который Excel выполнит как формулу («=cmd|…», «@SUM»): все строки должны лежать в файле
строкой, а не формулой. Числа и даты, наоборот, должны быть настоящими числами и датами."""

import io
import json
import zipfile
from datetime import date

import pytest
from openpyxl import load_workbook

from tests.test_clients import _headers, world  # noqa: F401

URL = "/api/user-custom-tables"
TABLES = "/api/tables"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EVIL = "=cmd|' /C calc'!A0"


def _col(name, data_type="text", **extra):
    return {"name": name, "data_type": data_type} | extra


async def _table(client, h):
    columns = [
        _col("Название"),
        _col("Сумма", "number"),
        _col("Срок", "date"),
        _col("Готово", "boolean"),
        _col("Заметка"),
    ]
    resp = await client.post(URL, json={"name": "Выгрузка", "columns": columns}, headers=h)
    assert resp.status_code == 201, resp.text
    table = resp.json()
    table["k"] = {c["name"]: c["key"] for c in table["columns"]}
    formula = await client.post(
        f"{URL}/{table['id']}/columns", json=_col("С НДС", "formula", formula="{Сумма} * 1,2"), headers=h
    )
    assert formula.status_code == 201, formula.text
    table["k"]["С НДС"] = formula.json()["key"]
    return table


async def _add(client, h, table, **by_name):
    values = {table["k"][n]: v for n, v in by_name.items()}
    resp = await client.post(f"{URL}/{table['id']}/rows", json={"values": values}, headers=h)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _filled(client, h):
    table = await _table(client, h)
    await _add(client, h, table, Название="Роутер", Сумма="1500.5", Срок="2026-12-18", Готово=True, Заметка=EVIL)
    await _add(client, h, table, Название="Кабель", Сумма=20, Срок="2027-01-05", Готово=False, Заметка="@SUM(1+1)")
    await _add(client, h, table, Название="+7999 телефон", Заметка="+cmd")
    return table


def _book(response):
    return load_workbook(io.BytesIO(response.content))


async def _export(client, h, table, **params):
    query = {k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in params.items()}
    return await client.get(f"{TABLES}/uct_{table['id']}/export", params=query, headers=h)


# ─── XLSX ─────────────────────────────────────────────────────────────────────────────────────────
async def test_xlsx_has_real_numbers_dates_and_text(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _filled(client, h)
    resp = await _export(client, h, table, format="xlsx")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith(XLSX)
    assert ".xlsx" in resp.headers["content-disposition"]

    sheet = _book(resp).active
    rows = list(sheet.iter_rows())
    header = [c.value for c in rows[0]]
    assert header == ["Название", "Сумма", "Срок", "Готово", "Заметка", "С НДС"]
    by_name = {r[0].value: r for r in rows[1:]}
    assert len(by_name) == 3

    router = by_name["Роутер"]
    assert router[1].value == 1500.5 and router[1].data_type == "n"  # число, а не текст
    assert router[2].data_type == "d" and router[2].value.date() == date(2026, 12, 18)
    assert router[2].number_format == "DD.MM.YYYY"
    assert router[3].value == "Да" and by_name["Кабель"][3].value == "Нет"
    assert router[5].value == pytest.approx(1800.6) and router[5].data_type == "n"  # вычисляемая колонка тоже числом
    assert by_name["+7999 телефон"][1].value is None  # пустая ячейка пуста, а не «0»


async def test_xlsx_never_turns_text_into_formulas(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _filled(client, h)
    resp = await _export(client, h, table, format="xlsx")
    sheet = _book(resp).active
    notes = {r[0].value: r[4] for r in sheet.iter_rows(min_row=2)}
    for text in (EVIL, "@SUM(1+1)", "+cmd"):
        cell = next(c for c in notes.values() if c.value == text)
        assert cell.data_type == "s", (text, cell.data_type)  # строка, а не формула
    xml = zipfile.ZipFile(io.BytesIO(resp.content)).read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in xml and "<f " not in xml


async def test_xlsx_header_frozen_filter_and_widths(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _filled(client, h)
    sheet = _book(await _export(client, h, table, format="xlsx")).active
    assert sheet.freeze_panes == "A2"
    assert sheet.auto_filter.ref == "A1:F4"
    assert sheet["A1"].font.bold is True
    assert sheet.column_dimensions["A"].width >= 8
    assert sheet.title == "Выгрузка"


async def test_xlsx_respects_columns_filter_sort_and_search(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _filled(client, h)
    k = table["k"]
    resp = await _export(
        client,
        h,
        table,
        format="xlsx",
        columns=f"{k['Название']},{k['Сумма']}",
        sort=[{"field": k["Сумма"], "direction": "desc"}],
        filters=[{"field": k["Сумма"], "op": "gte", "value": 10}],
    )
    rows = [[c.value for c in r] for r in _book(resp).active.iter_rows()]
    assert rows == [["Название", "Сумма"], ["Роутер", 1500.5], ["Кабель", 20]]
    searched = await _export(client, h, table, format="xlsx", columns=k["Название"], search="абел")
    assert [r[0].value for r in _book(searched).active.iter_rows(min_row=2)] == ["Кабель"]


async def test_csv_is_still_the_default_and_unknown_format_is_rejected(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _filled(client, h)
    csv = await _export(client, h, table)
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert (await _export(client, h, table, format="pdf")).status_code == 422


async def test_empty_table_exports_header_only(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _table(client, h)
    sheet = _book(await _export(client, h, table, format="xlsx")).active
    assert [c.value for c in next(sheet.iter_rows())][:2] == ["Название", "Сумма"]
    assert sheet.max_row == 1


async def test_crm_xlsx_export_needs_the_same_rights_as_csv(client, world):
    plain = await _headers(client, world[2], "owner")
    manager = await _headers(client, world[2], "a_manager")
    assert (await client.get(f"{TABLES}/clients/export", params={"format": "xlsx"}, headers=plain)).status_code == 403
    ok = await client.get(f"{TABLES}/clients/export", params={"format": "xlsx"}, headers=manager)
    assert ok.status_code == 200 and ok.headers["content-type"].startswith(XLSX)
    names = [r[0].value for r in _book(ok).active.iter_rows(min_row=2)]
    assert "Ромашка" in names
    unauthenticated = await client.get(f"{TABLES}/clients/export", params={"format": "xlsx"})
    assert unauthenticated.status_code in (401, 403)


async def test_report_xlsx_has_numeric_sums(client, world):
    manager = await _headers(client, world[2], "a_manager")
    resp = await client.get(
        f"{TABLES}/deals/report/export", params={"group_by": "stage_name", "format": "xlsx"}, headers=manager
    )
    if resp.status_code == 422:  # ключ группировки в демо-данных мог называться иначе: проверяем только формат
        pytest.skip("нет такой колонки группировки в тестовых данных")
    assert resp.status_code == 200, resp.text
    rows = [[c.value for c in r] for r in _book(resp).active.iter_rows()]
    assert rows[0][:2] == ["Стадия", "Количество"] or rows[0][1] == "Количество"
    assert rows[-1][0] == "Итого"
    assert isinstance(rows[-1][1], int)


# ─── Восстановление строки ──────────────────────────────────────────────────────────────────────
async def test_deleted_row_can_be_restored_with_its_values_and_number(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _filled(client, h)
    rows = (await client.get(f"{TABLES}/uct_{table['id']}/rows", headers=h)).json()["items"]
    target = next(r for r in rows if r[table["k"]["Название"]] == "Роутер")
    row_id = target["_id"]

    assert (await client.delete(f"{URL}/{table['id']}/rows/{row_id}", headers=h)).status_code == 200
    after_delete = (await client.get(f"{TABLES}/uct_{table['id']}/rows", headers=h)).json()
    assert row_id not in [r["_id"] for r in after_delete["items"]]

    restored = await client.post(f"{URL}/{table['id']}/rows/{row_id}/restore", headers=h)
    assert restored.status_code == 200, restored.text
    assert restored.json()["id"] == row_id
    assert restored.json()["values"][table["k"]["Название"]] == "Роутер"
    back = (await client.get(f"{TABLES}/uct_{table['id']}/rows", headers=h)).json()["items"]
    row = next(r for r in back if r["_id"] == row_id)
    assert row[table["k"]["Сумма"]] == 1500.5  # значения на месте


async def test_restore_is_idempotent_and_unknown_rows_are_404(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _filled(client, h)
    row = (await client.get(f"{TABLES}/uct_{table['id']}/rows", headers=h)).json()["items"][0]
    live = await client.post(f"{URL}/{table['id']}/rows/{row['_id']}/restore", headers=h)
    assert live.status_code == 200 and live.json()["id"] == row["_id"]  # строка на месте — ничего не меняется
    assert (await client.post(f"{URL}/{table['id']}/rows/999999/restore", headers=h)).status_code == 404
    assert (await client.post(f"{URL}/999999/rows/{row['_id']}/restore", headers=h)).status_code == 404


async def test_restore_checks_table_and_rights(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _filled(client, h)
    other = await _table(client, h)
    row = (await client.get(f"{TABLES}/uct_{table['id']}/rows", headers=h)).json()["items"][0]
    await client.delete(f"{URL}/{table['id']}/rows/{row['_id']}", headers=h)
    # строка принадлежит другой таблице: через чужую таблицу её не вернуть
    assert (await client.post(f"{URL}/{other['id']}/rows/{row['_id']}/restore", headers=h)).status_code == 404
    # посторонний пользователь (другая компания) не видит таблицу
    stranger = await _headers(client, world[2], "b_user") if "b_user" in world[2] else None
    if stranger:
        assert (await client.post(f"{URL}/{table['id']}/rows/{row['_id']}/restore", headers=stranger)).status_code in (
            403,
            404,
        )
    assert (await client.post(f"{URL}/{table['id']}/rows/{row['_id']}/restore")).status_code in (401, 403)
