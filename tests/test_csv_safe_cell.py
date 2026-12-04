# tests/test_csv_safe_cell.py
"""Защита ячеек CSV от формул (`safe_cell`): значащим считается первый символ после пробелов и невидимых знаков.

Было: перевод строки, пробел или невидимый знак перед «=» прятали формулу от защиты (повторный аудит).
"""

import pytest

from src.services.crm_export_service import safe_cell


@pytest.mark.parametrize(
    "value",
    [
        "=1+1",
        "@SUM(A1)",
        "+cmd|' /C calc'!A0",
        "-2+3+cmd",
        "\t=1+1",
        "\r=1+1",
        "\tтекст",
        "\n=1+1",
        '\n\n=HYPERLINK("http://x")',
        " =1+1",
        "   @SUM(A1)",
        "\u00a0=1+1",
        "\ufeff=1+1",
        "\u200b=1+1",
        "\u2060@x",
        "\n -cmd",
        "\x0b=1",
        "\x0c=1",
        "\u2028=1",
        "\u3000=1+1",
    ],
)
def test_formula_like_values_are_neutralized(value):
    assert safe_cell(value) == "'" + value


@pytest.mark.parametrize(
    "value",
    [
        "Роутер",
        "a=b",
        "email@example.com",
        "5 - 3",
        "+380 (50) 123-45-67",
        "-5",
        "-12,50",
        "  +7 999",
        " -5",
        "\n-5",
        "",
        "0",
        "x\n=1",
    ],
)
def test_ordinary_values_are_left_alone(value):
    assert safe_cell(value) == value


def test_none_and_numbers():
    assert safe_cell(None) == ""
    assert safe_cell(15) == "15"
    assert safe_cell(-3) == "-3"
    assert safe_cell(0) == "0"


def test_exports_use_the_same_protection(monkeypatch):
    """Таблицы и сводки выгружаются через те же защиты: проверка на уровне table_cell."""
    from src.services.crm_export_service import table_cell
    from src.services.table_registry import ColumnDef

    text_column = ColumnDef("title", "Название", "text", None)
    assert table_cell(text_column, "\n=1+1") == "'\n=1+1"
    assert table_cell(text_column, "Нормально") == "Нормально"
