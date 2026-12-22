"""
Фикстуры для тестов.
"""

import asyncio
import os
import sys
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.utils.cache_manager import cache_manager

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import warnings

from src.core.security import hash_password
from src.db import Base
from src.db.dashboard_invalidation import install_dashboard_invalidation  # noqa: E402
from src.db.tenant_scope import _set_test_default_workspace, install_tenant_autofill  # noqa: E402
from src.models import CommentModel, GroupModel, SpisokModel, UserModel  # noqa: F401
from src.models.workspace import WorkspaceModel

# Тестовый движок в tests/conftest.py создаётся напрямую (create_async_engine
# на SQLite), минуя src.db.get_engine() — поэтому ленивая регистрация внутри
# get_engine() сюда не доходит, регистрируем явно здесь же. Слушатель вешается
# на класс Session целиком, а не на конкретный движок, так что одного вызова
# на процесс pytest достаточно для всех тестов.
install_tenant_autofill()
install_dashboard_invalidation()

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

warnings.filterwarnings(
    "ignore",
    message="coroutine '.*' was never awaited",
    category=RuntimeWarning,
)

# По умолчанию тесты идут на SQLite in-memory. Чтобы прогнать их на PostgreSQL (агрегации, FOR UPDATE, JSONB, частичные
# индексы, deferred_commit — всё, чего в SQLite нет), задайте TEST_DATABASE_URL=postgresql+asyncpg://user@host:port/db.
# Под pytest-xdist каждый воркер использует свою базу «<db>_<gw0|gw1|…>» (создайте их заранее: createdb db_gw0 …).
# Таблицы создаются и удаляются на каждый тест, поэтому указывайте ТОЛЬКО отдельную тестовую базу, не рабочую.
_pg_url = os.environ.get("TEST_DATABASE_URL")
_worker = os.environ.get("PYTEST_XDIST_WORKER")
if _pg_url and "test" not in (make_url(_pg_url).database or "").lower():
    # Защита от самой опасной ошибки: фикстура engine на каждом тесте делает drop_all — рабочую базу так можно стереть.
    raise RuntimeError(
        "TEST_DATABASE_URL должен указывать на отдельную тестовую базу (в имени базы должно быть «test»): "
        "тесты создают и удаляют все таблицы."
    )
TEST_DB_URL = f"{_pg_url}_{_worker}" if _pg_url and _worker else (_pg_url or "sqlite+aiosqlite:///:memory:")

# if sys.platform == "win32":
#     asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


@pytest_asyncio.fixture
async def engine():
    _engine = create_async_engine(TEST_DB_URL, echo=False)
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield _engine
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await _engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def _default_test_workspace(engine):
    """Создаёт один workspace на тест и делает его "умолчанием" для ЛЮБОЙ
    сессии, созданной в рамках этого теста — даже если тест создаёт
    собственный async_sessionmaker(engine, ...) напрямую (так делают
    десятки тестовых файлов), а не через фикстуру `session` ниже. Работает
    через contextvar + событие SQLAlchemy "init", см.
    src/db/tenant_scope.py — без этого почти любая попытка создать
    UserModel/SpisokModel/... в тесте падает на NOT NULL workspace_id.

    autouse=True: включается для каждого теста, использующего `engine`
    (прямо или косвенно через `session`/`client`), без явного запроса.
    Если тесту для чего-то нужен ВТОРОЙ workspace (кросс-тенантные
    сценарии) — создавайте его вручную, это не мешает: автозаполнение
    подставляет workspace_id только когда он не передан явно.
    """
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with async_session() as sess:
        ws = WorkspaceModel(name="Test Workspace", slug=f"test-{uuid.uuid4().hex[:8]}")
        sess.add(ws)
        await sess.commit()
        workspace_id = ws.id

    _set_test_default_workspace(workspace_id)
    try:
        yield workspace_id
    finally:
        _set_test_default_workspace(None)


@pytest_asyncio.fixture
async def session(engine):
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with async_session() as sess:
        yield sess


def unique(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


async def make_user(
    session: AsyncSession,
    username: str = None,
    password: str = "password123",  # ← минимум 6 символов
    role: str = "user",
    is_active: bool = True,
    login: str = None,
) -> UserModel:
    if username is None:
        username = unique("user")
    if login is None:
        # login теперь NOT NULL (см. миграцию a1b2c3d4e5f7). По умолчанию
        # просто равен username — так десятки существующих тестов, которые
        # логинятся через POST /auth/login с тем же username, что передали
        # в make_user(), продолжают работать без изменений. Тестов именно
        # на транслитерацию (build_login_base) это не подменяет — они лежат
        # отдельно в TestBuildLoginBase и передают login= явно, когда им
        # нужно отличие от username (см. test_login_field.py).
        login = username
    user = UserModel(
        username=username,
        login=login,
        password_hash=hash_password(password),
        role=role,
        is_active=is_active,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def make_task(
    session: AsyncSession,
    title: str = "Test task",
    author_id: int = None,
    user_id: int = None,
    is_done: bool = False,
) -> SpisokModel:
    task = SpisokModel(title=title, is_done=is_done, author_id=author_id, user_id=user_id)
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return task


def _disable_rate_limits():
    try:
        import slowapi

        slowapi.Limiter.limit = lambda self, *a, **kw: lambda f: f
    except ImportError:
        pass


_disable_rate_limits()


@pytest.fixture(autouse=True)
def _restore_cache_manager():
    """Тесты кэша подменяют cache_manager (fake Redis, режим testing, пометки обхода): возвращаем как было, иначе
    подмена доживает до следующих тестов в том же процессе и они начинают ходить в чужой Redis."""
    from src.utils.cache_manager import cache_manager

    saved = (cache_manager.testing, cache_manager.redis, dict(cache_manager._bypass_until))
    yield
    cache_manager.testing, cache_manager.redis = saved[0], saved[1]
    cache_manager._bypass_until.clear()
    cache_manager._bypass_until.update(saved[2])


@pytest_asyncio.fixture
async def client(engine):
    from fastapi import FastAPI

    from src.db import get_session
    from src.routers import (
        api_router,
        auth_router,
        comments_router,
        group_router,
        tasks_router,
        users_router,
    )

    app = FastAPI()
    app.include_router(api_router)
    app.include_router(auth_router)
    app.include_router(users_router)
    app.include_router(tasks_router)
    app.include_router(group_router)
    app.include_router(comments_router)

    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    async def override_get_session():
        async with async_session() as sess:
            yield sess

    app.dependency_overrides[get_session] = override_get_session

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        follow_redirects=True,
    ) as ac:
        yield ac


@pytest_asyncio.fixture
async def auth_client(engine, client):
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    username = unique("auth_user")
    password = "pass123456"  # ← минимум 6 символов

    async with async_session() as sess:
        user = await make_user(sess, username=username, password=password)

    resp = await client.post("/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, f"Login failed: {resp.text}"
    client.headers.update({"Authorization": f"Bearer {resp.json()['access_token']}"})
    return client, user


@pytest_asyncio.fixture
async def admin_client(engine, client):
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    username = unique("admin_user")
    password = "adminpass123"  # ← минимум 6 символов

    async with async_session() as sess:
        admin = await make_user(sess, username=username, password=password, role="admin")

    resp = await client.post("/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, f"Admin login failed: {resp.text}"
    client.headers.update({"Authorization": f"Bearer {resp.json()['access_token']}"})
    return client, admin


# Устанавливаем тестовый режим
os.environ["TESTING"] = "True"
# Тестовые хелперы (make_user, make_task...) читают данные без workspace-контекста, поэтому в общем
# прогоне — log. Боевой режим по умолчанию — strict: он проверяется в tests/test_tenant_read_scope.py
# и tests/test_tenant_strict_entrypoints.py.
os.environ.setdefault("TENANT_SCOPE_MODE", "log")


@pytest.fixture(autouse=True)
def reset_cache_manager():
    """Сбрасывает cache_manager перед каждым тестом"""
    cache_manager.testing = True
    cache_manager.redis = None
    yield


@pytest.fixture(autouse=True)
def mock_fastapi_cache_for_list_endpoints():
    """Специально мокает FastAPICache для эндпоинтов GET /users/ и /groups/"""

    # Создаем мок для FastAPICache
    mock_cache = MagicMock()
    mock_cache.get_prefix.return_value = "test-prefix"
    mock_cache.get_backend.return_value = MagicMock()

    # Патчим FastAPICache напрямую
    with patch("fastapi_cache.FastAPICache", mock_cache):
        with patch("fastapi_cache.decorator.FastAPICache", mock_cache):
            # Также мокаем сам декоратор cache
            with patch("fastapi_cache.decorator.cache") as cache_decorator:
                # Декоратор должен возвращать исходную функцию
                cache_decorator.side_effect = lambda *args, **kwargs: lambda func: func
                yield


@pytest_asyncio.fixture(scope="session")
async def redis_client():
    """Redis клиент для интеграционных тестов (опционально)"""
    if os.getenv("USE_REAL_REDIS") == "True":
        from redis import asyncio as aioredis

        redis = await aioredis.from_url("redis://localhost:6379", decode_responses=True)
        yield redis
        await redis.close()
    else:
        yield None


@pytest.fixture
def mock_get_bot():
    """Мок для get_bot, возвращающий мок-бота"""
    with patch("src.services.notifications.get_bot") as mock_get_bot_func:
        # Создаём мок-бота
        mock_bot = AsyncMock()
        mock_bot.send_message = AsyncMock()
        mock_get_bot_func.return_value = mock_bot
        yield mock_bot


# conftest.py — добавить в конец
@pytest_asyncio.fixture
async def notification_session(engine):
    """Отдельная сессия для сервисов уведомлений (без транзакции)"""
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with async_session() as sess:
        yield sess


# добавить новую фикстуру
@pytest.fixture(autouse=True)
def mock_redis_for_tests():
    """Мокает Redis для всех тестов — set_redis вызывается автоматически."""
    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value=None)
    mock_redis.set = AsyncMock(return_value=True)
    mock_redis.delete = AsyncMock(return_value=1)

    from src.core.redis import set_redis

    set_redis(mock_redis)
    yield mock_redis
    set_redis(None)  # сбрасываем после каждого теста


class _DownRedis:
    """Redis, которого нет: обращение сразу падает — ассистент уходит на память процесса без ожидания таймаутов."""

    async def _fail(self, *args, **kwargs):
        raise ConnectionError("redis is down (tests)")

    set = get = getdel = delete = _fail


@pytest.fixture(autouse=True)
def reset_ai_state():
    """Ассистент хранит «рабочего клиента» и ожидающие решения в памяти процесса, если Redis недоступен.

    Ключи строятся из id компании и пользователя, а в каждом тесте они начинаются заново: без сброса состояние текло
    бы из теста в тест. Redis по умолчанию «выключен», чтобы тесты не ждали подключения; тесты, которым нужен Redis,
    подставляют fakeredis поверх (patch внутри теста перекрывает эту подмену).
    """
    from unittest.mock import patch

    from src.ai.focus_store import focus_store
    from src.ai.pending_store import pending_store

    focus_store._memory.clear()
    pending_store._memory.clear()
    with patch("src.ai.focus_store.redis", _DownRedis()), patch("src.ai.pending_store.redis", _DownRedis()):
        yield
    focus_store._memory.clear()
    pending_store._memory.clear()
