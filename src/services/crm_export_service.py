# src/services/crm_export_service.py
"""Экспорт клиентов и сделок в CSV.

Формат рассчитан на Excel с русской локалью: кодировка UTF-8 с BOM (без него кириллица превращается в «кракозябры»)
и разделитель «;» (с запятой Excel открывает всё в одну колонку). Наш импорт клиентов определяет разделитель сам,
а заголовки колонок клиентов совпадают с теми, что он распознаёт, — выгрузку можно загрузить обратно.

Выгружать могут admin и manager: это вся база клиентов разом. Строки читаются постранично, чтобы не держать в памяти
лишнего; потолок — MAX_EXPORT_ROWS.

Smart Tables (этап 9) выгружают тем же форматом и теми же защитами (`safe_cell`, BOM, «;»): текущую таблицу с её
колонками, фильтрами и сортировкой (`table_csv`) и сводку по группам (`report_csv`). Таблицы CRM выгружают admin и
manager, самостоятельные таблицы — тот, кто их видит (`require_table_export`).
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from fastapi.responses import Response

from src.models.user import UserModel, UserRole
from src.repositories.client_repository import ClientRepository
from src.repositories.deal_repository import DealRepository
from src.repositories.users_repository import UserRepository
from src.schemas.tables import TableReportSchema
from src.services.column_types import unpack_multi
from src.services.table_filters import LOCAL_TZ
from src.services.table_registry import ColumnDef, SourceDef, parse_user_table_source_key

_STATUS_LABEL = {"active": "Активный", "inactive": "Неактивный", "blacklisted": "Чёрный список"}
CLIENT_HEADER = [
    "ID",
    "Название",
    "Тип",
    "Телефон",
    "Email",
    "Адрес",
    "Заметки",
    "Ответственный",
    "Дата рождения",
    "Пол",
    "Связаться снова",
    "Создан",
    "Статус",
]
DEAL_HEADER = [
    "ID",
    "Название",
    "Клиент",
    "Стадия",
    "Статус",
    "Сумма",
    "Валюта",
    "Ответственный",
    "Ожидаемое закрытие",
    "Закрыта",
    "Причина отказа",
    "Заметки",
    "Создана",
]

PAGE = 1000
MAX_EXPORT_ROWS = 50_000

_TYPE_LABEL = {"company": "Компания", "person": "Частное лицо"}
_GENDER_LABEL = {"male": "Мужской", "female": "Женский"}
_STAGE_KIND_LABEL = {"open": "В работе", "won": "Выиграна", "lost": "Проиграна"}
_NUMBER_LIKE = re.compile(r"^[+-]?[\d\s().,-]+$")
# Пробельные и невидимые знаки в начале ячейки: переводы строк, пробелы, неразрывный пробел, нулевой ширины, BOM
_LEADING_BLANKS = re.compile("^[\\s\u00a0\u180e\u200b-\u200f\u2028\u2029\u202f\u2060\ufeff]+")


def safe_cell(value: Any) -> str:
    """Значение ячейки как текст, безопасный для Excel.

    Название, заметки и т.п. приходят от пользователей и из импортируемых файлов. Ячейка, начинающаяся с «=», «@»,
    табуляции или возврата каретки (а также «+»/«-», если это не похоже на число или телефон), в Excel
    выполняется как формула — перед такой ячейкой ставим апостроф. Пробелы, переводы строк и невидимые знаки перед
    «=» формулу не прячут, поэтому первым значащим считается символ после них.
    """
    if value is None:
        return ""
    text = str(value)
    # Формулой ячейку делает первый значащий символ: перевод строки, пробелы и невидимые знаки перед «=» её не прячут
    head = _LEADING_BLANKS.sub("", text)
    if text[:1] in ("\t", "\r") or head[:1] in ("=", "@"):
        return "'" + text
    if head[:1] in ("+", "-") and not _NUMBER_LIKE.match(head):
        return "'" + text
    return text


def _date(value: date | datetime | None) -> str:
    return value.strftime("%d.%m.%Y") if value else ""


def _amount(value: Decimal | None) -> str:
    return f"{value:.2f}" if value is not None else ""


async def _fetch_all(fetch: Callable[[int, int], Awaitable[tuple[list, int]]]) -> list:
    items: list = []
    offset = 0
    while len(items) < MAX_EXPORT_ROWS:
        batch, total = await fetch(offset, PAGE)
        items.extend(batch)
        offset += PAGE
        if not batch or offset >= total:
            break
    return items[:MAX_EXPORT_ROWS]


def csv_response(content: bytes, prefix: str) -> Response:
    filename = f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _to_bytes(header: list[str], rows: list[list[str]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8-sig")


class CrmExportService:
    def __init__(self, client_repo: ClientRepository, deal_repo: DealRepository, user_repo: UserRepository):
        self.client_repo = client_repo
        self.deal_repo = deal_repo
        self.user_repo = user_repo

    @staticmethod
    def _require_manager(user: UserModel) -> None:
        if user.role not in (UserRole.admin, UserRole.manager):
            raise HTTPException(403, "Выгружать клиентов и сделки могут admin и manager")

    async def _usernames(self) -> dict[int, str]:
        return {u.id: u.username for u in await self.user_repo.get_all()}

    async def clients_csv(
        self,
        current_user: UserModel,
        *,
        search: str | None = None,
        owner_id: int | None = None,
        client_type: str | None = None,
        contact_due: bool = False,
        status: str | None = None,
    ) -> bytes:
        self._require_manager(current_user)
        clients = await _fetch_all(
            lambda offset, limit: self.client_repo.list_clients(
                search, offset, limit, contact_due, owner_id, client_type, status
            )
        )
        users = await self._usernames()
        rows = [
            [
                str(c.id),
                safe_cell(c.name),
                _TYPE_LABEL.get(c.client_type, c.client_type),
                safe_cell(c.phone),
                safe_cell(c.email),
                safe_cell(c.address),
                safe_cell(c.notes),
                safe_cell(users.get(c.owner_id, "")),
                _date(c.birth_date),
                _GENDER_LABEL.get(c.gender or "", ""),
                _date(c.next_contact_at),
                _date(c.created_at),
                _STATUS_LABEL.get(c.status, c.status),
            ]
            for c in clients
        ]
        return _to_bytes(CLIENT_HEADER, rows)

    async def deals_csv(
        self,
        current_user: UserModel,
        *,
        stage_id: int | None = None,
        owner_id: int | None = None,
        client_id: int | None = None,
        client_type: str | None = None,
    ) -> bytes:
        self._require_manager(current_user)
        deals = await _fetch_all(
            lambda offset, limit: self.deal_repo.list_deals(offset, limit, client_id, stage_id, owner_id, client_type)
        )
        users = await self._usernames()
        client_names = await self.client_repo.get_names({d.client_id for d in deals})
        stages = await self.deal_repo.get_stages_by_ids({d.stage_id for d in deals})
        rows = []
        for d in deals:
            stage = stages.get(d.stage_id)
            rows.append(
                [
                    str(d.id),
                    safe_cell(d.title),
                    safe_cell(client_names.get(d.client_id, "")),
                    safe_cell(stage[0] if stage else ""),
                    _STAGE_KIND_LABEL.get(stage[1], "") if stage else "",
                    _amount(d.amount),
                    d.currency,
                    safe_cell(users.get(d.owner_id, "")),
                    _date(d.expected_close_date),
                    _date(d.closed_at),
                    safe_cell(d.lost_reason),
                    safe_cell(d.notes),
                    _date(d.created_at),
                ]
            )
        return _to_bytes(DEAL_HEADER, rows)


# ── Smart Tables: текущая таблица и сводка (этап 9) ──────────────────────────
def require_table_export(user: UserModel, source_key: str) -> None:
    """Таблицы CRM (клиенты, сделки, оборудование) — вся база разом, как и обычная выгрузка: admin и manager.
    Самостоятельную таблицу выгружает тот, кто её видит (доступ проверяет запрос строк: скрытая таблица — 404)."""
    if parse_user_table_source_key(source_key) is None and user.role not in (UserRole.admin, UserRole.manager):
        raise HTTPException(403, "Выгружать таблицы CRM могут admin и manager")


def _iso_date(value: Any) -> str:
    try:
        return _date(datetime.fromisoformat(str(value)))
    except ValueError:
        return safe_cell(value)


def _local_time(value: Any) -> datetime:
    """Дата и время своей колонки в выгрузке — по Киеву; значение без пояса считается UTC."""
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(LOCAL_TZ)


def table_cell(column: ColumnDef, value: Any, money: bool = False) -> str:
    """Значение ячейки таблицы текстом для CSV: даты ДД.ММ.ГГГГ, флажок Да/Нет, виды и типы по-русски, суммы с
    двумя знаками."""
    if value is None:
        return ""
    if column.type == "multiselect":
        return safe_cell(", ".join(unpack_multi(value) if isinstance(value, str) else value))
    if column.format == "datetime":
        return _local_time(value).strftime("%d.%m.%Y %H:%M")
    if column.type == "boolean":
        return "Да" if value else "Нет"
    if column.type in ("date", "datetime"):
        return _iso_date(value)
    if column.type == "number" and not isinstance(value, bool):
        number = Decimal(str(value))
        if column.integer:
            return str(int(number))
        return f"{number:.2f}" if money else format(number.normalize(), "f")
    if column.type == "select":
        labels = {"stage_kind": _STAGE_KIND_LABEL, "client_type": _TYPE_LABEL, "status": _STATUS_LABEL}.get(
            column.key, {}
        )
        return safe_cell(labels.get(str(value), value))
    return safe_cell(value)


XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_XLSX_MAX_TEXT = 32_000  # в ячейке Excel не больше 32 767 знаков
_XLSX_DATE_FORMAT = "DD.MM.YYYY"
_XLSX_MONEY_FORMAT = "#,##0.00"


def xlsx_response(content: bytes, prefix: str) -> Response:
    filename = f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _xlsx_value(column: ColumnDef, value: Any, money: bool) -> tuple[Any, str | None]:
    """Значение ячейки для XLSX и её числовой формат. Числа и даты — настоящие числа и даты (по ним работают формулы и
    сортировка Excel), всё остальное — текст. Текст помечается строкой явно, поэтому «=…» и «@…» не станут формулой."""
    if value is None:
        return None, None
    if column.type == "multiselect":
        return ", ".join(unpack_multi(value) if isinstance(value, str) else value), None
    if column.format == "datetime":
        return _local_time(value).replace(tzinfo=None), "DD.MM.YYYY HH:MM"
    if column.type == "boolean":
        return ("Да" if value else "Нет"), None
    if column.type in ("date", "datetime"):
        try:
            return datetime.fromisoformat(str(value)).date(), _XLSX_DATE_FORMAT
        except ValueError:
            return str(value), None
    if column.type == "number" and not isinstance(value, bool):
        number = Decimal(str(value))
        if column.integer:
            return int(number), None
        return (round(float(number), 2), _XLSX_MONEY_FORMAT) if money else (float(number), None)
    if column.type == "select":
        labels = {"stage_kind": _STAGE_KIND_LABEL, "client_type": _TYPE_LABEL, "status": _STATUS_LABEL}.get(
            column.key, {}
        )
        return str(labels.get(str(value), value)), None
    return str(value), None


def to_xlsx(title: str, header: list[str], rows: list[list[tuple[Any, str | None]]]) -> bytes:
    """Книга Excel из заголовка и строк `(значение, числовой формат)`. Потоковая запись: 50 000 строк не раздувают
    память. Шапка жирная и закреплена, включён автофильтр, ширина колонок по содержимому."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet(ILLEGAL_CHARACTERS_RE.sub("", title)[:31] or "Таблица")

    def text_cell(value: str, **style: Any) -> Any:
        cell = WriteOnlyCell(sheet, value=ILLEGAL_CHARACTERS_RE.sub("", value)[:_XLSX_MAX_TEXT])
        cell.data_type = "s"  # строка явно: «=…» не выполняется как формула
        for name, setting in style.items():
            setattr(cell, name, setting)
        return cell

    widths = [min(max(len(h), 8), 50) for h in header]
    for row in rows[:300]:
        for i, (value, _fmt) in enumerate(row):
            if value is not None:
                widths[i] = min(max(widths[i], len(str(value)) + 2), 50)
    sheet.freeze_panes = "A2"
    for i, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    if header:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(header))}{max(len(rows) + 1, 2)}"

    sheet.append([text_cell(h, font=Font(bold=True), alignment=Alignment(vertical="center")) for h in header])
    for row in rows:
        out: list[Any] = []
        for value, fmt in row:
            if value is None:
                out.append(None)
            elif isinstance(value, str):
                out.append(text_cell(value))
            elif fmt:
                cell = WriteOnlyCell(sheet, value=value)
                cell.number_format = fmt
                out.append(cell)
            else:
                out.append(value)
        sheet.append(out)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def table_xlsx(source: SourceDef, columns: list[ColumnDef], items: list[dict[str, Any]]) -> bytes:
    """Таблица как XLSX: те же строки и колонки, что в CSV, но числа и даты — настоящие числа и даты."""
    money_key = source.measure.key if source.measure else None
    rows = [[_xlsx_value(c, item.get(c.key), c.key == money_key) for c in columns] for item in items]
    return to_xlsx(source.label, [c.label for c in columns], rows)


def report_xlsx(report: TableReportSchema) -> bytes:
    """Сводка как XLSX: группа, количество и суммы по каждой валюте отдельной колонкой (числами), в конце итог."""
    currencies = sorted({t.currency for g in (*report.groups, report.total) for t in g.totals})
    measure_label = report.measure.label if report.measure else ""
    header = [report.group_label, "Количество", *[f"{measure_label}, {c}" for c in currencies]]

    def line(label: str, group: Any) -> list[tuple[Any, str | None]]:
        by_currency = {t.currency: t.sum for t in group.totals}
        sums = [(float(by_currency[c]), _XLSX_MONEY_FORMAT) if c in by_currency else (None, None) for c in currencies]
        return [(label, None), (group.count, None), *sums]

    rows = [line(g.label if g.label is not None else "Не указан", g) for g in report.groups]
    if report.truncated:
        rows.append(
            [
                (f"…ещё групп: {report.total_groups - len(report.groups)}", None),
                (None, None),
                *[(None, None)] * len(currencies),
            ]
        )
    rows.append(line("Итого", report.total))
    return to_xlsx("Сводка", header, rows)


def table_csv(source: SourceDef, columns: list[ColumnDef], items: list[dict[str, Any]]) -> bytes:
    """Таблица как CSV: заголовки — подписи колонок, строки — как на экране (после фильтров и сортировки)."""
    money_key = source.measure.key if source.measure else None
    rows = [[table_cell(c, item.get(c.key), money=c.key == money_key) for c in columns] for item in items]
    return _to_bytes([safe_cell(c.label) for c in columns], rows)


def report_csv(report: TableReportSchema) -> bytes:
    """Сводка как CSV: группа, количество и суммы отдельно по каждой валюте; последняя строка — итог по всем группам.
    Суммы в разных валютах не складываются, поэтому на каждую валюту своя колонка."""
    currencies = sorted({t.currency for g in (*report.groups, report.total) for t in g.totals})
    measure_label = report.measure.label if report.measure else ""
    header = [safe_cell(report.group_label), "Количество", *[safe_cell(f"{measure_label}, {c}") for c in currencies]]

    def line(label: str, group: Any) -> list[str]:
        by_currency = {t.currency: t.sum for t in group.totals}
        return [label, str(group.count), *[f"{by_currency[c]:.2f}" if c in by_currency else "" for c in currencies]]

    rows = [line(safe_cell(g.label) if g.label is not None else "Не указан", g) for g in report.groups]
    if report.truncated:
        rows.append([f"…ещё групп: {report.total_groups - len(report.groups)}", "", *[""] * len(currencies)])
    rows.append(line("Итого", report.total))
    return _to_bytes(header, rows)
