# src/services/column_types.py
"""Типы колонок своих таблиц: как хранится значение, как его видит табличный движок и как проверяются новые типы."""

import re
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException

MAX_TEXT_LENGTH = 2000
MAX_LONG_TEXT_LENGTH = 10_000
CURRENCIES = ("UAH", "USD", "EUR")

NUMERIC_TYPES = ("number", "money", "percent")
TEXT_TYPES = ("text", "long_text", "email", "phone", "url")
LENGTH_TYPES = ("text", "long_text")
OPTION_TYPES = ("select", "multiselect")

# Тип колонки → тип для движка таблиц (фильтры, сортировка, редакторы). Остальные совпадают.
ENGINE_TYPE = {
    "long_text": "text",
    "email": "text",
    "phone": "text",
    "url": "text",
    "money": "number",
    "percent": "number",
}

_EMAIL = re.compile(r"^[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]{2,}$")
_PHONE = re.compile(r"^\+?[0-9 ()\-.]{5,30}$")
_SCHEME = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.\-]*):")


def _fail(where: str, message: str) -> HTTPException:
    return HTTPException(422, f"{where}: {message}")


def check_email(text: str, where: str) -> str:
    if len(text) > 254 or not _EMAIL.match(text):
        raise _fail(where, "неверный email")
    return text


def check_phone(text: str, where: str) -> str:
    if not _PHONE.match(text) or not 5 <= sum(c.isdigit() for c in text) <= 15:
        raise _fail(where, "телефон — от 5 до 15 цифр, можно +, пробелы, скобки и дефисы")
    return text


def check_url(text: str, where: str) -> str:
    """Только http и https: javascript:, data:, file: и прочие не принимаются. Адрес без схемы дополняется https://."""
    scheme = _SCHEME.match(text)
    if scheme is None or "." in scheme.group(1):  # «example.com:8080» — это не схема
        text = f"https://{text}"
    if len(text) > MAX_TEXT_LENGTH or any(c.isspace() or ord(c) < 32 for c in text) or "\\" in text:
        raise _fail(where, "неверная ссылка")
    try:
        parts = urlsplit(text)
        host = parts.hostname
    except ValueError:
        raise _fail(where, "неверная ссылка") from None
    if parts.scheme.lower() not in ("http", "https") or not host or "." not in host:
        raise _fail(where, "нужна ссылка http:// или https://")
    return text


def check_datetime(text: str, where: str) -> datetime:
    """ISO 8601; время без пояса считается UTC (так же отдаёт API)."""
    try:
        if len(text) < 16:
            raise ValueError
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise _fail(where, "дата и время в формате ГГГГ-ММ-ДДTЧЧ:ММ") from None
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def pack_multi(values: Sequence[str]) -> str | None:
    """Несколько значений в одной строке: «\\nA\\nB\\n» — каждое окружено переводами строк, поэтому ищется точно."""
    return "\n" + "\n".join(values) + "\n" if values else None


def unpack_multi(stored: str | None) -> list[str]:
    return [v for v in (stored or "").split("\n") if v]


def check_multi(raw: Any, options: Sequence[str] | None, where: str) -> str | None:
    if isinstance(raw, str):
        raw = unpack_multi(raw) if "\n" in raw else re.split(r"[,;]", raw)
        if options and len(raw) > 1 and ", ".join(x.strip() for x in raw) in options:
            raw = [", ".join(x.strip() for x in raw)]  # единственное значение с запятой внутри
    if not isinstance(raw, list) or any(not isinstance(v, str) for v in raw):
        raise _fail(where, "нужен список значений")
    wanted = {v.strip() for v in raw if v.strip()}
    unknown = sorted(wanted - set(options or []))
    if unknown:
        raise _fail(where, f"значения «{unknown[0]}» нет в списке")
    return pack_multi([o for o in options or [] if o in wanted])  # порядок как в списке колонки
