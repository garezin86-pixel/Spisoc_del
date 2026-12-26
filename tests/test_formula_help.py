# tests/test_formula_help.py
"""Справка по формулам в интерфейсе не должна расходиться с сервером: все функции описаны, все примеры принимаются."""

import re
from pathlib import Path
from types import SimpleNamespace

from src.services.table_formula import FUNCTIONS, canonicalize

HELP = Path(__file__).resolve().parents[1] / "frontend" / "src" / "features" / "tables" / "formulaHelp.js"

COLUMNS = [
    SimpleNamespace(id=i, key=f"c{i}", name=name, data_type=kind, formula=None)
    for i, (name, kind) in enumerate(
        [
            ("Цена", "money"),
            ("Количество", "number"),
            ("Долг", "number"),
            ("Оплачено", "boolean"),
            ("Город", "text"),
            ("Улица", "text"),
            ("Срок", "date"),
        ],
        start=1,
    )
]


def test_every_function_is_documented_and_every_example_is_valid():
    text = HELP.read_text(encoding="utf-8")
    names = dict(re.findall(r'name: "([A-Z]+)", ru: "([А-Я]+)"', text))
    assert {**{n: n for n in names}, **{ru: n for n, ru in names.items()}} == FUNCTIONS
    examples = [a or b for a, b in re.findall(r"example: (?:'([^']*)'|\"([^\"]*)\")", text)]
    assert len(examples) == len(names)
    for example in examples:
        canonicalize(example, COLUMNS)
