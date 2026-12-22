import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi_cache import FastAPICache
from fastapi_cache.backends.redis import RedisBackend
from prometheus_fastapi_instrumentator import Instrumentator
from redis.asyncio import Redis
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from src.admin.setup import setup_admin
from src.bot import setup as bot_setup
from src.bot.setup import init_bot_username
from src.core.config import (
    APP_NAME,
    BOT_TOKEN,
    ENV,
    FRONTEND_URL,
    METRICS_ALLOWED_IPS,
    REDIS_DB,
    REDIS_HOST,
    REDIS_PASSWORD,
    REDIS_PORT,
    RUN_BOT_IN_API,
)
from src.core.limiter import limiter
from src.core.logging import setup_logging
from src.core.sentry import setup_sentry
from src.db import get_engine
from src.routers import api_router
from src.routers.health_router import router as health_router
from src.utils.cache_manager import cache_manager
from src.utils.no_browser_cache import NoBrowserCacheMiddleware
from src.utils.reminders import (
    notify_overdue,
    remind_contact_due,
    remind_deadline_1h,
    remind_deadline_24h,
    remind_event_upcoming,
    send_weekly_report,
)

setup_sentry()
setup_logging()

logger = structlog.get_logger()

scheduler = None


async def _start_embedded_bot() -> bool:
    """RUN_BOT_IN_API=true: polling Telegram-бота в процессе API (для хостинга без воркеров).

    По умолчанию выключено — бот остаётся отдельным процессом (`python -m src.bot.runner`,
    сервис `bot` в docker-compose). Возвращает True, если polling реально запущен
    (start_bot сам ловит ошибки и логирует bot_start_failed, поэтому проверяем polling_task).
    """
    if not RUN_BOT_IN_API:
        return False
    if not BOT_TOKEN:
        await logger.awarning("bot_in_api_skipped", reason="BOT_TOKEN not set")
        return False
    await bot_setup.start_bot()
    if bot_setup.polling_task is None:
        await logger.aerror("bot_in_api_start_failed")
        return False
    await logger.ainfo("bot_in_api_started")
    return True


async def _stop_embedded_bot(started: bool) -> None:
    if not started:
        return
    try:
        await bot_setup.stop_bot()
        await logger.ainfo("bot_in_api_stopped")
    except Exception as e:
        await logger.aerror("bot_in_api_stop_error", error=str(e))


@asynccontextmanager
async def lifespan(app: FastAPI):
    global scheduler

    print("🚀 Starting application...")
    await logger.ainfo("app_starting")

    # ── Redis Cache ─────────────────────
    redis = Redis(
        host=REDIS_HOST,
        port=REDIS_PORT,
        db=REDIS_DB,
        password=REDIS_PASSWORD,
        decode_responses=False,
    )
    FastAPICache.init(RedisBackend(redis), prefix="fastapi-cache")
    cache_manager.redis = redis
    from src.core.redis import set_redis

    set_redis(redis)
    cache_manager.testing = False
    await logger.ainfo("redis_initialized")

    # ── Шина WebSocket-событий между процессами (бот → веб-клиенты, несколько воркеров) ──
    from src.core.ws_manager import ws_manager

    try:
        await ws_manager.start_redis_bridge(redis, listen=True)
        await logger.ainfo("ws_redis_bridge_started")
    except Exception as e:
        await logger.aerror("ws_redis_bridge_start_failed", error=str(e))

    # ── Имя бота для deep-link кнопок в уведомлениях ("📋 Открыть задачу") ──
    # API и бот — отдельные процессы (см. run2.py), поэтому кэш _bot_username
    # внутри src/bot/setup.py у бота и у API — РАЗНЫЕ объекты в памяти.
    # Без этого вызова get_bot_username() тут всегда возвращал бы "", и ссылка
    # в кнопке уведомления превращалась в https://t.me/?start=task_N — то есть
    # никуда не ведущий битый deep-link.
    if BOT_TOKEN:
        try:
            await init_bot_username()
            await logger.ainfo("bot_username_initialized")
        except Exception as e:
            await logger.aerror("bot_username_init_failed", error=str(e))
    else:
        await logger.awarning("bot_username_init_skipped", reason="BOT_TOKEN not set")

    # ── Бот внутри API (только при RUN_BOT_IN_API=true, см. _start_embedded_bot) ──
    bot_in_api = await _start_embedded_bot()

    # ── AsyncIOScheduler ────────────────
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        remind_deadline_24h,
        IntervalTrigger(minutes=10),
        id="deadline_24h",
        replace_existing=True,
    )
    scheduler.add_job(
        remind_deadline_1h,
        IntervalTrigger(minutes=10),
        id="deadline_1h",
        replace_existing=True,
    )
    scheduler.add_job(notify_overdue, IntervalTrigger(hours=1), id="overdue", replace_existing=True)
    # scheduler.add_job(
    #     notify_overdue, IntervalTrigger(minutes=2), id="overdue", replace_existing=True
    # )
    scheduler.add_job(
        remind_contact_due,
        CronTrigger(hour="6-18", minute=0, timezone="UTC"),
        id="contact_due",
        replace_existing=True,
    )
    scheduler.add_job(
        remind_event_upcoming,
        IntervalTrigger(minutes=5),
        id="event_reminder",
        replace_existing=True,
    )
    scheduler.add_job(
        send_weekly_report,
        CronTrigger(day_of_week="mon", hour=9, minute=0, timezone="UTC"),
        id="weekly_report",
        replace_existing=True,
    )
    scheduler.start()
    await logger.ainfo("scheduler_started")

    yield

    # ── Shutdown ────────────────────────
    print("🔄 Shutting down application...")
    await logger.ainfo("app_shutdown")

    if scheduler:
        try:
            scheduler.shutdown()
            await asyncio.sleep(0.5)
            await logger.ainfo("scheduler_stopped")
        except Exception as e:
            await logger.aerror("scheduler_stop_error", error=str(e))

    await _stop_embedded_bot(bot_in_api)

    try:
        await ws_manager.stop_redis_bridge()
    except Exception as e:
        await logger.aerror("ws_redis_bridge_stop_error", error=str(e))

    try:
        await redis.close()
        await logger.ainfo("redis_closed")
    except Exception as e:
        await logger.aerror("redis_close_error", error=str(e))

    await logger.ainfo("app_shutdown_complete")


app = FastAPI(
    lifespan=lifespan,
    redirect_slashes=True,
    title=f"{APP_NAME} API",
    description=f"""
## Описание

REST API для системы управления задачами **{APP_NAME}**.

Поддерживает:
- управление задачами (создание, фильтрация, soft/hard delete, корзина)
- управление пользователями и группами
- комментарии к задачам
- Telegram-уведомления (назначение, дедлайны, комментарии, выполнение)
- JWT-авторизацию
- кэширование через Redis
- аудит-лог изменений

## Аутентификация

Все эндпоинты (кроме `/api/auth/login`) требуют заголовок:

```
Authorization: Bearer <access_token>
```

Токен получается через `POST /api/auth/login`.

## Роли

| Роль      | Возможности |
|-----------|-------------|
| `user`    | Свои задачи, просмотр групп, комментарии |
| `manager` | Управление участниками групп, просмотр всех пользователей |
| `admin`   | Полный доступ: создание пользователей/групп, удаление |

## Пагинация

Все списочные эндпоинты поддерживают параметры:
- `page` — номер страницы (по умолчанию 1)
- `size` — размер страницы (по умолчанию 20, максимум 100)

Ответ всегда содержит `total`, `page`, `size`, `pages`.
""",
    version="1.0.0",
    contact={
        "name": APP_NAME,
    },
    openapi_tags=[
        {"name": "Auth", "description": "Авторизация и получение JWT-токена"},
        {
            "name": "Tasks",
            "description": "CRUD задач, фильтрация, корзина, восстановление",
        },
        {"name": "Users", "description": "Управление пользователями"},
        {"name": "Groups", "description": "Управление группами и их участниками"},
        {"name": "Comments", "description": "Комментарии к задачам"},
    ],
)


# После создания app — автоматические метрики HTTP запросов


def _verify_metrics_access(request: Request) -> None:
    """Ограничивает доступ к /metrics по IP, если METRICS_ALLOWED_IPS задан.

    Пустой список (дефолт) — ограничений нет, как и раньше, чтобы не сломать
    dev/CI без явной настройки. В проде задать METRICS_ALLOWED_IPS — обычно
    достаточно IP контейнера prometheus в docker-сети. Отдаём 404, а не 403,
    чтобы не подтверждать сканерам сам факт существования эндпоинта.
    """
    if not METRICS_ALLOWED_IPS:
        return
    client_ip = request.client.host if request.client else None
    if client_ip not in METRICS_ALLOWED_IPS:
        raise HTTPException(status_code=404)


Instrumentator().instrument(app).expose(app, endpoint="/metrics", dependencies=[Depends(_verify_metrics_access)])

# ── CORS ─────────────────────────────────────────────────────────────────────
# В проде разрешаем только реальный домен фронта — dev-адреса (localhost,
# локальная сеть) в проде не нужны и не должны быть в allowlist, даже с
# allow_credentials=True. В деве/тестах оставляем старый широкий список для
# удобства локальной разработки.
if ENV.lower() in ("prod", "production"):
    if not FRONTEND_URL:
        raise RuntimeError(
            "ENV=production, но FRONTEND_URL не задан — CORS не сможет "
            "разрешить ни один origin. Задай FRONTEND_URL в .env.prod."
        )
    _cors_origins = [FRONTEND_URL]
else:
    _cors_origins = [
        "http://localhost:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
        "http://192.168.0.147:5173",
        "http://192.168.0.147:5174",
        *([FRONTEND_URL] if FRONTEND_URL else []),
    ]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Content-Disposition не входит в CORS-safelisted response headers по
    # умолчанию — без этого фронт не смог бы прочитать имя файла из
    # response.headers для скачивания CSV-экспорта при кросс-доменном
    # деплое (раздельные домены фронта и бэка на Render).
    expose_headers=["Content-Disposition"],
)

# Браузер не должен держать у себя ответы с max-age от fastapi-cache: после обновления страницы он показывал
# устаревший список задач (см. src/utils/no_browser_cache.py).
app.add_middleware(NoBrowserCacheMiddleware)

# ── Rate limiting ─────────────────────────────────────────────────────────────
app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        status_code=429,
        content={"detail": "Слишком много запросов. Попробуйте позже."},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    await logger.aerror(
        "unhandled_exception",
        error=str(exc),
        path=request.url.path,
        method=request.method,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Внутренняя ошибка сервера"},
    )


app.include_router(api_router)
app.include_router(health_router)
setup_admin(app, get_engine())


# ── Локальное хранилище вложений (временная замена R2, см. active_storage.py) ─
# ВНИМАНИЕ: StaticFiles mount намеренно убран.
# Файлы вложений раздаются через авторизованный эндпоинт
# GET /api/attachments/{id}/download — он проверяет JWT и права доступа к задаче.
# Прямой mount через StaticFiles позволял скачать любой файл без авторизации
# по угадываемому пути /attachments-storage/<task_id>/<uuid>-<filename>.
from src.core.config import ATTACHMENTS_STORAGE_PATH  # noqa: E402
from src.core.frontend_files import mount_frontend  # noqa: E402

ATTACHMENTS_DIR = Path(ATTACHMENTS_STORAGE_PATH).resolve()
ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)


# ── Статика фронтенда (только на проде) ──────────────────────────────────────
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    mount_frontend(app, FRONTEND_DIST)
