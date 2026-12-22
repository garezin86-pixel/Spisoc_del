"""Чтение/изменение данных изолировано по workspace (src/db/tenant_scope.py)."""

import uuid

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.security import hash_password
from src.db.tenant_scope import (
    SKIP_WORKSPACE_SCOPE,
    WorkspaceScopeError,
    _frames,
    _site_from,
    mark_session_platform,
    platform_context,
    set_session_workspace,
)
from src.models import SpisokModel, UserModel
from src.models.project import ProjectModel
from src.models.workspace import WorkspaceModel
from src.repositories.users_repository import UserRepository


def _user(name: str, ws_id: int) -> UserModel:
    return UserModel(
        username=name,
        login=f"{name}_{uuid.uuid4().hex[:6]}",
        password_hash=hash_password("password123"),
        workspace_id=ws_id,
    )


@pytest.fixture
async def two_workspaces(engine):
    """Два workspace; в каждом пользователь «ivan» (username уникален только внутри workspace)
    и задача. Данные создаются «платформенной» сессией без привязки к workspace."""
    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with maker() as s:
        a = WorkspaceModel(name="A", slug=f"a-{uuid.uuid4().hex[:6]}")
        b = WorkspaceModel(name="B", slug=f"b-{uuid.uuid4().hex[:6]}")
        s.add_all([a, b])
        await s.commit()
        ua, ub = _user("ivan", a.id), _user("ivan", b.id)
        s.add_all([ua, ub])
        await s.commit()
        ta = SpisokModel(title="task A", author_id=ua.id, workspace_id=a.id)
        tb = SpisokModel(title="task B", author_id=ub.id, workspace_id=b.id)
        s.add_all([ta, tb])
        await s.commit()
        ids = dict(a=a.id, b=b.id, ua=ua.id, ub=ub.id, ta=ta.id, tb=tb.id)
    return maker, ids


def _scoped(maker, ws_id):
    s = maker()
    set_session_workspace(s.sync_session, ws_id)
    return s


async def test_select_by_id_cannot_cross_workspace(two_workspaces):
    maker, ids = two_workspaces
    async with _scoped(maker, ids["a"]) as s:
        repo = UserRepository(s)
        assert await repo.get_by_id(ids["ua"]) is not None
        assert await repo.get_by_id(ids["ub"]) is None  # чужой пользователь по id
        assert await s.get(UserModel, ids["ub"]) is None  # session.get тоже идёт в SQL
        assert (await s.execute(select(SpisokModel).where(SpisokModel.id == ids["tb"]))).first() is None


async def test_username_lookup_is_scoped(two_workspaces):
    maker, ids = two_workspaces
    async with _scoped(maker, ids["a"]) as s:
        user = await UserRepository(s).get_by_username("ivan")
        assert user is not None and user.id == ids["ua"]
    async with _scoped(maker, ids["b"]) as s:
        user = await UserRepository(s).get_by_username("ivan")
        assert user is not None and user.id == ids["ub"]


async def test_get_all_and_count_are_scoped(two_workspaces):
    maker, ids = two_workspaces
    async with _scoped(maker, ids["a"]) as s:
        repo = UserRepository(s)
        assert [u.id for u in await repo.get_all()] == [ids["ua"]]
        assert await repo.get_total_count(UserModel) == 1
        assert await s.scalar(select(func.count()).select_from(UserModel)) == 1


async def test_join_and_alias_are_scoped(two_workspaces):
    maker, ids = two_workspaces
    async with _scoped(maker, ids["a"]) as s:
        rows = (
            await s.execute(
                select(SpisokModel.title, UserModel.username).join(UserModel, UserModel.id == SpisokModel.author_id)
            )
        ).all()
        assert [r.title for r in rows] == ["task A"]


async def test_update_and_delete_cannot_touch_other_workspace(two_workspaces):
    maker, ids = two_workspaces
    async with _scoped(maker, ids["a"]) as s:
        await s.execute(update(UserModel).where(UserModel.username == "ivan").values(role="manager"))
        await s.execute(delete(SpisokModel).where(SpisokModel.id == ids["tb"]))
        await s.commit()
    async with maker() as s:  # платформенная сессия видит всё
        roles = {u.id: u.role for u in (await s.execute(select(UserModel))).scalars()}
        assert roles[ids["ua"]] == "manager"
        assert roles[ids["ub"]] != "manager"
        assert (await s.get(SpisokModel, ids["tb"])) is not None


async def test_session_without_workspace_is_unscoped(two_workspaces):
    """Документируем fail-open в режиме по умолчанию (log): логин/бот/планировщик видят всё."""
    maker, ids = two_workspaces
    async with maker() as s:
        assert await s.get(UserModel, ids["ua"]) is not None
        assert await s.get(UserModel, ids["ub"]) is not None


async def test_autofill_and_scope_work_together(two_workspaces):
    maker, ids = two_workspaces
    async with _scoped(maker, ids["b"]) as s:
        p = ProjectModel(name="P", owner_id=ids["ub"])
        s.add(p)
        await s.commit()
        assert p.workspace_id == ids["b"]
    async with _scoped(maker, ids["a"]) as s:
        assert (await s.execute(select(ProjectModel))).first() is None


# --- TENANT_SCOPE_MODE: fail-closed для сессий без workspace-контекста -------------------


async def test_default_mode_is_strict(two_workspaces, monkeypatch):
    monkeypatch.delenv("TENANT_SCOPE_MODE", raising=False)
    from src.db import tenant_scope

    assert tenant_scope.scope_mode() == "strict"
    maker, _ = two_workspaces
    async with maker() as s:
        with pytest.raises(WorkspaceScopeError):
            await s.execute(select(UserModel))


async def test_log_mode_logs_but_does_not_block(two_workspaces, monkeypatch, caplog):
    monkeypatch.setenv("TENANT_SCOPE_MODE", "log")
    from src.db import tenant_scope

    tenant_scope._reported_sites.clear()
    maker, ids = two_workspaces
    with caplog.at_level("WARNING", logger="src.db.tenant_scope"):
        async with maker() as s:
            assert len((await s.execute(select(UserModel))).scalars().all()) >= 2
    assert any("tenant-scope" in r.getMessage() for r in caplog.records)


async def test_off_mode_is_silent(two_workspaces, monkeypatch, caplog):
    monkeypatch.setenv("TENANT_SCOPE_MODE", "off")
    maker, _ = two_workspaces
    with caplog.at_level("WARNING", logger="src.db.tenant_scope"):
        async with maker() as s:
            await s.execute(select(UserModel))
    assert not [r for r in caplog.records if "tenant-scope" in r.getMessage()]


async def test_strict_blocks_unscoped_tenant_query(two_workspaces, monkeypatch):
    monkeypatch.setenv("TENANT_SCOPE_MODE", "strict")
    maker, ids = two_workspaces
    async with maker() as s:
        with pytest.raises(WorkspaceScopeError):
            await s.execute(select(UserModel))
        with pytest.raises(WorkspaceScopeError):
            await s.execute(update(SpisokModel).values(title="x"))


async def test_strict_allows_scoped_session(two_workspaces, monkeypatch):
    monkeypatch.setenv("TENANT_SCOPE_MODE", "strict")
    maker, ids = two_workspaces
    async with _scoped(maker, ids["a"]) as s:
        rows = (await s.execute(select(SpisokModel))).scalars().all()
        assert [r.id for r in rows] == [ids["ta"]]


async def test_strict_allows_platform_context_and_marked_session(two_workspaces, monkeypatch):
    monkeypatch.setenv("TENANT_SCOPE_MODE", "strict")
    maker, ids = two_workspaces
    with platform_context():
        async with maker() as s:
            assert (await s.get(UserModel, ids["ua"])) is not None
            assert (await s.get(UserModel, ids["ub"])) is not None
    async with maker() as s:
        mark_session_platform(s)
        assert len((await s.execute(select(SpisokModel))).scalars().all()) == 2
    # после выхода из platform_context защита снова действует
    async with maker() as s:
        with pytest.raises(WorkspaceScopeError):
            await s.execute(select(SpisokModel))


async def test_strict_allows_explicit_skip_option(two_workspaces, monkeypatch):
    monkeypatch.setenv("TENANT_SCOPE_MODE", "strict")
    maker, ids = two_workspaces
    async with maker() as s:
        n = (
            await s.execute(
                select(func.count()).select_from(UserModel).execution_options(**{SKIP_WORKSPACE_SCOPE: True})
            )
        ).scalar_one()
        assert n >= 2


async def test_strict_does_not_touch_non_tenant_tables(two_workspaces, monkeypatch):
    monkeypatch.setenv("TENANT_SCOPE_MODE", "strict")
    maker, ids = two_workspaces
    async with maker() as s:
        assert (await s.execute(select(WorkspaceModel))).scalars().all()


async def test_unknown_mode_falls_back_to_strict(two_workspaces, monkeypatch):
    """Опечатка в настройке не должна выключать защиту: неизвестное значение = режим по умолчанию (strict)."""
    monkeypatch.setenv("TENANT_SCOPE_MODE", "bogus")
    maker, _ = two_workspaces
    async with maker() as s:
        with pytest.raises(WorkspaceScopeError):
            await s.execute(select(UserModel))


# --- место вызова в логе -------------------------------------------------------------------


def test_site_from_picks_first_application_frame():
    frames = [
        ("/app/src/db/tenant_scope.py", 10, "_call_site"),
        ("/venv/lib/sqlalchemy/orm/session.py", 1, "execute"),
        ("/app/src/repositories/task_repository.py", 42, "get_all"),
        ("/app/src/routers/tasks_router.py", 7, "list_tasks"),
    ]
    assert _site_from(frames) == "repositories/task_repository.py:42 in get_all"


def test_site_from_without_application_frames_is_unknown():
    assert _site_from([("/venv/lib/x.py", 1, "f"), ("C:\\py\\tests\\t.py", 2, "g")]) == "unknown"


async def test_frames_include_parent_greenlet_stack():
    """В async-коде SQLAlchemy слушатель работает в дочернем greenlet: стек приложения лежит в родителе."""
    from sqlalchemy.util import greenlet_spawn

    names = await greenlet_spawn(lambda: [name for _, _, name in _frames()])
    assert "test_frames_include_parent_greenlet_stack" in names
