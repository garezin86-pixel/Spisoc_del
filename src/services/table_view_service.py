# src/services/table_view_service.py
"""Сохранённые виды таблиц (Smart Tables, этап 8).

Вид — именованный набор колонок, фильтров и сортировки одного источника. Права:
  * личный вид создаёт и видит только его автор (чужие личные виды неотличимы от несуществующих — 404);
  * общий вид видит вся компания, если ей доступен источник; создавать общие виды и делать личные общими могут только
    admin и manager;
  * менять и удалять вид: автор; общие виды — ещё admin и manager;
  * вид, источник которого пользователю недоступен (скрытая самостоятельная таблица), не виден совсем;
  * источник вида после создания не меняется.
Колонки, фильтры и сортировка проверяются по реестру таблиц при сохранении (те же правила, что у запроса строк), поэтому
сохранить вид с несуществующей колонкой или неподходящей операцией нельзя. Название уникально среди личных видов автора
в источнике и среди общих видов источника (без учёта регистра). Удаление мягкое, правки видны в аудите.
Готовые виды (`table_view_presets`) добавляются в список для каждого источника, доступного пользователю.
"""

import structlog
from fastapi import HTTPException
from pydantic import TypeAdapter

from src.models.table_view import TableViewModel, TableViewVisibility
from src.models.user import UserModel, UserRole
from src.repositories.table_view_repository import TableViewRepository
from src.schemas.table_view import (
    TableViewCreate,
    TableViewDefault,
    TableViewSchema,
    TableViewUpdate,
    ViewLayout,
)
from src.schemas.tables import FilterSpec, TableSort
from src.services.table_grouping import parse_levels
from src.services.table_query_service import TableQueryService
from src.services.table_view_presets import ME, PRESETS

_FILTERS: TypeAdapter[FilterSpec] = TypeAdapter(FilterSpec)

logger = structlog.get_logger()

MAX_PRIVATE_VIEWS_PER_USER = 100
MAX_SHARED_VIEWS = 100


def _is_manager(user: UserModel) -> bool:
    return user.role in (UserRole.admin, UserRole.manager)


def can_edit_view(view: TableViewModel, user: UserModel) -> bool:
    """Автор; общий вид ещё admin и manager. Личный вид другого человека недоступен вообще."""
    if view.owner_id == user.id:
        return True
    return view.visibility == TableViewVisibility.shared.value and _is_manager(user)


class TableViewService:
    def __init__(self, repo: TableViewRepository, query_service: TableQueryService):
        self.repo = repo
        self.query_service = query_service

    # ── схемы ────────────────────────────────────────────────────────────────
    @staticmethod
    def _schema(view: TableViewModel, user: UserModel) -> TableViewSchema:
        return TableViewSchema(
            key=f"view:{view.id}",
            id=view.id,
            name=view.name,
            source=view.source,
            visibility=view.visibility,  # type: ignore[arg-type]
            owner_id=view.owner_id,
            can_edit=can_edit_view(view, user),
            columns=list(view.columns or []),
            filters=_FILTERS.validate_python(view.filters or []),
            sort=[TableSort.model_validate(s) for s in view.sort or []],
            layout=None if view.layout is None else ViewLayout.model_validate(view.layout),
            created_at=view.created_at,
            updated_at=view.updated_at,
        )

    # ── проверки ─────────────────────────────────────────────────────────────
    async def _validate_definition(
        self, source: str, columns: list[str], filters: FilterSpec, sort: list[TableSort], user: UserModel
    ) -> None:
        """Источник должен быть доступен пользователю (404), колонки, фильтры и сортировка — из реестра (422)."""
        await self.query_service.validate_definition(source, user, columns, filters, sort)

    async def _validate_grouping(self, source: str, layout: ViewLayout | None, user: UserModel) -> None:
        """Группировка вида должна строиться по реестру — так же, как в `/groups`."""
        if layout is None or not layout.group_by:
            return
        _definition, columns = await self.query_service.resolve(source, user)
        parse_levels(columns, ",".join(f"{x.key}:{x.bucket}" if x.bucket else x.key for x in layout.group_by))

    async def _require_unique_name(
        self, source: str, visibility: str, owner_id: int | None, name: str, exclude_id: int | None = None
    ) -> None:
        key = name.casefold()
        for other in await self.repo.list_same_scope(source, visibility, owner_id):
            if other.id != exclude_id and other.name.casefold() == key:
                raise HTTPException(409, f"Вид «{other.name}» уже есть")

    async def _require_room(self, visibility: str, owner_id: int) -> None:
        if visibility == TableViewVisibility.shared.value:
            if await self.repo.count(visibility) >= MAX_SHARED_VIEWS:
                raise HTTPException(409, f"В компании не больше {MAX_SHARED_VIEWS} общих видов")
        elif await self.repo.count(visibility, owner_id) >= MAX_PRIVATE_VIEWS_PER_USER:
            raise HTTPException(409, f"Личных видов не больше {MAX_PRIVATE_VIEWS_PER_USER}")

    async def _visible_or_404(self, view_id: int, user: UserModel) -> TableViewModel:
        """Вид, который пользователь вправе видеть: общий или свой личный, с доступным источником."""
        view = await self.repo.get(view_id)
        if view is None or not (view.visibility == TableViewVisibility.shared.value or view.owner_id == user.id):
            raise HTTPException(404, "Вид не найден")
        if view.source not in {s.key for s in await self.query_service.list_sources(user)}:
            raise HTTPException(404, "Вид не найден")
        return view

    # ── виды ─────────────────────────────────────────────────────────────────
    async def list_views(self, user: UserModel, source: str | None = None) -> list[TableViewSchema]:
        """Готовые виды, затем общие и личные: только для доступных источников; source — одного источника."""
        visible_sources = {s.key for s in await self.query_service.list_sources(user)}
        if source is not None and source not in visible_sources:
            raise HTTPException(404, "Источник таблицы не найден")
        presets = [
            TableViewSchema(
                key=p.key,
                builtin=True,
                name=p.name,
                source=p.source,
                visibility="shared",
                can_edit=False,
                columns=list(p.columns),
                filters=_FILTERS.validate_python(
                    [{**f, "value": user.id} if f.get("value") == ME else f for f in p.filters]
                ),
                sort=[TableSort.model_validate(s) for s in p.sort],
            )
            for p in PRESETS
            if p.source in visible_sources and (source is None or p.source == source)
        ]
        saved = [
            self._schema(v, user) for v in await self.repo.list_visible(user.id, source) if v.source in visible_sources
        ]
        views = presets + saved
        chosen = await self.repo.default_keys(user.id)
        return [v.model_copy(update={"is_default": chosen.get(v.source) == v.key}) for v in views]

    async def set_default(self, data: TableViewDefault, user: UserModel) -> dict:
        """Стартовый вид — личная настройка: можно выбрать любой вид, который пользователь видит."""
        views = await self.list_views(user, data.source)  # 404: источник недоступен
        if data.key is not None and data.key not in {v.key for v in views}:
            raise HTTPException(404, "Вид не найден")
        await self.repo.set_default(user, data.source, data.key)
        return {"source": data.source, "key": data.key}

    async def get_view(self, view_id: int, user: UserModel) -> TableViewSchema:
        return self._schema(await self._visible_or_404(view_id, user), user)

    async def create_view(self, data: TableViewCreate, user: UserModel) -> TableViewSchema:
        if data.visibility == TableViewVisibility.shared.value and not _is_manager(user):
            raise HTTPException(403, "Общие виды создают только admin и manager")
        await self._validate_definition(data.source, data.columns, data.filters, data.sort, user)
        await self._validate_grouping(data.source, data.layout, user)
        await self._require_room(data.visibility, user.id)
        await self._require_unique_name(data.source, data.visibility, user.id, data.name)
        self.repo.set_audit_user(user.id)
        view = TableViewModel(
            name=data.name,
            source=data.source,
            visibility=data.visibility,
            owner_id=user.id,
            columns=list(data.columns),
            filters=_FILTERS.dump_python(data.filters, mode="json"),
            sort=[s.model_dump() for s in data.sort],
            layout=None if data.layout is None else data.layout.model_dump(),
        )
        created = await self.repo.create(view)
        await logger.ainfo(
            "table_view_created", view_id=created.id, source=created.source, visibility=created.visibility
        )
        return self._schema(created, user)

    async def update_view(self, view_id: int, data: TableViewUpdate, user: UserModel) -> TableViewSchema:
        view = await self._visible_or_404(view_id, user)
        if not can_edit_view(view, user):
            raise HTTPException(403, "Менять общий вид может его автор, admin или manager")
        changes = data.model_dump(exclude_unset=True)

        new_visibility = changes.get("visibility", view.visibility)
        if new_visibility != view.visibility:
            if new_visibility == TableViewVisibility.shared.value and not _is_manager(user):
                raise HTTPException(403, "Сделать вид общим могут только admin и manager")
            if new_visibility == TableViewVisibility.private.value and view.owner_id != user.id:
                # иначе вид исчез бы у менеджера и достался автору против его воли
                raise HTTPException(403, "Сделать общий вид личным может только его автор")
            await self._require_room(new_visibility, user.id)

        columns = changes["columns"] if "columns" in changes else list(view.columns or [])
        filters = _FILTERS.validate_python(changes["filters"] if "filters" in changes else view.filters or [])
        sort = (
            [TableSort.model_validate(s) for s in changes["sort"]]
            if "sort" in changes
            else [TableSort.model_validate(s) for s in view.sort or []]
        )
        if {"columns", "filters", "sort"} & changes.keys():
            await self._validate_definition(view.source, columns, filters, sort, user)

        if "layout" in changes:
            await self._validate_grouping(view.source, data.layout, user)

        new_name = changes.get("name", view.name)
        if new_name != view.name or new_visibility != view.visibility:
            await self._require_unique_name(view.source, new_visibility, view.owner_id, new_name, exclude_id=view.id)

        self.repo.set_audit_user(user.id)
        view.name = new_name
        view.visibility = new_visibility
        view.columns = columns
        view.filters = _FILTERS.dump_python(filters, mode="json")
        view.sort = [s.model_dump() for s in sort]
        if "layout" in changes:
            view.layout = None if data.layout is None else data.layout.model_dump()
        updated = await self.repo.update(view)
        await logger.ainfo("table_view_updated", view_id=view_id)
        return self._schema(updated, user)

    async def delete_view(self, view_id: int, user: UserModel) -> dict:
        view = await self._visible_or_404(view_id, user)
        if not can_edit_view(view, user):
            raise HTTPException(403, "Удалить общий вид может его автор, admin или manager")
        self.repo.set_audit_user(user.id)
        await self.repo.soft_delete(view)
        await logger.ainfo("table_view_deleted", view_id=view_id)
        return {"message": f"Table view {view_id} deleted"}
