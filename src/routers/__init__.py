from fastapi import APIRouter

from .ai_router import router as ai_router
from .analytics_router import router as analytics_router
from .attachments_router import router as attachments_router
from .auth_router import router as auth_router
from .calendar_router import router as calendar_router
from .chat_router import router as chat_router
from .checklist_router import router as checklist_router
from .client_router import router as client_router
from .comments_router import router as comments_router
from .custom_fields_router import router as custom_fields_router
from .dashboard_router import router as dashboard_router
from .deal_items_router import router as deal_items_router
from .deal_router import router as deal_router
from .demo_router import router as demo_router
from .group_router import router as group_router
from .interaction_router import router as interaction_router
from .notifications_router import router as notifications_router
from .pat_router import router as pat_router
from .pipeline_router import pipelines_router
from .pipeline_router import router as pipeline_router
from .project_router import router as project_router
from .push_router import router as push_router
from .scheduled_event_router import client_events_router, events_router
from .table_views_router import router as table_views_router
from .tables_router import router as tables_router
from .tags_router import router as tags_router
from .tasks_router import router as tasks_router
from .templates_router import router as templates_router
from .two_factor_router import router as two_factor_router
from .user_custom_tables_router import router as user_custom_tables_router
from .users_router import router as users_router
from .webhook_router import router as webhook_router
from .workspace_router import router as workspace_router
from .ws_router import router as ws_router

api_router = APIRouter(prefix="/api")

api_router.include_router(auth_router)
api_router.include_router(users_router)
api_router.include_router(tasks_router)
api_router.include_router(group_router)
api_router.include_router(comments_router)
api_router.include_router(project_router)
api_router.include_router(client_router)
api_router.include_router(interaction_router)
api_router.include_router(client_events_router)
api_router.include_router(events_router)
api_router.include_router(dashboard_router)
api_router.include_router(ai_router)
api_router.include_router(pipeline_router)
api_router.include_router(pipelines_router)
api_router.include_router(deal_router)
api_router.include_router(deal_items_router)
api_router.include_router(custom_fields_router)
api_router.include_router(user_custom_tables_router)
api_router.include_router(table_views_router)
api_router.include_router(tables_router)
api_router.include_router(demo_router)
api_router.include_router(push_router)
api_router.include_router(templates_router)
api_router.include_router(two_factor_router)
api_router.include_router(attachments_router)
api_router.include_router(checklist_router)
api_router.include_router(tags_router)
api_router.include_router(analytics_router)
api_router.include_router(calendar_router)
api_router.include_router(chat_router)
api_router.include_router(pat_router)
api_router.include_router(webhook_router)
api_router.include_router(ws_router)
api_router.include_router(notifications_router)
api_router.include_router(workspace_router)
