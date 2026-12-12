# src/schemas/project.py
import zoneinfo
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from src.schemas.user import UserSchemaForTask

USER_TZ = zoneinfo.ZoneInfo("Europe/Kiev")


def _fmt_dt(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(USER_TZ).strftime("%d.%m.%Y %H:%M")


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = Field(None, max_length=2000)
    group_id: Optional[int] = Field(None)
    client_id: Optional[int] = None


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    description: Optional[str] = Field(None, max_length=2000)
    group_id: Optional[int] = Field(None)


class ProjectClientUpdate(BaseModel):
    """Тело PATCH /projects/{id}/client. client_id: null — отвязать клиента."""

    client_id: Optional[int] = Field(None)


class ProjectGroupSchema(BaseModel):
    id: int
    name: str
    model_config = ConfigDict(from_attributes=True)


class ProjectMemberSchema(BaseModel):
    id: int
    username: str
    position: str | None = None
    model_config = ConfigDict(from_attributes=True)


class ProjectSchema(BaseModel):
    """Полная схема проекта — для списков и детального просмотра."""

    id: int
    name: str
    description: Optional[str]
    owner: UserSchemaForTask | None
    group: ProjectGroupSchema | None = None
    group_id: Optional[int] = None
    client_id: Optional[int] = None
    client_name: Optional[str] = None  # название привязанного клиента (None — нет клиента или он удалён)
    members: list[ProjectMemberSchema] = []
    task_count: int = 0
    done_count: int = 0
    created_at: str | None = None
    updated_at: str | None = None

    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def from_model(
        cls,
        project,
        client_names: dict[int, str] | None = None,
        task_counts: dict[int, tuple[int, int]] | None = None,
    ) -> "ProjectSchema":
        # task_counts — {project_id: (всего, выполнено)} из ProjectRepository.task_counts (без удалённых задач).
        # Раньше считали по project.tasks, и для этого с каждым проектом грузились все его задачи.
        total, done = (task_counts or {}).get(project.id, (0, 0))
        return cls(
            id=project.id,
            name=project.name,
            description=project.description,
            owner=project.owner,
            members=[ProjectMemberSchema(id=u.id, username=u.username) for u in (project.members or [])],
            group=(ProjectGroupSchema(id=project.group.id, name=project.group.name) if project.group else None),
            group_id=project.group_id,
            client_id=project.client_id,
            client_name=(client_names or {}).get(project.client_id) if project.client_id else None,
            task_count=total,
            done_count=done,
            created_at=_fmt_dt(project.created_at),
            updated_at=_fmt_dt(project.updated_at),
        )


class ProjectShortSchema(BaseModel):
    """Короткая схема для вложения в задачу."""

    id: int
    name: str
    model_config = ConfigDict(from_attributes=True)
