# src/repositories/project_repository.py
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.project import ProjectModel, project_member
from src.models.task import SpisokModel, TaskStatus


class ProjectRepository:
    """Репозиторий проектов.

    Видимость: пользователь видит проект если он:
    - владелец проекта (owner_id == user_id)
    - участник проекта (есть в project_member)
    - исполнитель хотя бы одной задачи проекта (task.user_id == user_id)
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    def _base_query(self):
        """Базовый запрос без tasks — они не нужны при листинге проектов."""
        return select(ProjectModel).options(
            selectinload(ProjectModel.owner),
            selectinload(ProjectModel.members),
            selectinload(ProjectModel.group),
        )

    def _visible_for_user(self, query, user_id: int):
        """Фильтр видимости — проект виден если пользователь owner/member/executor."""
        # Подзапрос: проекты где user является исполнителем задачи.
        # Удалённая (soft-deleted) задача права на просмотр проекта не даёт.
        executor_projects = (
            select(SpisokModel.project_id)
            .where(SpisokModel.user_id == user_id)
            .where(SpisokModel.project_id.isnot(None))
            .where(SpisokModel.not_deleted_filter())
            .scalar_subquery()
        )
        # Подзапрос: проекты где user является участником
        member_projects = (
            select(project_member.c.project_id).where(project_member.c.user_id == user_id).scalar_subquery()
        )
        return query.where(
            (ProjectModel.owner_id == user_id)
            | (ProjectModel.id.in_(member_projects))
            | (ProjectModel.id.in_(executor_projects))
        )

    async def get_all_for_user(
        self, user_id: int, is_admin: bool, offset: int, limit: int, client_id: int | None = None
    ) -> tuple[list[ProjectModel], int]:
        """Возвращает (projects, total) с учётом прав доступа. client_id — только проекты этого клиента."""
        query = self._base_query()
        if not is_admin:
            query = self._visible_for_user(query, user_id)
        if client_id is not None:
            query = query.where(ProjectModel.client_id == client_id)

        total = await self.session.scalar(select(func.count()).select_from(query.subquery()))
        projects = list((await self.session.execute(query.offset(offset).limit(limit))).scalars().all())
        return projects, total or 0

    async def get_by_id(self, project_id: int) -> ProjectModel | None:
        """Карточка проекта. Задачи не грузим: счётчики и последние задачи отдают task_counts и recent_tasks."""
        result = await self.session.execute(self._base_query().where(ProjectModel.id == project_id))
        return result.scalar_one_or_none()

    async def task_counts(self, project_ids: list[int]) -> dict[int, tuple[int, int]]:
        """{project_id: (всего задач, выполнено)} одним запросом; удалённые задачи не считаются."""
        if not project_ids:
            return {}
        done = func.count(SpisokModel.id).filter(SpisokModel.status == TaskStatus.done)
        rows = await self.session.execute(
            select(SpisokModel.project_id, func.count(SpisokModel.id), done)
            .where(SpisokModel.project_id.in_(project_ids), SpisokModel.not_deleted_filter())
            .group_by(SpisokModel.project_id)
        )
        return {project_id: (int(total), int(done_count)) for project_id, total, done_count in rows.all()}

    async def recent_tasks(self, project_id: int, limit: int = 10) -> list[SpisokModel]:
        """Последние задачи проекта (новые первыми), без удалённых."""
        result = await self.session.execute(
            select(SpisokModel)
            .where(SpisokModel.project_id == project_id, SpisokModel.not_deleted_filter())
            .order_by(SpisokModel.created_at.desc(), SpisokModel.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def has_task_assigned(self, project_id: int, user_id: int) -> bool:
        """Есть ли в проекте живая задача, исполнитель которой user_id (это даёт право видеть проект)."""
        found = await self.session.scalar(
            select(SpisokModel.id)
            .where(
                SpisokModel.project_id == project_id,
                SpisokModel.user_id == user_id,
                SpisokModel.not_deleted_filter(),
            )
            .limit(1)
        )
        return found is not None

    async def create(self, project: ProjectModel) -> ProjectModel:
        self.session.add(project)
        await self.session.commit()
        await self.session.refresh(project)
        return project

    async def update(self, project: ProjectModel) -> ProjectModel:
        await self.session.commit()
        await self.session.refresh(project)
        return project

    async def delete(self, project: ProjectModel) -> None:
        await self.session.delete(project)
        await self.session.commit()

    async def is_member_or_owner(self, project_id: int, user_id: int) -> bool:
        """Проверяет что пользователь является owner или member проекта."""
        project = await self.get_by_id(project_id)
        if not project:
            return False
        if project.owner_id == user_id:
            return True
        return any(m.id == user_id for m in project.members)
