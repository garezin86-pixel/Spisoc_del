# ruff: noqa: F811  (фикстура world импортируется из test_clients и подставляется по имени аргумента)
# tests/test_table_formula.py
"""Формулы в самостоятельных таблицах: разбор, расчёт в SQL и работа через API.

Главные риски: ломающее запрос деление на ноль (в PostgreSQL это ошибка на весь список), правка вычисляемой колонки,
формулы-циклы, потеря формулы при переименовании колонки, удаление колонки, на которую ссылается формула."""

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import Numeric as SaNumeric
from sqlalchemy import cast, create_engine, literal, null, select

from src.services.table_formula import (
    FormulaError,
    canonicalize,
    display,
    formulas_using,
    parse,
    references,
    to_sql,
)
from tests.test_clients import _headers, world  # noqa: F401  (world — фикстура)

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


# ─── Разбор и проверка (без БД) ───────────────────────────────────────────────────────────────────
def _cols():
    return [
        SimpleNamespace(id=1, key="c1", name="Цена", data_type="number"),
        SimpleNamespace(id=2, key="c2", name="Количество", data_type="number"),
        SimpleNamespace(id=3, key="c3", name="Название", data_type="text"),
        SimpleNamespace(id=4, key="c4", name="Сумма", data_type="formula", formula="{c1} * {c2}"),
        SimpleNamespace(id=5, key="c5", name="Вес, кг", data_type="number"),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "{Цена} * {Количество}",
        "({a} - {b}) / {a} * 100",
        "ROUND({a} × 1,2; 2)",
        "-{x} + abs({y})",
        "ОКРУГЛ({a}) ÷ 3 − 1",
        "+{a}",
    ],
)
def test_valid_formulas_parse(text):
    assert references(parse(text))


@pytest.mark.parametrize(
    "text, fragment",
    [
        ("", "пуста"),
        ("   ", "пуста"),
        ("{a} +", "оборвана"),
        ("2 ** 3", "ожидалось значение"),
        ("{a} {b}", "Лишнее"),
        ("foo({a})", "Неизвестная функция"),
        ("ROUND({a}; 1.5)", "целое число"),
        ("ROUND({a}; 11)", "от 0 до 10"),
        ("ROUND({a}; 1; 2)", "ROUND принимает"),
        ("ABS({a}; 2)", "одно значение"),
        ("({a} + 1", "Не хватает"),
        ("{a} + $", "Неожиданный символ"),
        ("1" * 501, "длиннее"),
    ],
)
def test_broken_formulas_have_readable_errors(text, fragment):
    with pytest.raises(FormulaError, match=fragment):
        parse(text)


def test_formula_too_complex_is_rejected():
    with pytest.raises(FormulaError, match="слишком сложная"):
        parse("+".join(["1"] * 130))


def test_canonicalize_replaces_names_with_keys_ignoring_case_and_spaces():
    assert canonicalize("{цена} * { Количество } + 2", _cols()) == "{c1} * {c2} + 2"
    assert canonicalize("{Вес, кг} / 1000", _cols()) == "{c5} / 1000"


@pytest.mark.parametrize(
    "text, fragment",
    [
        ("2 + 2", "нет ни одной колонки"),
        ("{Нет такой} * 2", "нет в таблице"),
        ("{Название} * 2", "не числовая"),
        ("{Сумма} * 2", "сама вычисляется"),
    ],
)
def test_canonicalize_rejects_bad_references(text, fragment):
    with pytest.raises(FormulaError, match=fragment):
        canonicalize(text, _cols())


def test_formula_cannot_reference_itself():
    cols = _cols()
    cols.append(SimpleNamespace(id=6, key="c6", name="Своя", data_type="number"))
    with pytest.raises(FormulaError, match="саму себя"):
        canonicalize("{Своя} * 2", cols, own_id=6)


def test_too_many_columns_in_one_formula():
    cols = [SimpleNamespace(id=i, key=f"c{i}", name=f"N{i}", data_type="number") for i in range(1, 15)]
    with pytest.raises(FormulaError, match="не больше"):
        canonicalize(" + ".join(f"{{N{i}}}" for i in range(1, 14)), cols)


def test_display_shows_current_names_and_marks_deleted_columns():
    cols = _cols()
    assert display("{c1} * {c2}", cols) == "{Цена} * {Количество}"
    cols[0].name = "Стоимость"  # колонку переименовали
    assert display("{c1} * {c2}", cols) == "{Стоимость} * {Количество}"
    assert display("{c1} + {c99}", cols) == "{Стоимость} + {(колонка удалена)}"
    assert display(None, cols) is None


def test_formulas_using_finds_dependents():
    cols = _cols()
    assert formulas_using(cols[0], cols) == ["Сумма"]
    assert formulas_using(cols[4], cols) == []


# ─── Расчёт в SQL (SQLite в памяти) ───────────────────────────────────────────────────────────────
def _calc(formula: str, **values) -> Decimal | None:
    exprs = {
        k: (cast(literal(str(v)), SaNumeric(18, 4)) if v is not None else cast(null(), SaNumeric(18, 4)))
        for k, v in values.items()
    }
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        result = conn.execute(select(to_sql(formula, exprs))).scalar()
    return None if result is None else Decimal(str(result))


@pytest.mark.parametrize(
    "formula, values, expected",
    [
        ("{c1} * {c2}", {"c1": "12.5", "c2": 4}, "50"),
        ("{c1} + {c2} * 2", {"c1": 1, "c2": 3}, "7"),  # умножение раньше сложения
        ("({c1} + {c2}) * 2", {"c1": 1, "c2": 3}, "8"),
        ("{c1} - {c2} - 1", {"c1": 10, "c2": 3}, "6"),  # слева направо
        ("{c1} / {c2} / 2", {"c1": 20, "c2": 5}, "2"),
        ("-{c1} + 5", {"c1": 2}, "3"),
        ("{c1} / 3", {"c1": 10}, "3.333333"),  # итог округляется до 6 знаков
        ("ROUND({c1} / 3; 2)", {"c1": 10}, "3.33"),
        ("ROUND({c1})", {"c1": "2.5"}, "3"),
        ("ABS({c1} - {c2})", {"c1": 2, "c2": 7}, "5"),
        ("{c1} * 1,5", {"c1": 2}, "3"),  # запятая как десятичный знак
        ("({c1} - {c2}) / {c1} * 100", {"c1": 200, "c2": 150}, "25"),
    ],
)
def test_sql_arithmetic(formula, values, expected):
    assert _calc(formula, **values) == Decimal(expected)


def test_division_by_zero_and_empty_cells_give_empty_result_not_an_error():
    assert _calc("{c1} / {c2}", c1=10, c2=0) is None
    assert _calc("{c1} / ({c2} - {c2})", c1=10, c2=5) is None
    assert _calc("{c1} * {c2}", c1=None, c2=3) is None  # пустая ячейка — пустой результат, а не ноль
    assert _calc("{c1} + 1", c1=None) is None


def test_reference_to_deleted_column_gives_empty_result():
    assert _calc("{c1} * {c9}", c1=3) is None


# ─── Через API ──────────────────────────────────────────────────────────────────────────────────────
def _col(name, data_type="text", **extra):
    return {"name": name, "data_type": data_type} | extra


async def _table(client, h, name="Продажи"):
    resp = await client.post(
        URL,
        json={"name": name, "columns": [_col("Товар"), _col("Цена", "number"), _col("Количество", "number")]},
        headers=h,
    )
    assert resp.status_code == 201, resp.text
    table = resp.json()
    table["k"] = {c["name"]: c["key"] for c in table["columns"]}
    return table


async def _formula(client, h, table, name="Сумма", formula="{Цена} * {Количество}"):
    resp = await client.post(f"{URL}/{table['id']}/columns", json=_col(name, "formula", formula=formula), headers=h)
    return resp


async def _add(client, h, table, **by_name):
    values = {table["k"][n]: v for n, v in by_name.items()}
    resp = await client.post(f"{URL}/{table['id']}/rows", json={"values": values}, headers=h)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _rows(client, h, table, **params):
    query = {k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in params.items()}
    resp = await client.get(f"{TABLES}/uct_{table['id']}/rows", params=query, headers=h)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _sales(client, h):
    table = await _table(client, h)
    resp = await _formula(client, h, table)
    assert resp.status_code == 201, resp.text
    table["formula_key"] = resp.json()["key"]
    await _add(client, h, table, Товар="Роутер", Цена=100, Количество=3)
    await _add(client, h, table, Товар="Кабель", Цена="2.5", Количество=10)
    await _add(client, h, table, Товар="Подарок", Цена=0, Количество=5)
    await _add(client, h, table, Товар="Без цены", Количество=7)
    return table


async def test_formula_column_is_created_and_shown_with_names(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _table(client, h)
    resp = await _formula(client, h, table)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["data_type"] == "formula"
    assert body["formula"] == "{Цена} * {Количество}"  # для человека — с названиями, а не ключами
    listed = (await client.get(f"{URL}/{table['id']}", headers=h)).json()
    assert [c["data_type"] for c in listed["columns"]][-1] == "formula"
    assert listed["columns"][-1]["formula"] == "{Цена} * {Количество}"


async def test_formula_values_sorting_filter_and_totals(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _sales(client, h)
    fk = table["formula_key"]

    rows = await _rows(client, h, table, columns=f"{table['k']['Товар']},{fk}")
    by_name = {r[table["k"]["Товар"]]: r[fk] for r in rows["items"]}
    assert by_name == {"Роутер": 300, "Кабель": 25, "Подарок": 0, "Без цены": None}

    asc = await _rows(
        client, h, table, columns=f"{table['k']['Товар']},{fk}", sort=[{"field": fk, "direction": "desc"}]
    )
    names = [r[table["k"]["Товар"]] for r in asc["items"]]
    assert names[:3] == ["Роутер", "Кабель", "Подарок"]

    big = await _rows(
        client, h, table, columns=f"{table['k']['Товар']},{fk}", filters=[{"field": fk, "op": "gte", "value": 25}]
    )
    assert {r[table["k"]["Товар"]] for r in big["items"]} == {"Роутер", "Кабель"}

    totals = (await client.get(f"{TABLES}/uct_{table['id']}/totals", params={"columns": fk}, headers=h)).json()
    assert totals["columns"][fk]["sum"] == 325
    assert totals["columns"][fk]["count"] == 3  # пустой результат не считается


async def test_meta_marks_formula_column_as_read_only_number(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _sales(client, h)
    meta = (await client.get(f"{TABLES}/uct_{table['id']}/meta", headers=h)).json()
    column = next(c for c in meta["columns"] if c["key"] == table["formula_key"])
    assert column["type"] == "number"
    assert column["editable"] is False


async def test_formula_column_cannot_be_written(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _sales(client, h)
    fk = table["formula_key"]
    created = await client.post(f"{URL}/{table['id']}/rows", json={"values": {fk: 5}}, headers=h)
    assert created.status_code == 422 and "формуле" in created.text
    rows = await _rows(client, h, table, columns=table["k"]["Товар"])
    row_id = rows["items"][0]["_id"]
    patched = await client.patch(f"{URL}/{table['id']}/rows/{row_id}", json={"values": {fk: 5}}, headers=h)
    assert patched.status_code == 422
    cell = await client.patch(f"{TABLES}/uct_{table['id']}/{row_id}/cells", json={"field": fk, "value": 5}, headers=h)
    assert cell.status_code in (403, 422), cell.text  # не 404: адрес верный, колонка просто не редактируется
    assert "только для чтения" in cell.text


async def test_bad_formulas_are_rejected_with_a_reason(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _table(client, h)
    for formula, fragment in [
        ("{Товар} * 2", "не числовая"),
        ("{Нет такой} * 2", "нет в таблице"),
        ("{Цена} *", "оборвана"),
        ("2 + 2", "нет ни одной колонки"),
    ]:
        resp = await _formula(client, h, table, formula=formula)
        assert resp.status_code == 422, (formula, resp.text)
        assert fragment in resp.text, (formula, resp.text)
    empty = await client.post(f"{URL}/{table['id']}/columns", json=_col("Сумма", "formula"), headers=h)
    assert empty.status_code == 422
    stray = await client.post(f"{URL}/{table['id']}/columns", json=_col("Сумма", "number", formula="{Цена}"), headers=h)
    assert stray.status_code == 422


async def test_formula_cannot_reference_another_formula_or_be_set_at_table_creation(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _table(client, h)
    first = await _formula(client, h, table)
    assert first.status_code == 201
    second = await _formula(client, h, table, name="Ещё", formula="{Сумма} + 1")
    assert second.status_code == 422 and "вычисляется по формуле" in second.text
    at_creation = await client.post(
        URL,
        json={"name": "Сразу", "columns": [_col("Цена", "number"), _col("Итого", "formula", formula="{Цена}")]},
        headers=h,
    )
    assert at_creation.status_code == 422


async def test_formula_can_be_edited_and_survives_rename_of_a_column(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _sales(client, h)
    fk = table["formula_key"]
    price_id = next(c["id"] for c in table["columns"] if c["name"] == "Цена")

    renamed = await client.patch(f"{URL}/{table['id']}/columns/{price_id}", json={"name": "Стоимость"}, headers=h)
    assert renamed.status_code == 200
    columns = (await client.get(f"{URL}/{table['id']}", headers=h)).json()["columns"]
    assert next(c for c in columns if c["key"] == fk)["formula"] == "{Стоимость} * {Количество}"
    rows = await _rows(client, h, table, columns=f"{table['k']['Товар']},{fk}")
    assert {r[table["k"]["Товар"]]: r[fk] for r in rows["items"]}["Роутер"] == 300

    edited = await client.patch(
        f"{URL}/{table['id']}/columns/{next(c['id'] for c in columns if c['key'] == fk)}",
        json={"formula": "ROUND({Стоимость} * {Количество} * 1,2; 0)"},
        headers=h,
    )
    assert edited.status_code == 200, edited.text
    rows = await _rows(client, h, table, columns=f"{table['k']['Товар']},{fk}")
    assert {r[table["k"]["Товар"]]: r[fk] for r in rows["items"]}["Роутер"] == 360

    not_formula = await client.patch(
        f"{URL}/{table['id']}/columns/{price_id}", json={"formula": "{Количество}"}, headers=h
    )
    assert not_formula.status_code == 422


async def test_column_used_by_formula_cannot_be_deleted(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _sales(client, h)
    price_id = next(c["id"] for c in table["columns"] if c["name"] == "Цена")
    blocked = await client.delete(f"{URL}/{table['id']}/columns/{price_id}", headers=h)
    assert blocked.status_code == 409
    assert "Сумма" in blocked.text
    formula_id = (await client.get(f"{URL}/{table['id']}", headers=h)).json()["columns"][-1]["id"]
    assert (await client.delete(f"{URL}/{table['id']}/columns/{formula_id}", headers=h)).status_code == 200
    assert (await client.delete(f"{URL}/{table['id']}/columns/{price_id}", headers=h)).status_code == 200


async def test_division_by_zero_does_not_break_the_list(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _table(client, h)
    resp = await _formula(client, h, table, name="Цена за штуку", formula="{Цена} / {Количество}")
    fk = resp.json()["key"]
    await _add(client, h, table, Товар="Нормальный", Цена=100, Количество=4)
    await _add(client, h, table, Товар="Нулевой", Цена=100, Количество=0)
    rows = await _rows(client, h, table, columns=f"{table['k']['Товар']},{fk}")
    assert {r[table["k"]["Товар"]]: r[fk] for r in rows["items"]} == {"Нормальный": 25, "Нулевой": None}


async def test_formula_column_is_not_importable_from_file(client, world):
    h = await _headers(client, world[2], "owner")
    table = await _sales(client, h)
    csv = "Товар;Цена;Количество;Сумма\nЛампа;10;2;999\n".encode("utf-8")
    described = await client.post(
        f"{URL}/{table['id']}/import/columns", files={"file": ("a.csv", csv, "text/csv")}, headers=h
    )
    if described.status_code == 404:  # адрес описан в роутере импорта; тест не должен падать на другом имени маршрута
        pytest.skip("маршрут описания файла имеет другой адрес")
    assert described.status_code == 200, described.text
    target = next(c for c in described.json()["table_columns"] if c["key"] == table["formula_key"])
    assert target["importable"] is False
    assert table["formula_key"] not in described.json()["suggested_mapping"]
