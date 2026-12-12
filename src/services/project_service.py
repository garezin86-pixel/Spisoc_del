# src/services/project_service.py
import structlog
from fastapi import HTTPException

from src.models.project import ProjectModel
from src.models.user import UserModel, UserRole
from src.repositories.client_repository import ClientRepository
from src.repositories.groups_repository import GroupRepository
from src.repositories.project_repository import ProjectRepository
from src.repositories.users_repository import UserRepository
from src.schemas.schemas_project import ProjectCreate, ProjectUpdate

logger = structlog.get_logger()


class ProjectService:
    """Сервис управления проектами.

    Правила доступа:
    - Создавать проекты могут admin и manager.
    - Видят проект: owner, members, исполнители задач проекта, admin/manager.
    - Редактировать/удалять: owner или admin.
    - Управлять участниками: owner, admin, manager.
    """

    def __init__(
        self,
        project_repo: ProjectRepository,
        user_repo: UserRepository,
        group_repo: GroupRepository | None = None,
        client_repo: ClientRepository | None = None,
    ):
        self.project_repo = project_repo
        self.user_repo = user_repo
        self.group_repo = group_repo
        self.client_repo = client_repo

    async def _require_client_exists(self, client_id: int) -> None:
        """Клиент должен существовать в компании пользователя и не быть удалённым.

        Чужой клиент неотличим от несуществующего (репозиторий скоупится по workspace): 404.
        """
        if self.client_repo is None:
            raise RuntimeError("ProjectService создан без client_repo, а клиент передан")
        if await self.client_repo.get_by_id(client_id) is None:
            raise HTTPException(404, "Клиент не найден")

    def _require_manager(self, user: UserModel) -> None:
        if user.role not in (UserRole.admin, UserRole.manager):
            raise HTTPException(403, "Требуется роль admin или manager")

    def _require_owner_or_admin(self, project: ProjectModel, user: UserModel) -> None:
        if user.role == UserRole.admin:
            return
        if project.owner_id != user.id:
            raise HTTPException(403, "Только владелец или admin может выполнить это действие")

    async def create_project(self, data: ProjectCreate, current_user: UserModel) -> ProjectModel:
        """Создаёт проект. Владельцем становится текущий пользователь."""
        self._require_manager(current_user)
        if data.client_id is not None:
            await self._require_client_exists(data.client_id)
        project = ProjectModel(
            name=data.name,
            description=data.description,
            owner_id=current_user.id,
            group_id=data.group_id,
            client_id=data.client_id,
        )
        created = await self.project_repo.create(project)
        await logger.ainfo("project_created", project_id=created.id, owner_id=current_user.id)
        return created

    async def get_projects(
        self, current_user: UserModel, offset: int, limit: int, client_id: int | None = None
    ) -> tuple[list[ProjectModel], int]:
        """Возвращает проекты доступные пользователю (client_id — только проекты этого клиента)."""
        is_admin = current_user.role in (UserRole.admin, UserRole.manager)
        return await self.project_repo.get_all_for_user(
            user_id=current_user.id,
            is_admin=is_admin,
            offset=offset,
            limit=limit,
            client_id=client_id,
        )

    async def get_project(self, project_id: int, current_user: UserModel) -> ProjectModel:
        """Возвращает проект с проверкой доступа."""
        project = await self.project_repo.get_by_id(project_id)
        if not project:
            raise HTTPException(404, "Проект не найден")
        # Admin/manager видят всё
        if current_user.role in (UserRole.admin, UserRole.manager):
            return project
        # Проверяем что пользователь owner, member или executor
        is_visible = await self.project_repo.is_member_or_owner(project_id, current_user.id)
        # Исполнитель только удалённой (soft-deleted) задачи доступа не имеет; проверяем запросом, а не загрузкой
        # всех задач проекта.
        if not is_visible and not await self.project_repo.has_task_assigned(project_id, current_user.id):
            raise HTTPException(403, "Нет доступа к проекту")
        return project

    async def update_project(self, project_id: int, data: ProjectUpdate, current_user: UserModel) -> ProjectModel:
        """Обновляет название и/или описание проекта."""
        project = await self.project_repo.get_by_id(project_id)
        if not project:
            raise HTTPException(404, "Проект не найден")
        self._require_owner_or_admin(project, current_user)

        if data.name is not None:
            project.name = data.name
        if data.description is not None:
            project.description = data.description
        if data.group_id is not None:
            project.group_id = data.group_id

        updated = await self.project_repo.update(project)
        await logger.ainfo("project_updated", project_id=project_id)
        return updated

    async def delete_project(self, project_id: int, current_user: UserModel) -> dict:
        """Удаляет проект вместе со всеми задачами (cascade)."""
        project = await self.project_repo.get_by_id(project_id)
        if not project:
            raise HTTPException(404, "Проект не найден")
        self._require_owner_or_admin(project, current_user)

        await self.project_repo.delete(project)
        await logger.ainfo("project_deleted", project_id=project_id, user_id=current_user.id)
        return {"message": f"Project {project_id} deleted"}

    async def add_member(self, project_id: int, user_id: int, current_user: UserModel) -> dict:
        """Добавляет участника в проект."""
        project = await self.project_repo.get_by_id(project_id)
        if not project:
            raise HTTPException(404, "Проект не найден")
        self._require_manager(current_user)
        if current_user.role not in (UserRole.admin,) and project.owner_id != current_user.id:
            # manager может добавлять только в свои проекты
            if current_user.role == UserRole.manager and project.owner_id != current_user.id:
                raise HTTPException(403, "Manager может управлять только своими проектами")

        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise HTTPException(404, "Пользователь не найден")

        if any(m.id == user_id for m in project.members):
            return {"message": "Пользователь уже в проекте"}

        project.members.append(user)
        await self.project_repo.update(project)
        await logger.ainfo("project_member_added", project_id=project_id, user_id=user_id)
        return {"message": f"User {user_id} added to project {project_id}"}

    async def set_project_group(self, project_id: int, group_id: int | None, current_user: UserModel) -> ProjectModel:
        """Привязывает или отвязывает группу от проекта."""
        project = await self.project_repo.get_by_id(project_id)
        if not project:
            raise HTTPException(404, "Проект не найден")
        self._require_owner_or_admin(project, current_user)

        if group_id is not None and self.group_repo:
            group = await self.group_repo.get_by_id(group_id)
            if not group:
                raise HTTPException(404, "Группа не найдена")

        project.group_id = group_id
        updated = await self.project_repo.update(project)
        await logger.ainfo("project_group_set", project_id=project_id, group_id=group_id)
        return updated

    async def set_project_client(self, project_id: int, client_id: int | None, current_user: UserModel) -> ProjectModel:
        """Привязывает проект к клиенту или отвязывает (client_id=None).

        Привязка влияет на процесс работы с клиентом, поэтому ею управляют admin и manager
        независимо от того, кто владелец проекта (обычный пользователь — никогда).
        """
        project = await self.project_repo.get_by_id(project_id)
        if not project:
            raise HTTPException(404, "Проект не найден")
        self._require_manager(current_user)

        if client_id is not None:
            await self._require_client_exists(client_id)

        project.client_id = client_id
        updated = await self.project_repo.update(project)
        await logger.ainfo("project_client_set", project_id=project_id, client_id=client_id)
        return updated

    async def remove_member(self, project_id: int, user_id: int, current_user: UserModel) -> dict:
        """Удаляет участника из проекта."""
        project = await self.project_repo.get_by_id(project_id)
        if not project:
            raise HTTPException(404, "Проект не найден")
        self._require_owner_or_admin(project, current_user)

        project.members = [m for m in project.members if m.id != user_id]
        await self.project_repo.update(project)
        await logger.ainfo("project_member_removed", project_id=project_id, user_id=user_id)
        return {"message": f"User {user_id} removed from project {project_id}"}
