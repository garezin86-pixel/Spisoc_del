# src/services/table_formula.py
"""Формулы в самостоятельных таблицах (Smart Tables): разбор, проверка и превращение в SQL-выражение.

Язык намеренно маленький и безопасный: никакого eval, только арифметика над числовыми колонками этой же строки.

    {Цена} * {Количество}            ссылка на колонку — её название в фигурных скобках
    ({Выручка} - {Расходы}) / {Выручка} * 100
    ROUND({Сумма} * 1.2; 2)          ROUND(число; знаков) и ABS(число); по-русски ОКРУГЛ и МОДУЛЬ
    IF({Кол-во} > 10; 0.9; 1)        ЕСЛИ(условие; тогда; иначе), условие: = <> < > <= >=
    MIN({A}; {B}) · MAX({A}; 0)      МИН и МАКС, от 2 до 10 значений
    -{Скидка}                         + - * /  (также × ÷ −), скобки, унарный минус; дробная часть: точка или запятая

Правила:
  · ссылаться можно только на колонки типа «число» (не на другие формулы — так не бывает циклов);
  · пустая ячейка даёт пустой результат (NULL), а не ноль; деление на ноль тоже даёт пустой результат;
  · итог округляется до 6 знаков после запятой.

В БД формула хранится «канонически»: ссылки заменены на ключи колонок (`{c12}`), поэтому переименование колонки
её не ломает.
Пользователю формула показывается с названиями колонок.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from operator import eq, ge, gt, le, lt, ne
from typing import Any, Callable, Mapping, Sequence

from sqlalchemy import Numeric, case, cast, func, literal, null, or_
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import GenericFunction

from src.services.column_types import NUMERIC_TYPES

MAX_FORMULA_LENGTH = 500
MAX_NODES = 120
MAX_REFS = 12
RESULT_SCALE = 6

MAX_MINMAX_ARGS = 10
COMPARISONS = ("=", "<>", "<", ">", "<=", ">=")
FUNCTIONS = {
    "ROUND": "round",
    "ОКРУГЛ": "round",
    "ABS": "abs",
    "МОДУЛЬ": "abs",
    "IF": "if",
    "ЕСЛИ": "if",
    "MIN": "min",
    "МИН": "min",
    "MAX": "max",
    "МАКС": "max",
}
_KEY_REF = re.compile(r"\{(c\d+)\}")


class FormulaError(ValueError):
    """Ошибка формулы с понятным сообщением на русском (показывается пользователю как есть)."""


@dataclass(frozen=True)
class Token:
    kind: str  # num | ref | op | name | end
    text: str
    pos: int


_TOKEN = re.compile(
    r"""\s*(?:
        (?P<num>\d+(?:[.,]\d+)?)
      | (?P<ref>\{[^{}\n]{1,100}\})
      | (?P<op><>|!=|<=|>=|[-+*/×÷−();<>=])
      | (?P<name>[A-Za-zА-Яа-яЁё_]+)
    )""",
    re.VERBOSE,
)
_OP_ALIASES = {"×": "*", "÷": "/", "−": "-", "!=": "<>"}


def tokenize(text: str) -> list[Token]:
    if not text or not text.strip():
        raise FormulaError("Формула пуста")
    if len(text) > MAX_FORMULA_LENGTH:
        raise FormulaError(f"Формула длиннее {MAX_FORMULA_LENGTH} символов")
    tokens: list[Token] = []
    pos = 0
    while pos < len(text):
        if text[pos:].strip() == "":
            break
        m = _TOKEN.match(text, pos)
        if m is None:
            bad = text[pos:].lstrip()[:1]
            at = pos + (len(text[pos:]) - len(text[pos:].lstrip()))
            raise FormulaError(f"Неожиданный символ «{bad}» в позиции {at + 1}")
        kind = m.lastgroup or ""
        value = m.group(kind)
        start = m.start(kind)
        tokens.append(Token(kind, _OP_ALIASES.get(value, value) if kind == "op" else value, start))
        pos = m.end()
    tokens.append(Token("end", "", len(text)))
    return tokens


# ─── Разбор (рекурсивный спуск) в дерево из кортежей ─────────────────────────────────────────────
# ("num", Decimal) · ("ref", "имя или c12") · ("neg", узел) · ("bin", "+|-|*|/", левый, правый)
# · ("fn", "round|abs", [узлы])
Node = tuple[Any, ...]


class _Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.i = 0
        self.nodes = 0

    @property
    def tok(self) -> Token:
        return self.tokens[self.i]

    def take(self) -> Token:
        token = self.tokens[self.i]
        self.i += 1
        return token

    def _node(self, node: Node) -> Node:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise FormulaError("Формула слишком сложная")
        return node

    def parse(self) -> Node:
        node = self.expr()
        if self.tok.kind != "end":
            raise FormulaError(f"Лишнее «{self.tok.text}» в позиции {self.tok.pos + 1}")
        return node

    def expr(self) -> Node:
        node = self.term()
        while self.tok.kind == "op" and self.tok.text in tuple("+-"):
            op = self.take().text
            node = self._node(("bin", op, node, self.term()))
        return node

    def term(self) -> Node:
        node = self.unary()
        while self.tok.kind == "op" and self.tok.text in tuple("*/"):
            op = self.take().text
            node = self._node(("bin", op, node, self.unary()))
        return node

    def unary(self) -> Node:
        if self.tok.kind == "op" and self.tok.text == "-":
            self.take()
            return self._node(("neg", self.unary()))
        if self.tok.kind == "op" and self.tok.text == "+":
            self.take()
            return self.unary()
        return self.primary()

    def primary(self) -> Node:
        token = self.take()
        if token.kind == "num":
            try:
                return self._node(("num", Decimal(token.text.replace(",", "."))))
            except InvalidOperation:  # pragma: no cover — регулярка пропускает только цифры
                raise FormulaError(f"Неверное число «{token.text}»") from None
        if token.kind == "ref":
            return self._node(("ref", token.text[1:-1].strip()))
        if token.kind == "name":
            return self.function(token)
        if token.kind == "op" and token.text == "(":
            node = self.expr()
            self.expect(")")
            return node
        if token.kind == "end":
            raise FormulaError("Формула оборвана: после последнего знака ожидалось значение")
        raise FormulaError(f"Здесь ожидалось значение, а не «{token.text}» (позиция {token.pos + 1})")

    def expect(self, op: str) -> None:
        token = self.take()
        if token.kind != "op" or token.text != op:
            raise FormulaError(
                f"Ожидалось «{op}» в позиции {token.pos + 1}" if token.kind != "end" else f"Не хватает «{op}»"
            )

    def function(self, token: Token) -> Node:
        name = FUNCTIONS.get(token.text.upper())
        if name is None:
            raise FormulaError(
                f"Неизвестная функция «{token.text}». Доступны: IF (ЕСЛИ), MIN (МИН), MAX (МАКС), "
                "ROUND (ОКРУГЛ), ABS (МОДУЛЬ). "
                "Названия колонок пишите в фигурных скобках"
            )
        self.expect("(")
        if name == "if":
            return self.condition()
        args = [self.expr()]
        while self.tok.kind == "op" and self.tok.text == ";":
            self.take()
            args.append(self.expr())
        self.expect(")")
        if name in ("min", "max") and not 2 <= len(args) <= MAX_MINMAX_ARGS:
            raise FormulaError(f"{token.text.upper()} принимает от 2 до {MAX_MINMAX_ARGS} значений через «;»")
        if name == "abs" and len(args) != 1:
            raise FormulaError("ABS принимает одно значение")
        if name == "round":
            if len(args) not in (1, 2):
                raise FormulaError("ROUND принимает число и, через «;», количество знаков")
            if len(args) == 2:
                digits = args[1]
                if digits[0] != "num" or digits[1] != digits[1].to_integral_value() or not 0 <= digits[1] <= 10:
                    raise FormulaError("Количество знаков в ROUND — целое число от 0 до 10")
        return self._node(("fn", name, args))

    def condition(self) -> Node:
        """IF(левое сравнение правое; тогда; иначе) — открывающая скобка уже прочитана."""
        left = self.expr()
        token = self.take()
        if token.kind != "op" or token.text not in COMPARISONS:
            raise FormulaError("В IF первым идёт условие, например {Цена} > 100. Знаки: = <> < > <= >=")
        right = self.expr()
        self.expect(";")
        then = self.expr()
        self.expect(";")
        other = self.expr()
        self.expect(")")
        return self._node(("if", token.text, left, right, then, other))


def parse(text: str) -> Node:
    return _Parser(tokenize(text)).parse()


def _walk(node: Node):
    yield node
    if node[0] == "neg":
        yield from _walk(node[1])
    elif node[0] == "bin":
        yield from _walk(node[2])
        yield from _walk(node[3])
    elif node[0] == "if":
        for part in node[2:]:
            yield from _walk(part)
    elif node[0] == "fn":
        for arg in node[2]:
            yield from _walk(arg)


def references(node: Node) -> list[str]:
    """Имена (или ключи) колонок из формулы в порядке появления, без повторов."""
    seen: list[str] = []
    for item in _walk(node):
        if item[0] == "ref" and item[1] not in seen:
            seen.append(item[1])
    return seen


# ─── Проверка по колонкам таблицы и канонический вид ────────────────────────────────────────────
def canonicalize(text: str, columns: Sequence[Any], own_id: int | None = None) -> str:
    """Проверяет формулу и возвращает её с ключами вместо названий: `{Цена} * 2` → `{c12} * 2`.

    `columns` — живые колонки таблицы (нужны .id, .key, .name, .data_type). Бросает FormulaError."""
    node = parse(text)
    names = references(node)
    if not names:
        raise FormulaError(
            "В формуле нет ни одной колонки: укажите название колонки в фигурных скобках, например {Цена}"
        )
    if len(names) > MAX_REFS:
        raise FormulaError(f"В формуле не больше {MAX_REFS} разных колонок")
    by_name = {c.name.casefold(): c for c in columns}
    mapping: dict[str, str] = {}
    for name in names:
        column = by_name.get(name.casefold())
        if column is None:
            raise FormulaError(f"Колонки «{name}» нет в таблице")
        if column.id == own_id:
            raise FormulaError("Формула не может ссылаться на саму себя")
        if column.data_type == "formula":
            raise FormulaError(
                f"Колонка «{column.name}» сама вычисляется по формуле; ссылаться можно только на числовые колонки"
            )
        if column.data_type not in NUMERIC_TYPES:
            raise FormulaError(
                f"Колонка «{column.name}» не числовая, в формуле можно использовать только колонки типа «число»"
            )
        mapping[name] = column.key

    def replace(m: re.Match) -> str:
        return "{" + mapping[m.group(0)[1:-1].strip()] + "}"

    return re.sub(r"\{[^{}\n]{1,100}\}", replace, text).strip()


def display(canonical: str | None, columns: Sequence[Any]) -> str | None:
    """Формула для показа: ключи колонок заменены названиями (после переименования колонки тут уже новое имя)."""
    if canonical is None:
        return None
    names = {c.key: c.name for c in columns}
    return _KEY_REF.sub(
        lambda m: "{" + names.get(m.group(1), m.group(1)) + "}" if m.group(1) in names else "{(колонка удалена)}",
        canonical,
    )


def used_keys(canonical: str | None) -> set[str]:
    return set(_KEY_REF.findall(canonical or ""))


def formulas_using(column: Any, columns: Sequence[Any]) -> list[str]:
    """Названия формул-колонок, которые ссылаются на `column`."""
    return [c.name for c in columns if c.data_type == "formula" and column.key in used_keys(c.formula)]


# ─── Превращение в SQL ─────────────────────────────────────────────────────────────────────────────
class _Least(GenericFunction):
    name = "formula_least"
    type = Numeric()
    inherit_cache = True


class _Greatest(GenericFunction):
    name = "formula_greatest"
    type = Numeric()
    inherit_cache = True


@compiles(_Least)
def _least(element, compiler, **kw):
    return f"LEAST({compiler.process(element.clauses, **kw)})"


@compiles(_Least, "sqlite")
def _least_sqlite(element, compiler, **kw):
    return f"min({compiler.process(element.clauses, **kw)})"


@compiles(_Greatest)
def _greatest(element, compiler, **kw):
    return f"GREATEST({compiler.process(element.clauses, **kw)})"


@compiles(_Greatest, "sqlite")
def _greatest_sqlite(element, compiler, **kw):
    return f"max({compiler.process(element.clauses, **kw)})"


def _num(value: Decimal) -> Any:
    return cast(literal(format(value, "f")), Numeric(38, 12))


def to_sql(canonical: str, expr_by_key: Mapping[str, Any]) -> Any:
    """SQL-выражение формулы. `expr_by_key` — выражения числовых колонок (коррелированные подзапросы значения ячейки).

    Деление защищено NULLIF(…, 0): ноль в знаменателе даёт NULL, а не ошибку базы, которая сломала бы весь список."""
    node = parse(_KEY_REF.sub(lambda m: "{" + m.group(1) + "}", canonical))

    def build(n: Node) -> Any:
        kind = n[0]
        if kind == "num":
            return _num(n[1])
        if kind == "ref":
            expr = expr_by_key.get(n[1])
            return expr if expr is not None else cast(null(), Numeric(38, 12))  # колонку удалили: пусто
        if kind == "neg":
            return -build(n[1])
        if kind == "bin":
            left, right = build(n[2]), build(n[3])
            return {
                "+": lambda: left + right,
                "-": lambda: left - right,
                "*": lambda: left * right,
                "/": lambda: left / func.nullif(right, 0),
            }[n[1]]()
        if kind == "if":
            left, right = build(n[2]), build(n[3])
            compare = {"=": eq, "<>": ne, "<": lt, ">": gt, "<=": le, ">=": ge}[n[1]]
            # пустое значение в условии даёт пустой результат, а не ветку «иначе»
            return case(
                (or_(left.is_(None), right.is_(None)), cast(null(), Numeric(38, 12))),
                (compare(left, right), build(n[4])),
                else_=build(n[5]),
            )
        if kind == "fn":
            if n[1] in ("min", "max"):
                args = [build(a) for a in n[2]]
                # LEAST в PostgreSQL пропускает NULL, а min() в SQLite — нет: пустое всегда даёт пустое
                pick = _Least if n[1] == "min" else _Greatest
                return case((or_(*[a.is_(None) for a in args]), cast(null(), Numeric(38, 12))), else_=pick(*args))
            if n[1] == "abs":
                return func.abs(build(n[2][0]), type_=Numeric)
            digits = int(n[2][1][1]) if len(n[2]) == 2 else 0
            return func.round(build(n[2][0]), digits, type_=Numeric)
        raise FormulaError("Неизвестный элемент формулы")  # pragma: no cover

    return func.round(build(node), RESULT_SCALE, type_=Numeric)


def compile_for(canonical: str, columns: Sequence[Any], expr_for: Callable[[Any], Any]) -> Any:
    """Удобная обёртка: выражение формулы по колонкам таблицы (`expr_for(column)` — выражение колонки)."""
    return to_sql(canonical, {c.key: expr_for(c) for c in columns if c.data_type in NUMERIC_TYPES})
