# tests/test_tenant_strict_entrypoints.py
"""Режим strict (боевой по умолчанию): публичные и платформенные входы работают, а забытый контекст — ошибка.

Общий прогон тестов идёт в log (тестовые хелперы читают данные без компании), поэтому здесь strict включается
только на время проверяемого запроса. Если новый публичный маршрут или фоновая задача откроет сессию без
workspace и без явной платформенной пометки, соответствующий тест упадёт с WorkspaceScopeError, а не уйдёт
в прод тихой утечкой между компаниями.
"""

import importlib
from unittest.mock import MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.bot.middlewares.workspace_context import WorkspaceContextMiddleware
from src.db import get_platform_session_maker
from src.db.tenant_scope import WorkspaceScopeError, current_workspace_id
from src.models import UserModel
from tests.test_workspace_invites import PASSWORD, _make_company, _new_invite, _uniq

pytestmark = pytest.mark.asyncio


@pytest.fixture
def maker(engine):
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


@pytest.fixture
def strict(monkeypatch):
    def _on():
        monkeypatch.setenv("TENANT_SCOPE_MODE", "strict")

    return _on


async def _login(client, login: str) -> dict:
    resp = await client.post("/auth/login", json={"username": login, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestPublicRoutesWorkInStrictMode:
    async def test_login_invite_register_refresh_avatar_and_calendar(self, client, maker, strict):
        ws_id, admin = await _make_company(maker, "A")
        strict()

        tokens = await _login(client, admin)  # POST /auth/login
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        invite = await _new_invite(client, headers)

        assert (await client.get(f"/auth/invite/{invite['token']}")).status_code == 200  # GET /auth/invite/{token}
        username = _uniq("emp")
        registered = await client.post(  # POST /auth/register по приглашению
            "/auth/register", json={"username": username, "password": PASSWORD, "invite_token": invite["token"]}
        )
        assert registered.status_code == 201, registered.text

        refreshed = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert refreshed.status_code == 200, refreshed.text  # POST /auth/refresh

        assert (await client.get("/api/users/999999/avatar")).status_code == 404  # публичный аватар, не 500

        created = await client.post("/api/calendar/token", headers=headers)  # authed: выпуск токена фида
        assert created.status_code in (200, 201), created.text
        feed_url = created.json()["feed_url"]
        token = feed_url.split("token=")[-1]
        feed = await client.get("/api/calendar/feed.ics", params={"token": token})  # публичный фид по токену
        assert feed.status_code == 200, feed.text
        assert (await client.get("/api/calendar/feed.ics", params={"token": "nope"})).status_code == 404
        assert ws_id

    async def test_company_registration_without_invite(self, client, strict, monkeypatch):
        monkeypatch.setattr("src.services.workspace_service.ALLOW_COMPANY_REGISTRATION", True)
        strict()
        resp = await client.post(
            "/auth/register",
            json={"username": _uniq("boss"), "password": PASSWORD, "company_name": _uniq("Компания")},
        )
        assert resp.status_code == 201, resp.text

    async def test_personal_access_token_authentication(self, client, maker, strict):
        _, admin = await _make_company(maker, "A")
        strict()
        jwt = (await _login(client, admin))["access_token"]
        created = await client.post("/api/tokens", json={"name": "CI"}, headers={"Authorization": f"Bearer {jwt}"})
        assert created.status_code == 201, created.text
        pat = created.json()["token"]
        listing = await client.get("/api/tokens", headers={"Authorization": f"Bearer {pat}"})  # get_current_user по PAT
        assert listing.status_code == 200, listing.text


class TestTelegramEntrypoints:
    async def _call(self, maker, telegram_id: int):
        middleware = WorkspaceContextMiddleware()
        seen = {}

        async def handler(event, data):
            seen["workspace"] = current_workspace_id()
            async with maker() as s:  # хендлер /start сам открывает сессию и ищет пользователя по telegram_id
                seen["rows"] = len(
                    (await s.execute(select(UserModel).where(UserModel.telegram_id == telegram_id))).all()
                )
            return "ok"

        from unittest.mock import patch

        tg_user = MagicMock()
        tg_user.id = telegram_id
        with patch("src.bot.middlewares.workspace_context.get_session_maker", return_value=maker):
            result = await middleware(handler, MagicMock(), {"event_from_user": tg_user})
        return result, seen

    async def test_unregistered_sender_runs_in_explicit_platform_mode(self, maker, strict):
        strict()
        result, seen = await self._call(maker, 987654321)
        assert result == "ok" and seen["workspace"] is None and seen["rows"] == 0

    async def test_registered_sender_is_bound_to_company_and_not_platform(self, maker, strict):
        ws_id, admin = await _make_company(maker, "A")
        async with maker() as s:
            user = await s.scalar(select(UserModel).where(UserModel.login == admin))
            user.telegram_id = 555111222
            await s.commit()
        strict()
        result, seen = await self._call(maker, 555111222)
        assert result == "ok" and seen["workspace"] == ws_id and seen["rows"] == 1


class TestPlatformPathsAreMarked:
    @pytest.mark.parametrize(
        "module",
        [
            "src.services.reminders.service",
            "src.services.notifications",
            "src.services.webhook_dispatcher",
            "src.services.task_admin_service",
            "src.admin.setup",
            "src.admin.make_admin",
            "src.bot.utils.user_utils",
        ],
    )
    def test_background_and_admin_modules_use_platform_sessions(self, module):
        assert importlib.import_module(module).get_session_maker is get_platform_session_maker

    async def test_platform_sessions_pass_strict_but_ordinary_ones_do_not(self, engine, monkeypatch):
        monkeypatch.setenv("TENANT_SCOPE_MODE", "strict")
        platform = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession, info={"platform": True})
        ordinary = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        async with platform() as s:
            await s.execute(select(UserModel))
        async with ordinary() as s:
            with pytest.raises(WorkspaceScopeError):
                await s.execute(select(UserModel))
