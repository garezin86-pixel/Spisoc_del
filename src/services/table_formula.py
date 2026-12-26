# src/services/table_formula.py
"""Формулы в самостоятельных таблицах (Smart Tables): разбор, проверка типов и превращение в SQL-выражение.

Язык намеренно маленький и безопасный: никакого eval, только перечисленные операции над колонками этой же строки.

    {Цена} * {Количество}                 ссылка на колонку — её название в фигурных скобках
    IF(AND({Долг} > 0; NOT({Закрыт})); "должен"; "ок")        ЕСЛИ, И, ИЛИ, НЕ
    CONCAT(UPPER({Город}); ", "; TRIM({Улица}))                СЦЕПИТЬ, ПРОПИСН, СТРОЧН, СЖПРОБЕЛЫ
    {Срок} - TODAY()                       дата − дата = дни; дата ± число = дата
    YEAR({Срок}) · MONTH(…) · DAY(…)       ГОД, МЕСЯЦ, ДЕНЬ
    ROUND(x; 2) · ABS(x) · MIN(a; b) · MAX(a; b)

Правила:
  · результат — число, текст или дата; тип проверяется при сохранении (сравнение само по себе — не результат);
  · пустая ячейка даёт пустой результат, деление на ноль — тоже; исключение — CONCAT: пустые части пропускаются;
  · ссылаться на другие формулы можно, без циклов и не глубже MAX_DEPTH;
  · число округляется до 6 знаков; даты со временем берутся как день по Киеву; TODAY() — сегодня по Киеву.

В БД формула хранится «канонически»: ссылки заменены на ключи колонок (`{c12}`), поэтому переименование колонки
её не ломает. Пользователю формула показывается с названиями колонок.
"""

import re
from dataclasses import dataclass
from decimal import Decimal
from operator import eq, ge, gt, le, lt, ne
from typing import Any, Callable, Mapping, Sequence

from sqlalchemy import (
    Boolean,
    Date,
    Numeric,
    String,
    and_,
    case,
    cast,
    extract,
    func,
    literal,
    not_,
    null,
    or_,
    type_coerce,
)
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import GenericFunction

from src.services.column_types import NUMERIC_TYPES, TEXT_TYPES
from src.services.table_filters import today_local

MAX_FORMULA_LENGTH = 500
MAX_NODES = 120
MAX_REFS = 12
MAX_DEPTH = 5  # формула → формула → …: не длиннее этой цепочки
MAX_WEIGHT = 3000  # оценка размера SQL после подстановки вложенных формул
MAX_STRING = 200
MAX_ARGS = 10
RESULT_SCALE = 6

NUMBER, TEXT, DATE, BOOL, ANY = "number", "text", "date", "bool", "any"
RESULT_TYPES = (NUMBER, TEXT, DATE)
_NAMES = {NUMBER: "число", TEXT: "текст", DATE: "дата", BOOL: "условие", ANY: "пусто"}

# функция: (имя по-русски, минимум аргументов, максимум)
_FUNCTIONS: dict[str, tuple[str, int, int]] = {
    "IF": ("ЕСЛИ", 3, 3),
    "AND": ("И", 2, MAX_ARGS),
    "OR": ("ИЛИ", 2, MAX_ARGS),
    "NOT": ("НЕ", 1, 1),
    "MIN": ("МИН", 2, MAX_ARGS),
    "MAX": ("МАКС", 2, MAX_ARGS),
    "ABS": ("МОДУЛЬ", 1, 1),
    "ROUND": ("ОКРУГЛ", 1, 2),
    "CONCAT": ("СЦЕПИТЬ", 1, MAX_ARGS),
    "LOWER": ("СТРОЧН", 1, 1),
    "UPPER": ("ПРОПИСН", 1, 1),
    "TRIM": ("СЖПРОБЕЛЫ", 1, 1),
    "TODAY": ("СЕГОДНЯ", 0, 0),
    "YEAR": ("ГОД", 1, 1),
    "MONTH": ("МЕСЯЦ", 1, 1),
    "DAY": ("ДЕНЬ", 1, 1),
}
FUNCTIONS = {name: name for name in _FUNCTIONS} | {ru: name for name, (ru, _lo, _hi) in _FUNCTIONS.items()}


class FormulaError(ValueError):
    """Ошибка формулы с понятным сообщением на русском (показывается пользователю как есть)."""


def _at(message: str, pos: int) -> FormulaError:
    return FormulaError(f"{message} (позиция {pos + 1})")


# ─── Разбор ──────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Token:
    kind: str  # num | str | ref | op | name | end
    text: str
    pos: int
    end: int = 0


_TOKEN = re.compile(
    r"""\s*(?:
        (?P<num>\d+(?:[.,]\d+)?)
      | (?P<str>"(?:[^"]|"")*")
      | (?P<ref>\{[^{}\n]{1,100}\})
      | (?P<op><>|!=|<=|>=|[-+*/×÷−();<>=])
      | (?P<name>[A-Za-zА-Яа-яЁё_]+)
    )""",
    re.VERBOSE,
)
_OP_ALIASES = {"×": "*", "÷": "/", "−": "-", "!=": "<>"}
_COMPARE = {"=": eq, "<>": ne, "<": lt, ">": gt, "<=": le, ">=": ge}


def tokenize(text: str) -> list[Token]:
    if not text or not text.strip():
        raise FormulaError("Формула пуста")
    if len(text) > MAX_FORMULA_LENGTH:
        raise FormulaError(f"Формула длиннее {MAX_FORMULA_LENGTH} символов")
    tokens: list[Token] = []
    pos = 0
    while pos < len(text) and text[pos:].strip():
        match = _TOKEN.match(text, pos)
        if match is None:
            at = pos + (len(text[pos:]) - len(text[pos:].lstrip()))
            if text[at] == '"':
                raise _at("Не закрыта кавычка", at)
            raise _at(f"Неожиданный символ «{text[at]}»", at)
        kind = match.lastgroup or ""
        value = match.group(kind)
        if kind == "op":
            value = _OP_ALIASES.get(value, value)
        tokens.append(Token(kind, value, match.start(kind), match.end(kind)))
        pos = match.end()
    tokens.append(Token("end", "", len(text), len(text)))
    return tokens


@dataclass(frozen=True)
class Node:
    kind: str  # num | str | ref | neg | bin | cmp | fn
    value: Any
    args: tuple["Node", ...]
    pos: int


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

    def _node(self, kind: str, value: Any, args: Sequence[Node], pos: int) -> Node:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise FormulaError("Формула слишком сложная")
        return Node(kind, value, tuple(args), pos)

    def _is(self, *ops: str) -> bool:
        return self.tok.kind == "op" and self.tok.text in ops

    def parse(self) -> Node:
        node = self.expr()
        if self.tok.kind != "end":
            raise _at(f"Лишнее «{self.tok.text}»", self.tok.pos)
        return node

    def expr(self) -> Node:
        node = self.additive()
        if self._is(*_COMPARE):
            token = self.take()
            node = self._node("cmp", token.text, (node, self.additive()), token.pos)
        return node

    def additive(self) -> Node:
        node = self.term()
        while self._is("+", "-"):
            token = self.take()
            node = self._node("bin", token.text, (node, self.term()), token.pos)
        return node

    def term(self) -> Node:
        node = self.unary()
        while self._is("*", "/"):
            token = self.take()
            node = self._node("bin", token.text, (node, self.unary()), token.pos)
        return node

    def unary(self) -> Node:
        if self._is("-"):
            token = self.take()
            return self._node("neg", None, (self.unary(),), token.pos)
        if self._is("+"):
            self.take()
            return self.unary()
        return self.primary()

    def primary(self) -> Node:
        token = self.take()
        if token.kind == "num":
            return self._node("num", Decimal(token.text.replace(",", ".")), (), token.pos)
        if token.kind == "str":
            value = token.text[1:-1].replace('""', '"')
            if len(value) > MAX_STRING:
                raise _at(f"Текст в кавычках длиннее {MAX_STRING} символов", token.pos)
            return self._node("str", value, (), token.pos)
        if token.kind == "ref":
            return self._node("ref", token.text[1:-1].strip(), (), token.pos)
        if token.kind == "name":
            return self.function(token)
        if token.kind == "op" and token.text == "(":
            node = self.expr()
            self.expect(")")
            return node
        if token.kind == "end":
            raise FormulaError("Формула оборвана: после последнего знака ожидалось значение")
        raise _at(f"Здесь ожидалось значение, а не «{token.text}»", token.pos)

    def expect(self, op: str) -> None:
        token = self.take()
        if token.kind != "op" or token.text != op:
            if token.kind == "end":
                raise FormulaError(f"Не хватает «{op}»")
            raise _at(f"Ожидалось «{op}»", token.pos)

    def function(self, token: Token) -> Node:
        name = FUNCTIONS.get(token.text.upper())
        if name is None:
            raise _at(
                f"Неизвестная функция «{token.text}». Доступны: {', '.join(_FUNCTIONS)}. "
                "Названия колонок пишите в фигурных скобках",
                token.pos,
            )
        self.expect("(")
        args: list[Node] = []
        if not self._is(")"):
            args.append(self.expr())
            while self._is(";"):
                self.take()
                args.append(self.expr())
        self.expect(")")
        _ru, low, high = _FUNCTIONS[name]
        if not low <= len(args) <= high:
            shown = token.text.upper()
            if name == "ABS":
                message = f"{shown} принимает одно значение"
            elif name == "ROUND":
                message = f"{shown} принимает число и, через «;», количество знаков"
            else:
                expected = str(low) if low == high else f"от {low} до {high}"
                message = f"{shown}: нужно аргументов {expected} через «;», а не {len(args)}"
            raise _at(message, token.pos)
        if name == "ROUND" and len(args) == 2:
            digits = args[1]
            if digits.kind != "num" or digits.value != digits.value.to_integral_value() or not 0 <= digits.value <= 10:
                raise _at("Количество знаков в ROUND — целое число от 0 до 10", digits.pos)
        return self._node("fn", name, args, token.pos)


def parse(text: str) -> Node:
    return _Parser(tokenize(text)).parse()


def _walk(node: Node):
    yield node
    for child in node.args:
        yield from _walk(child)


def references(node: Node) -> list[str]:
    """Имена (или ключи) колонок из формулы в порядке появления, без повторов."""
    return list(dict.fromkeys(item.value for item in _walk(node) if item.kind == "ref"))


# ─── Типы ─────────────────────────────────────────────────────────────────────────────────────────
def _column_type(column: Any) -> str | None:
    if column.data_type in NUMERIC_TYPES:
        return NUMBER
    if column.data_type in (*TEXT_TYPES, "select"):
        return TEXT
    if column.data_type in ("date", "datetime"):
        return DATE
    if column.data_type == "boolean":
        return BOOL
    return None


class _Checker:
    """Типы узлов формулы с учётом вложенных формул: циклы, глубина и размер."""

    def __init__(self, columns: Sequence[Any], lookup: Callable[[str], Any]):
        self.columns = columns
        self.by_key = {c.key: c for c in columns}
        self.lookup = lookup  # имя ссылки в разбираемой формуле → колонка

    def check(self, node: Node, stack: tuple[Any, ...] = (), top: bool = True) -> tuple[str, int]:
        """(тип узла, оценка размера SQL)."""
        if node.kind in ("num", "str"):
            return (NUMBER if node.kind == "num" else TEXT), 1
        if node.kind == "ref":
            return self._reference(node, stack, top)
        parts = [self.check(child, stack, top) for child in node.args]
        types = [t for t, _ in parts]
        weight = 1 + sum(w for _, w in parts)
        if node.kind == "fn" and node.value in ("IF", "AND", "OR", "NOT", "MIN", "MAX"):
            weight *= 2  # в SQL аргументы повторяются в проверке на пустоту
        if weight > MAX_WEIGHT:
            raise FormulaError("Формула слишком сложная с учётом вложенных формул")
        return self._operation(node, types), weight

    def _reference(self, node: Node, stack: tuple[Any, ...], top: bool) -> tuple[str, int]:
        column = self.lookup(node.value) if top else self.by_key.get(node.value)
        if column is None:
            if top:
                raise _at(f"Колонки «{node.value}» нет в таблице", node.pos)
            return ANY, 1  # колонку удалили: пусто
        if column.data_type == "formula":
            if column.id in stack:
                raise FormulaError(f"Циклическая ссылка через колонку «{column.name}»")
            if len(stack) >= MAX_DEPTH:
                raise FormulaError(f"Слишком длинная цепочка формул: не больше {MAX_DEPTH}")
            if not column.formula:
                return ANY, 1
            return self.check(parse(column.formula), (*stack, column.id), top=False)
        kind = _column_type(column)
        if kind is None:
            raise _at(f"Колонку «{column.name}» (список из нескольких значений или связь) в формуле нельзя", node.pos)
        return kind, 1

    def _operation(self, node: Node, types: list[str]) -> str:
        def need(index: int, *allowed: str) -> None:
            if types[index] not in (*allowed, ANY):
                expected = " или ".join(_NAMES[a] for a in allowed)
                argument = node.args[index]
                if argument.kind == "ref" and allowed == (NUMBER,):
                    raise _at(f"{label}: колонка «{argument.value}» не числовая", argument.pos)
                raise _at(f"{label}: нужно {expected}, а здесь {_NAMES[types[index]]}", node.args[index].pos)

        def same(indexes: range) -> str:
            found = [(i, types[i]) for i in indexes if types[i] != ANY]
            for i, kind in found[1:]:
                if kind != found[0][1]:
                    raise _at(f"{label}: разные типы — {_NAMES[found[0][1]]} и {_NAMES[kind]}", node.args[i].pos)
            return found[0][1] if found else ANY

        label = str(node.value) if node.kind != "neg" else "−"
        if node.kind == "neg":
            need(0, NUMBER)
            return NUMBER
        if node.kind == "bin":
            left, right = types
            if node.value == "+" and DATE in types:
                need(0 if right == DATE else 1, NUMBER)
                return DATE
            if node.value == "-" and left == DATE:
                need(1, NUMBER, DATE)
                return NUMBER if right == DATE else DATE
            need(0, NUMBER)
            need(1, NUMBER)
            return NUMBER
        if node.kind == "cmp":
            if same(range(2)) == BOOL and node.value not in ("=", "<>"):
                raise _at("Условия сравниваются только знаками = и <>", node.pos)
            return BOOL
        name = node.value
        if name == "IF":
            need(0, BOOL)
            return same(range(1, 3))
        if name in ("AND", "OR", "NOT"):
            for i in range(len(types)):
                need(i, BOOL)
            return BOOL
        if name in ("MIN", "MAX"):
            for i in range(len(types)):
                need(i, NUMBER, DATE)
            return same(range(len(types)))
        if name in ("ABS", "ROUND"):
            need(0, NUMBER)
            return NUMBER
        if name == "CONCAT":
            for i in range(len(types)):
                need(i, TEXT, NUMBER, DATE)
            return TEXT
        if name in ("LOWER", "UPPER", "TRIM"):
            need(0, TEXT)
            return TEXT
        if name == "TODAY":
            return DATE
        need(0, DATE)  # YEAR, MONTH, DAY
        return NUMBER


def result_type(column: Any, columns: Sequence[Any]) -> str:
    """Тип результата сохранённой формулы: number, text или date. FormulaError, если формула больше не сходится."""
    checker = _Checker(columns, {c.key: c for c in columns}.get)
    kind, _ = checker.check(parse(column.formula), (column.id,))
    return NUMBER if kind == ANY else kind


# ─── Проверка по колонкам таблицы и канонический вид ────────────────────────────────────────────
def canonicalize(text: str, columns: Sequence[Any], own_id: int | None = None) -> str:
    """Проверяет формулу и возвращает её с ключами вместо названий: `{Цена} * 2` → `{c12} * 2`.

    `columns` — живые колонки таблицы (.id, .key, .name, .data_type, .formula). Бросает FormulaError."""
    node = parse(text)
    names = references(node)
    if not names and not any(n.kind == "fn" and n.value == "TODAY" for n in _walk(node)):
        raise FormulaError(
            "В формуле нет ни одной колонки: укажите название колонки в фигурных скобках, например {Цена}"
        )
    if len(names) > MAX_REFS:
        raise FormulaError(f"В формуле не больше {MAX_REFS} разных колонок")
    by_name = {c.name.casefold(): c for c in columns}

    def lookup(name: str) -> Any:
        column = by_name.get(name.casefold())
        if column is not None and column.id == own_id:
            raise FormulaError("Формула не может ссылаться на саму себя")
        return column

    # новая формула сама занимает звено цепочки, хотя id у неё ещё нет
    kind, _ = _Checker(columns, lookup).check(node, (own_id if own_id is not None else 0,))
    if kind == BOOL:
        raise FormulaError('Результат формулы — условие. Оберните его в IF, например IF(условие; "да"; "нет")')

    canonical = text
    for token in reversed(tokenize(text)):
        if token.kind == "ref":
            key = by_name[token.text[1:-1].strip().casefold()].key
            canonical = f"{canonical[: token.pos]}{{{key}}}{canonical[token.end :]}"
    canonical = canonical.strip()
    if own_id is not None:
        replaced = [
            _Column(c.id, c.key, c.name, c.data_type, canonical if c.id == own_id else c.formula) for c in columns
        ]
        check_dependents(columns, replaced, skip=own_id)
    return canonical


@dataclass(frozen=True)
class _Column:
    id: int
    key: str
    name: str
    data_type: str
    formula: str | None


def check_dependents(before: Sequence[Any], after: Sequence[Any], skip: int | None = None) -> None:
    """После правки колонки остальные формулы должны сходиться и давать тот же тип, что раньше."""
    old = {c.id: c for c in before}
    for column in after:
        if column.data_type != "formula" or column.id == skip or not column.formula:
            continue
        try:
            was = result_type(old[column.id], before)
        except FormulaError:
            continue  # была сломана и до правки
        try:
            now = result_type(column, after)
        except FormulaError as exc:
            raise FormulaError(f"Сломается формула «{column.name}»: {exc}") from None
        if now != was:
            raise FormulaError(f"У формулы «{column.name}» изменится тип результата")


def with_type(columns: Sequence[Any], column_id: int, data_type: str) -> list[Any]:
    """Копия списка колонок, где у одной другой тип: для проверки формул перед сменой типа."""
    return [_Column(c.id, c.key, c.name, data_type if c.id == column_id else c.data_type, c.formula) for c in columns]


def display(canonical: str | None, columns: Sequence[Any]) -> str | None:
    """Формула для показа: ключи колонок заменены названиями. Текст в кавычках не трогается."""
    if canonical is None:
        return None
    names = {c.key: c.name for c in columns}
    shown = canonical
    for token in reversed(tokenize(canonical)):
        if token.kind == "ref":
            name = names.get(token.text[1:-1].strip(), "(колонка удалена)")
            shown = f"{shown[: token.pos]}{{{name}}}{shown[token.end :]}"
    return shown


def used_keys(canonical: str | None) -> set[str]:
    if not canonical:
        return set()
    return {t.text[1:-1].strip() for t in tokenize(canonical) if t.kind == "ref"}


def formulas_using(column: Any, columns: Sequence[Any]) -> list[str]:
    """Названия формул-колонок, которые ссылаются на `column`."""
    return [c.name for c in columns if c.data_type == "formula" and column.key in used_keys(c.formula)]


# ─── SQL: то, что в PostgreSQL и SQLite пишется по-разному ───────────────────────────────────────
def _function(name: str, result: Any, postgres: str, sqlite: str) -> Any:
    """Своя SQL-функция; в шаблонах {0}, {1} — аргументы. SQLite нужен только тестам и локальному запуску."""
    cls = type(name, (GenericFunction,), {"name": name, "type": result, "inherit_cache": True})

    def render(template: str):
        def compile_(element, compiler, **kw):
            return template.format(*[compiler.process(a, **kw) for a in element.clauses])

        return compile_

    compiles(cls)(render(postgres))
    compiles(cls, "sqlite")(render(sqlite))
    return cls


_Least2 = _function("formula_least", Numeric(), "LEAST({0}, {1})", "min({0}, {1})")
_Greatest2 = _function("formula_greatest", Numeric(), "GREATEST({0}, {1})", "max({0}, {1})")
_NumberText = _function(
    "formula_number_text", String(), "trim_scale(round({0}, 6))::text", "rtrim(rtrim(printf('%.6f', {0}), '0'), '.')"
)
_DateText = _function("formula_date_text", String(), "to_char({0}, 'DD.MM.YYYY')", "strftime('%d.%m.%Y', {0})")
_AddDays = _function(
    "formula_add_days",
    Date(),
    "({0} + CAST({1} AS integer))",
    "date({0}, CAST(CAST(round({1}) AS integer) AS text) || ' days')",
)
_DaysBetween = _function(
    "formula_days_between", Numeric(), "({0} - {1})", "CAST(julianday({0}) - julianday({1}) AS integer)"
)
_LocalDate = _function("formula_local_date", Date(), "(timezone('Europe/Kyiv', {0}))::date", "date({0}, '+2 hours')")

_SQL_TYPES: dict[str, Any] = {NUMBER: Numeric(38, 12), TEXT: String(), DATE: Date(), BOOL: None, ANY: Numeric(38, 12)}


def _empty(kind: str) -> Any:
    return cast(null(), Boolean() if kind == BOOL else _SQL_TYPES[kind])


class _Builder:
    def __init__(self, columns: Sequence[Any], expr_for: Callable[[Any], Any]):
        self.by_key = {c.key: c for c in columns}
        self.expr_for = expr_for

    def build(self, node: Node, stack: tuple[Any, ...]) -> tuple[str, Any]:
        if node.kind == "num":
            return NUMBER, cast(literal(format(node.value, "f")), Numeric(38, 12))
        if node.kind == "str":
            return TEXT, literal(node.value, String())
        if node.kind == "ref":
            return self._reference(node.value, stack)
        parts = [self.build(child, stack) for child in node.args]
        types = [t for t, _ in parts]
        args = [e for _, e in parts]
        known = next((t for t in types if t != ANY), ANY)
        if node.kind == "neg":
            return NUMBER, -args[0]
        if node.kind == "bin":
            return self._arithmetic(node.value, types, args)
        if node.kind == "cmp":
            left, right = args
            return BOOL, case(
                (or_(left.is_(None), right.is_(None)), _empty(BOOL)), else_=_COMPARE[node.value](left, right)
            )
        name = node.value
        if name == "IF":
            kind = next((t for t in types[1:] if t != ANY), ANY)
            condition = args[0]
            # пустое значение в условии даёт пустой результат, а не ветку «иначе»
            return kind, case((condition.is_(None), _empty(kind)), (condition, args[1]), else_=args[2])
        if name in ("AND", "OR"):
            joined = and_(*args) if name == "AND" else or_(*args)
            return BOOL, case((or_(*[a.is_(None) for a in args]), _empty(BOOL)), else_=joined)
        if name == "NOT":
            return BOOL, case((args[0].is_(None), _empty(BOOL)), else_=not_(args[0]))
        if name in ("MIN", "MAX"):
            pick = _Least2 if name == "MIN" else _Greatest2
            value = args[0]
            for other in args[1:]:
                value = pick(value, other)
            # LEAST в PostgreSQL пропускает NULL, а min() в SQLite — нет: пустое всегда даёт пустое
            return known, case((or_(*[a.is_(None) for a in args]), _empty(known)), else_=value)
        if name == "ABS":
            return NUMBER, func.abs(args[0], type_=Numeric)
        if name == "ROUND":
            digits = int(node.args[1].value) if len(node.args) == 2 else 0
            return NUMBER, func.round(args[0], digits, type_=Numeric)
        if name == "CONCAT":
            texts = [self._as_text(t, e) for t, e in zip(types, args)]
            joined = func.coalesce(texts[0], "")
            for text in texts[1:]:
                joined = joined.concat(func.coalesce(text, ""))
            return TEXT, func.nullif(joined, "")
        if name in ("LOWER", "UPPER", "TRIM"):
            return TEXT, getattr(func, name.lower())(args[0], type_=String)
        if name == "TODAY":
            return DATE, literal(today_local(), Date())
        return NUMBER, cast(extract(name.lower(), args[0]), Numeric(38, 12))

    def _reference(self, key: str, stack: tuple[Any, ...]) -> tuple[str, Any]:
        column = self.by_key.get(key)
        if column is None:
            return ANY, _empty(ANY)  # колонку удалили: пусто
        if column.data_type == "formula":
            if column.id in stack or len(stack) >= MAX_DEPTH or not column.formula:
                return ANY, _empty(ANY)
            return self.build(parse(column.formula), (*stack, column.id))
        kind = _column_type(column)
        if kind is None:
            return ANY, _empty(ANY)
        expr = self.expr_for(column)
        if column.data_type == "datetime":
            expr = _LocalDate(expr)
        return kind, expr

    @staticmethod
    def _arithmetic(op: str, types: list[str], args: list[Any]) -> tuple[str, Any]:
        (left_type, right_type), (left, right) = types, args
        if op == "+" and DATE in types:
            day, number = (left, right) if left_type == DATE else (right, left)
            return DATE, _AddDays(day, number)
        if op == "-" and left_type == DATE:
            if right_type == DATE:
                return NUMBER, _DaysBetween(left, right)
            return DATE, _AddDays(left, -right)
        if op == "+":
            return NUMBER, left + right
        if op == "-":
            return NUMBER, left - right
        if op == "*":
            return NUMBER, left * right
        return NUMBER, left / func.nullif(right, 0)

    @staticmethod
    def _as_text(kind: str, expr: Any) -> Any:
        if kind == NUMBER:
            return _NumberText(expr)
        if kind == DATE:
            return _DateText(expr)
        return cast(expr, String)


def compile_formula(column: Any, columns: Sequence[Any], expr_for: Callable[[Any], Any]) -> tuple[str, Any]:
    """(тип результата, SQL-выражение) колонки-формулы. `expr_for(column)` — выражение значения обычной колонки.

    Не сошедшаяся формула (колонку изменили в обход проверок) даёт пустую числовую колонку, а не ошибку списка."""
    try:
        kind = result_type(column, columns)
        _, expr = _Builder(columns, expr_for).build(parse(column.formula), (column.id,))
    except FormulaError:
        return NUMBER, _empty(NUMBER)
    if kind == NUMBER:
        return kind, func.round(expr, RESULT_SCALE, type_=Numeric)
    return kind, type_coerce(expr, _SQL_TYPES[kind])


def to_sql(canonical: str, expr_by_key: Mapping[str, Any]) -> Any:
    """Выражение формулы только над числовыми колонками: ключ → выражение. Неизвестный ключ даёт пустой результат."""
    columns = [_Column(i, key, key, "number", None) for i, key in enumerate(expr_by_key, start=1)]
    formula = _Column(0, "c0", "", "formula", canonical)
    _kind, expr = compile_formula(formula, [*columns, formula], lambda c: expr_by_key[c.key])
    return expr
