import os
import sys
import time

os.environ.update(
    ENV="dev",
    SECRET_KEY="x1234567890abcdef1234567890abcdef",
    ADMIN_SECRET_KEY="y1234567890abcdef1234567890abcdef",
    REFRESH_SECRET_KEY="z1234567890abcdef1234567890abcdef",
    DATABASE_URL=os.environ.get(
        "PERF_DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/spisok_perf"
    ),
    TESTING="True",
)
sys.path.insert(0, os.environ.get("SRC_ROOT", os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))))
import httpx
from sqlalchemy import event

from src.core.security import create_access_token
from src.db import get_engine
from src.main import app

ROLES = {1: "admin", 2: "manager", 5: "user", 6: "user"}


def token(uid):
    return create_access_token({"sub": str(uid), "role": ROLES.get(uid, "user"), "username": f"u{uid}"})


captured = []
_eng = get_engine().sync_engine


@event.listens_for(_eng, "before_cursor_execute")
def _b(conn, cur, stmt, params, ctx, many):
    ctx._t0 = time.perf_counter()


@event.listens_for(_eng, "after_cursor_execute")
def _a(conn, cur, stmt, params, ctx, many):
    captured.append((stmt, params, time.perf_counter() - ctx._t0))


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=120)


async def call(c, uid, path):
    captured.clear()
    t0 = time.perf_counter()
    r = await c.get(path, headers={"Authorization": f"Bearer {token(uid)}"})
    wall = time.perf_counter() - t0
    return r, wall, list(captured)


# lifespan в ASGITransport не запускается: инициализируем кэш «пустым» бэкендом — меряем холодный путь через БД
from fastapi_cache import FastAPICache
from fastapi_cache.backends import Backend


class NullBackend(Backend):
    async def get_with_ttl(self, key):
        return 0, None

    async def get(self, key):
        return None

    async def set(self, key, value, expire=None):
        return None

    async def clear(self, namespace=None, key=None):
        return 0


FastAPICache.init(NullBackend(), prefix="fastapi-cache")
