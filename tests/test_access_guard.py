# tests/test_access_guard.py
"""Страж доступа: новый маршрут без аутентификации или админский маршрут, открытый обычному пользователю,
ломает тест, пока это не проверено осознанно. Полная матрица «роль × маршрут» — docs/ACCESS_MATRIX.md
(генерируется scripts/rbac/probe.py), здесь — автоматические инварианты, на которые она опирается."""

import re

import pytest
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db import get_session
from src.main import app
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio

# Маршруты без пользователя. Каждый — осознанное решение: вход, регистрация, публичные данные, токен в ссылке.
PUBLIC_ROUTES = {
    ("GET", "/metrics"),  # закрыт собственной проверкой _verify_metrics_access
    ("POST", "/api/auth/login"),
    ("GET", "/api/auth/registration-options"),
    ("GET", "/api/auth/invite/{token}"),
    ("POST", "/api/auth/register"),
    ("POST", "/api/auth/login/2fa"),
    ("POST", "/api/auth/refresh"),
    ("GET", "/api/users/{user_id}/avatar"),
    ("GET", "/api/push/vapid-public-key"),
    ("GET", "/api/calendar/feed.ics"),  # доступ по секретному токену в ссылке
    ("GET", "/health"),
}


def _calls(dependant, acc=None):
    acc = [] if acc is None else acc
    acc.append(getattr(dependant.call, "__name__", ""))
    for sub in dependant.dependencies:
        _calls(sub, acc)
    return acc


def _api_routes():
    return [r for r in app.routes if isinstance(r, APIRoute)]


def _unauthenticated():
    result = set()
    for route in _api_routes():
        names = _calls(route.dependant)
        if not any("current" in n or n.startswith("require") for n in names):
            result |= {(m, route.path) for m in route.methods if m != "HEAD"}
    return result


def test_only_reviewed_routes_are_public():
    assert _unauthenticated() == PUBLIC_ROUTES


@pytest.fixture
async def http(engine):
    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    async def override():
        async with maker() as session:
            yield session

    app.dependency_overrides[get_session] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        yield client, maker
    app.dependency_overrides.pop(get_session, None)


def _url(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


async def test_protected_routes_reject_requests_without_a_token(http):
    client, _ = http
    leaked = []
    for route in _api_routes():
        for method in route.methods - {"HEAD"}:
            if (method, route.path) in PUBLIC_ROUTES:
                continue
            response = await client.request(method, _url(route.path), json={})
            if response.status_code not in (401, 403):
                leaked.append((method, route.path, response.status_code))
    assert leaked == []


async def test_admin_and_manager_only_routes_reject_a_regular_user(http):
    client, maker = http
    async with maker() as session:
        await make_user(session, username="plain_guard", password="pass123456", role="user")
    login = await client.post("/api/auth/login", json={"username": "plain_guard", "password": "pass123456"})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    guarded = []
    for route in _api_routes():
        names = _calls(route.dependant)
        if "get_current_admin" in names or "get_current_manager" in names:
            guarded += [(m, route.path) for m in route.methods if m != "HEAD"]
    assert guarded, "не найдено ни одного маршрута только для admin/manager"

    allowed = []
    for method, path in guarded:
        response = await client.request(method, _url(path), headers=headers, json={})
        if response.status_code != 403:
            allowed.append((method, path, response.status_code))
    assert allowed == []
