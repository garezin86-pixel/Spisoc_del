from sqladmin import Admin
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.middleware.sessions import SessionMiddleware

from src.admin.views.admin_auth import AdminAuth
from src.admin.views.attachment_admin import AttachmentAdmin
from src.admin.views.comment_admin import CommentAdmin
from src.admin.views.crm_admin import (
    ClientAdmin,
    ContactAdmin,
    DealAdmin,
    InteractionAdmin,
    PipelineAdmin,
    ScheduledEventAdmin,
    StageAdmin,
    WorkspaceInviteAdmin,
)
from src.admin.views.group_admin import GroupAdmin
from src.admin.views.notification_stats_view import NotificationStatsView
from src.admin.views.notification_view import NotificationLogAdmin
from src.admin.views.personal_access_token_admin import PersonalAccessTokenAdmin
from src.admin.views.project_admin import ProjectAdmin
from src.admin.views.stats_view import StatsView
from src.admin.views.status_view import StatusView
from src.admin.views.tag_admin import TagAdmin
from src.admin.views.task_admin import TaskAdmin
from src.admin.views.template_admin import TaskTemplateAdmin, TaskTemplateItemAdmin
from src.admin.views.trash_admin import TrashTaskAdmin
from src.admin.views.user_admin import UserAdmin
from src.admin.views.webhook_admin import WebhookAdmin
from src.admin.views.workspace_admin import WorkspaceAdmin
from src.core.config import ADMIN_SECRET_KEY

# Платформенный путь (все компании, нет пользовательского контекста): сессии помечены platform, strict их пропускает.
from src.db import get_platform_session_maker as get_session_maker


def setup_admin(app, engine):
    app.add_middleware(SessionMiddleware, secret_key=ADMIN_SECRET_KEY)
    _session_maker: async_sessionmaker  # ← атрибут класса
    session_maker = get_session_maker()
    assert ADMIN_SECRET_KEY is not None

    admin = Admin(
        app,
        engine,
        title="Список дел — Админка",
        authentication_backend=AdminAuth(secret_key=ADMIN_SECRET_KEY, session_maker=session_maker),
        templates_dir="src/templates",
    )

    admin.templates.env.globals["admin_urls"] = {
        "user_list": "/admin/user-model/list",
        "user_stats": "/admin/user-model/stats/",
        "user_toggle": "/admin/user-model/toggle-active/",
    }
    UserAdmin._session_maker = session_maker  # ← до регистрации
    TaskTemplateAdmin._session_maker = session_maker
    admin.add_view(WorkspaceAdmin)
    admin.add_view(WorkspaceInviteAdmin)
    admin.add_view(UserAdmin)
    admin.add_view(GroupAdmin)
    admin.add_view(TaskAdmin)
    admin.add_view(CommentAdmin)
    admin.add_view(ProjectAdmin)
    admin.add_view(TaskTemplateAdmin)
    admin.add_view(TaskTemplateItemAdmin)
    admin.add_view(TrashTaskAdmin)
    admin.add_view(AttachmentAdmin)
    admin.add_view(NotificationLogAdmin)
    admin.add_view(PersonalAccessTokenAdmin)
    admin.add_view(WebhookAdmin)
    admin.add_view(TagAdmin)

    # CRM (только чтение — см. crm_admin.py)
    admin.add_view(ClientAdmin)
    admin.add_view(ContactAdmin)
    admin.add_view(DealAdmin)
    admin.add_view(PipelineAdmin)
    admin.add_view(StageAdmin)
    admin.add_view(InteractionAdmin)
    admin.add_view(ScheduledEventAdmin)

    StatsView._session_maker = session_maker
    StatusView._session_maker = session_maker
    NotificationStatsView._session_maker = session_maker

    admin.add_base_view(NotificationStatsView)
    admin.add_base_view(StatsView)
    admin.add_base_view(StatusView)

    return admin
