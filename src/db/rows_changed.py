# src/db/rows_changed.py
"""Событие WebSocket `rows_changed` при изменении данных, которые показывают Smart Tables (этап 6).

Тот же приём, что у `dashboard_invalidation`: один слушатель на классе Session вместо правок каждого сервиса.
В `after_flush` собираются изменённые записи, после успешного коммита подключённым пользователям уходит событие,
по которому интерфейс обновляет открытую таблицу. Поэтому событие приходит при ЛЮБОЙ записи — из карточки, из ячейки
таблицы, из импорта — а при откате (ошибка, 409) не приходит вовсе.

Формат события `rows_changed`:

    {"source": "clients", "ids": [12, 15], "reload": false, "meta": false, "sources": false}

  * `source` — источник таблицы (`clients`, `deals`, `deal_items`, `uct_<id>`); null — событие про список источников;
  * `ids` — какие строки изменились (интерфейс перечитывает их или текущую страницу);
  * `reload: true` — изменилось слишком много или неизвестно что (стадия, импорт): перечитать страницу целиком;
  * `meta: true` — изменились колонки источника (свои поля, структура таблицы): перечитать `/meta` и строки;
  * `sources: true` — изменился список таблиц (создана, удалена, переименована, изменён доступ):
    перечитать `GET /api/tables`.

Кому уходит: по клиентам, сделкам и оборудованию — всей компании (читать их могут все её пользователи). По
самостоятельным таблицам — только тем, кто их видит: общая — вся компания, личная — владелец, admin и manager,
с ограниченным доступом — они же и участники. Событию про список таблиц (`sources`) источник не передаётся, поэтому оно
не раскрывает чужую личную таблицу.

Связанные таблицы: смена имени или типа клиента меняет колонки «Клиент» в сделках и оборудовании, смена названия,
менеджера, стадии, валюты или даты закрытия сделки — в оборудовании; поэтому те получают `reload`. Правка остальных
полей (телефон, заметки, сумма) соседние таблицы не трогает.

Не покрыто: массовые UPDATE/DELETE через `session.execute(update(...))` не проходят через flush; смена логина
пользователя (колонки `owner_name`, `created_by_name`) событие не вызывает. Рассылка — best-effort: ошибки
WebSocket/БД не влияют на коммит.
"""

import asyncio
from dataclasses import dataclass, field
from typing import Any

import structlog
from sqlalchemy import event, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_session as async_session_of
from sqlalchemy.orm import Session

logger = structlog.get_logger()

EVENT_NAME = "rows_changed"
MAX_IDS = 100  # больше — вместо списка строк просим перечитать страницу
_PENDING_KEY = "_rows_changed_pending"

_installed = False
_tasks: set[asyncio.Task] = set()
_rules_cache: dict[str, Any] | None = None

# Поля, от которых зависят колонки соседних таблиц
_CLIENT_DISPLAY = {"name", "client_type", "deleted_at"}
_DEAL_DISPLAY = {"title", "owner_id", "stage_id", "currency", "closed_at", "client_id", "deleted_at"}
_TABLE_LIST = {"name", "visibility", "owner_id", "deleted_at"}


@dataclass
class _Change:
    ids: set[int] = field(default_factory=set)
    reload: bool = False
    meta: bool = False


@dataclass
class _WorkspacePending:
    changes: dict[str, _Change] = field(default_factory=dict)
    sources: bool = False

    def touch(self, source: str, row_id: int | None = None, *, reload: bool = False, meta: bool = False) -> None:
        change = self.changes.setdefault(source, _Change())
        if row_id is not None:
            change.ids.add(row_id)
        change.reload = change.reload or reload
        change.meta = change.meta or meta


def _models() -> dict[str, Any]:
    """Модели, за которыми следим. Лениво: циклические импорты."""
    global _rules_cache
    if _rules_cache is None:
        from src.models.client import ClientModel
        from src.models.custom_field import CustomFieldModel
        from src.models.deal import DealModel, PipelineModel, StageModel
        from src.models.deal_item import DealItemModel
        from src.models.table_rule import TableRuleSetModel
        from src.models.table_view import TableViewModel
        from src.models.task import SpisokModel
        from src.models.user_custom_table import (
            UserCustomTableColumnModel,
            UserCustomTableMemberModel,
            UserCustomTableModel,
            UserCustomTableRowModel,
            UserTableGroupAccessModel,
        )

        _rules_cache = {
            "client": ClientModel,
            "task": SpisokModel,
            "rules": TableRuleSetModel,
            "view": TableViewModel,
            "deal": DealModel,
            "stage": (StageModel, PipelineModel),
            "item": DealItemModel,
            "field": CustomFieldModel,
            "table": UserCustomTableModel,
            "column": UserCustomTableColumnModel,
            "row": UserCustomTableRowModel,
            "member": UserCustomTableMemberModel,
            "group_access": UserTableGroupAccessModel,
        }
    return _rules_cache


def _changed(obj: Any, names: set[str]) -> bool:
    state = inspect(obj)
    return any(state.attrs[name].history.has_changes() for name in names if name in state.attrs)


def _visit(pending: _WorkspacePending, obj: Any, state: str) -> None:
    """Что изменилось в одной записи. state: `new` (создана), `dirty` (изменена), `deleted` (удалена из базы)."""
    m = _models()
    if isinstance(obj, m["client"]):
        pending.touch("clients", obj.id)
        # у нового клиента сделок ещё нет; а имя, тип и удаление видны в колонках «Клиент» сделок и оборудования
        if state == "deleted" or (state == "dirty" and _changed(obj, _CLIENT_DISPLAY)):
            pending.touch("deals", reload=True)
            pending.touch("deal_items", reload=True)
    elif isinstance(obj, m["deal"]):
        pending.touch("deals", obj.id)
        if state == "deleted" or (state == "dirty" and _changed(obj, _DEAL_DISPLAY)):
            pending.touch("deal_items", reload=True)
    elif isinstance(obj, (m["rules"], m["view"])):
        # общие правила и виды: открытые таблицы перечитают их; личный вид рассылать незачем
        if isinstance(obj, m["rules"]) or obj.visibility == "shared":
            pending.touch(obj.source, meta=True)
    elif isinstance(obj, m["task"]):
        pending.touch("tasks", obj.id)  # в событии только номера: что видно, решает запрос строк
    elif isinstance(obj, m["item"]):
        pending.touch("deal_items", obj.id)
    elif isinstance(obj, m["stage"]):
        pending.touch("deals", reload=True)
        pending.touch("deal_items", reload=True)
    elif isinstance(obj, m["field"]):
        sources = ("clients", "deals", "deal_items") if obj.entity_type == "client" else ("deals", "deal_items")
        for source in sources:  # колонка клиента видна и в сделках, и в оборудовании (только чтение)
            pending.touch(source, meta=True)
    elif isinstance(obj, m["table"]):
        pending.touch(f"uct_{obj.id}", meta=True)
        if state != "dirty" or _changed(obj, _TABLE_LIST):
            pending.sources = True
    elif isinstance(obj, m["column"]):
        pending.touch(f"uct_{obj.table_id}", meta=True)
    elif isinstance(obj, m["row"]):
        pending.touch(f"uct_{obj.table_id}", obj.id)
    elif isinstance(obj, (m["member"], m["group_access"])):
        pending.sources = True  # у кого-то появился или пропал доступ: перечитать список таблиц


def _collect(session: Session, _flush_context) -> None:
    pending: dict[Any, _WorkspacePending] = session.info.setdefault(_PENDING_KEY, {})
    dirty = [o for o in session.dirty if session.is_modified(o)]
    for objects, state in ((session.new, "new"), (dirty, "dirty"), (session.deleted, "deleted")):
        for obj in objects:
            workspace_id = getattr(obj, "workspace_id", None)
            _visit(pending.setdefault(workspace_id, _WorkspacePending()), obj, state)
    for workspace_id in [w for w, p in pending.items() if not p.changes and not p.sources]:
        del pending[workspace_id]


def _discard(session: Session, *_args) -> None:
    session.info.pop(_PENDING_KEY, None)


def _schedule(session: Session) -> None:
    pending = session.info.pop(_PENDING_KEY, None)
    if not pending:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return  # синхронный контекст (скрипты, миграции): отправлять некуда
    proxy = async_session_of(session)
    engine = proxy.bind if proxy is not None else None  # той же базой проверим, кто видит таблицу
    task = loop.create_task(_notify(pending, engine))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _uct_audience(engine: Any, workspace_id: int | None, table_id: int) -> list[int] | None:
    """Кто видит самостоятельную таблицу: None — вся компания, иначе список пользователей. Не удалось выяснить —
    пустой список (лучше пропустить событие, чем показать чужую таблицу)."""
    if engine is None or workspace_id is None:
        return []
    from src.models.group import user_group
    from src.models.user import UserModel, UserRole
    from src.models.user_custom_table import (
        UserCustomTableMemberModel,
        UserCustomTableModel,
        UserTableGroupAccessModel,
        UserTableVisibility,
    )

    async with AsyncSession(engine, expire_on_commit=False) as session:
        table = (
            await session.execute(
                select(UserCustomTableModel).where(
                    UserCustomTableModel.id == table_id, UserCustomTableModel.workspace_id == workspace_id
                )
            )
        ).scalar_one_or_none()
        if table is None:
            return []
        if table.visibility == UserTableVisibility.shared.value:
            return None
        users: set[int] = {table.owner_id} if table.owner_id is not None else set()
        managers = await session.execute(
            select(UserModel.id).where(
                UserModel.workspace_id == workspace_id, UserModel.role.in_([UserRole.admin, UserRole.manager])
            )
        )
        users.update(row[0] for row in managers.all())
        if table.visibility == UserTableVisibility.restricted.value:
            members = await session.execute(
                select(UserCustomTableMemberModel.user_id).where(
                    UserCustomTableMemberModel.table_id == table_id,
                    UserCustomTableMemberModel.workspace_id == workspace_id,
                    UserCustomTableMemberModel.not_deleted_filter(),
                )
            )
            users.update(row[0] for row in members.all())
            groups = select(UserTableGroupAccessModel.group_id).where(
                UserTableGroupAccessModel.table_id == table_id,
                UserTableGroupAccessModel.workspace_id == workspace_id,
            )
            in_groups = await session.execute(select(user_group.c.user_id).where(user_group.c.group_id.in_(groups)))
            users.update(row[0] for row in in_groups.all())
        return sorted(users)


def _payload(source: str | None, change: _Change | None, *, sources: bool = False) -> dict[str, Any]:
    if change is None:
        return {"source": source, "ids": [], "reload": False, "meta": False, "sources": sources}
    too_many = len(change.ids) > MAX_IDS
    return {
        "source": source,
        "ids": [] if too_many else sorted(change.ids),
        "reload": change.reload or too_many,
        "meta": change.meta,
        "sources": sources,
    }


async def _notify(pending: dict[Any, _WorkspacePending], engine: Any) -> None:
    from src.core.ws_manager import ws_manager

    for workspace_id, wp in pending.items():
        try:
            for source, change in wp.changes.items():
                payload = _payload(source, change)
                if source.startswith("uct_"):
                    audience = await _uct_audience(engine, workspace_id, int(source.removeprefix("uct_")))
                    if audience is None:
                        await ws_manager.broadcast_all(EVENT_NAME, payload, workspace_id=workspace_id)
                    elif audience:
                        await ws_manager.broadcast_to_users(audience, EVENT_NAME, payload)
                else:
                    await ws_manager.broadcast_all(EVENT_NAME, payload, workspace_id=workspace_id)
            if wp.sources:  # без названия таблицы — не раскрывает чужую личную
                await ws_manager.broadcast_all(
                    EVENT_NAME, _payload(None, None, sources=True), workspace_id=workspace_id
                )
        except Exception as exc:  # уведомление не критично
            await logger.awarning("rows_changed_notify_failed", workspace_id=workspace_id, error=str(exc))


async def wait_idle() -> None:
    """Дождаться отправленных уведомлений (для тестов и корректного завершения)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)
        await asyncio.sleep(0)


def install_rows_changed() -> None:
    """Идемпотентно вешает слушатели на класс Session (как install_dashboard_invalidation)."""
    global _installed
    if _installed:
        return
    event.listen(Session, "after_flush", _collect)
    event.listen(Session, "after_commit", _schedule)
    event.listen(Session, "after_rollback", _discard)
    event.listen(Session, "after_soft_rollback", _discard)
    _installed = True
