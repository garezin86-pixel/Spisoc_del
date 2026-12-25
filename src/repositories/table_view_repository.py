# src/repositories/table_view_repository.py
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.table_view import TableViewDefaultModel, TableViewModel, TableViewVisibility
from src.models.user import UserModel


class TableViewRepository:
    """Репозиторий сохранённых видов таблиц. Изоляция по компании — слушатель tenant_scope; здесь — мягкое удаление
    и видимость (личные виды видит только автор)."""

    def __init__(self, session: AsyncSession):
        self.session = session

    def set_audit_user(self, user_id: int | None) -> None:
        self.session.info["audit_user_id"] = user_id

    async def list_visible(self, user_id: int, source: str | None = None) -> list[TableViewModel]:
        """Общие виды компании и личные виды пользователя; source — только этого источника."""
        query = select(TableViewModel).where(
            TableViewModel.not_deleted_filter(),
            or_(TableViewModel.visibility == TableViewVisibility.shared.value, TableViewModel.owner_id == user_id),
        )
        if source is not None:
            query = query.where(TableViewModel.source == source)
        result = await self.session.execute(query.order_by(TableViewModel.name, TableViewModel.id))
        return list(result.scalars().all())

    async def get(self, view_id: int) -> TableViewModel | None:
        result = await self.session.execute(
            select(TableViewModel).where(TableViewModel.id == view_id, TableViewModel.not_deleted_filter())
        )
        return result.scalar_one_or_none()

    async def list_same_scope(self, source: str, visibility: str, owner_id: int | None) -> list[TableViewModel]:
        """Виды, среди которых название должно быть уникальным: личные одного автора или общие одного источника."""
        query = select(TableViewModel).where(
            TableViewModel.not_deleted_filter(),
            TableViewModel.source == source,
            TableViewModel.visibility == visibility,
        )
        if visibility == TableViewVisibility.private.value:
            query = query.where(TableViewModel.owner_id == owner_id)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def count(self, visibility: str, owner_id: int | None = None) -> int:
        """Сколько видов: личных одного автора (owner_id) или всех общих компании."""
        query = (
            select(func.count())
            .select_from(TableViewModel)
            .where(TableViewModel.not_deleted_filter(), TableViewModel.visibility == visibility)
        )
        if visibility == TableViewVisibility.private.value:
            query = query.where(TableViewModel.owner_id == owner_id)
        return int((await self.session.scalar(query)) or 0)

    async def create(self, view: TableViewModel) -> TableViewModel:
        self.session.add(view)
        await self.session.commit()
        await self.session.refresh(view)
        return view

    async def update(self, view: TableViewModel) -> TableViewModel:
        await self.session.commit()
        await self.session.refresh(view)
        return view

    async def soft_delete(self, view: TableViewModel) -> None:
        view.soft_delete(self.session)
        await self.session.commit()

    async def default_keys(self, user_id: int) -> dict[str, str]:
        """Стартовые виды пользователя: {источник: ключ вида}."""
        query = select(TableViewDefaultModel.source, TableViewDefaultModel.view_key).where(
            TableViewDefaultModel.user_id == user_id
        )
        return {source: key for source, key in (await self.session.execute(query)).all()}

    async def set_default(self, user: UserModel, source: str, key: str | None) -> None:
        query = select(TableViewDefaultModel).where(
            TableViewDefaultModel.user_id == user.id, TableViewDefaultModel.source == source
        )
        current = (await self.session.execute(query)).scalar_one_or_none()
        if key is None:
            if current is not None:
                await self.session.delete(current)
        elif current is None:
            self.session.add(
                TableViewDefaultModel(workspace_id=user.workspace_id, user_id=user.id, source=source, view_key=key)
            )
        else:
            current.view_key = key
        await self.session.commit()
