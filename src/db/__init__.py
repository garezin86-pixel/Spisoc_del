import logging
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from src.core.config import DATABASE_URL

logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


_engine = None
_new_session = None
_platform_session = None
_tenant_autofill_installed = False


def _ensure_tenant_autofill() -> None:
    """Лениво регистрирует слушатель из src/db/tenant_scope.py при первом
    создании сессии — НЕ на верхнем уровне модуля: src.db.tenant_scope
    импортирует src.models.mixins, а импорт src.models (через __init__.py
    пакета) тянет модели, которые сами делают `from src.db import Base` —
    на верхнем уровне это даёт циклический импорт, потому что src.db ещё не
    успел доопределить Base на момент этого импорта. К моменту первого
    вызова get_session_maker()/get_engine() модуль src.db уже полностью
    загружен, поэтому здесь это безопасно."""
    global _tenant_autofill_installed
    if _tenant_autofill_installed:
        return
    from src.db.dashboard_invalidation import install_dashboard_invalidation
    from src.db.tenant_scope import install_tenant_autofill

    install_tenant_autofill()
    install_dashboard_invalidation()
    _tenant_autofill_installed = True


def get_engine():
    global _engine
    _ensure_tenant_autofill()
    if _engine is None:
        if not DATABASE_URL:
            raise RuntimeError("DATABASE_URL is not configured")

        _engine = create_async_engine(
            DATABASE_URL,
            echo=False,
            pool_size=5,
            max_overflow=10,
            pool_timeout=30,
            pool_recycle=1800,
            pool_pre_ping=True,
            connect_args={"server_settings": {"application_name": "mybot"}},
        )
    return _engine


def get_session_maker():
    global _new_session
    if _new_session is None:
        _new_session = async_sessionmaker(
            get_engine(),
            expire_on_commit=False,
            class_=AsyncSession,
        )
    return _new_session


def get_platform_session_maker():
    """Фабрика сессий для ПЛАТФОРМЕННЫХ путей: планировщик, рассылки, SQLAdmin, вход, проверка токена.

    Такие сессии осознанно не привязаны к одной компании (tenant_scope: info["platform"]) и в режиме strict не падают.
    Если же в контексте (бот) или в сессии задан workspace, фильтр по нему действует как обычно.
    """
    global _platform_session
    if _platform_session is None:
        _platform_session = async_sessionmaker(
            get_engine(),
            expire_on_commit=False,
            class_=AsyncSession,
            info={"platform": True},
        )
    return _platform_session


async def get_session(retries: int = 5, delay: float = 2.0):
    session_maker = get_session_maker()
    try:
        async with session_maker() as session:
            yield session
    except Exception as e:
        # Здесь можно логировать, но не подавлять исключение
        logger.error(f"Database session error: {e}")
        raise  # важно: пробрасываем дальше


SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def get_platform_session(session: SessionDep):
    """Сессия для публичных маршрутов без пользователя (вход, регистрация, refresh, приглашение, аватар, календарь).

    Компания определяется только из найденной записи, поэтому до этого запросы платформенные: в strict они не падают.
    Как только маршрут привяжет сессию к workspace (set_session_workspace), фильтр действует как обычно.
    """
    from src.db.tenant_scope import mark_session_platform

    mark_session_platform(session)
    yield session


PlatformSessionDep = Annotated[AsyncSession, Depends(get_platform_session)]


class Base(DeclarativeBase):
    pass
