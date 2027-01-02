"""Переименование и удаление группы на настоящей сессии (внешние ключи важны: гоняется и на PostgreSQL)."""

import os
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.db import Base
from src.models.group import ConfirmDelete, GroupModel, user_group
from src.models.task import SpisokModel
from src.models.user import UserModel
from src.repositories.groups_repository import GroupRepository
from src.repositories.users_repository import UserRepository
from src.schemas.group import GroupCreate
from src.services.group_service import GroupService

URL = os.getenv("TEST_DATABASE_URL", "sqlite+aiosqlite:///:memory:")


@pytest.fixture
async def session():
    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


def service(session):
    return GroupService(GroupRepository(session), UserRepository(session))


async def test_delete_group_keeps_tasks_and_users(session):
    user = UserModel(username="boss", login="boss", password_hash="x", role="admin")
    session.add(user)
    group = GroupModel(name="Продажи")
    session.add(group)
    await session.flush()
    await session.execute(user_group.insert().values(user_id=user.id, group_id=group.id))
    task = SpisokModel(title="t", author_id=user.id, group_id=group.id)
    trashed = SpisokModel(title="в корзине", author_id=user.id, group_id=group.id, deleted_at=datetime.now(UTC))
    session.add_all([task, trashed])
    await session.commit()

    await service(session).delete_group(group.id, ConfirmDelete(group_name="Продажи"))
    session.expire_all()

    assert (await session.execute(select(GroupModel.__table__))).all() == []
    assert (await session.execute(select(SpisokModel.__table__.c.group_id))).all() == [(None,), (None,)]
    assert len((await session.execute(select(UserModel.__table__))).all()) == 1


async def test_rename_group(session):
    first, second = GroupModel(name="А"), GroupModel(name="Б")
    session.add_all([first, second])
    await session.commit()

    assert (await service(session).rename_group(first.id, GroupCreate(name="В"))).name == "В"
    with pytest.raises(HTTPException) as err:
        await service(session).rename_group(first.id, GroupCreate(name="Б"))
    assert err.value.status_code == 400  # так group_already_exists() отвечает и при создании


async def test_group_members_visible_to_members_and_managers(session):
    member = UserModel(username="in", login="in", password_hash="x", role="user")
    stranger = UserModel(username="out", login="out", password_hash="x", role="user")
    manager = UserModel(username="mgr", login="mgr", password_hash="x", role="manager")
    group = GroupModel(name="А", users=[member])
    session.add_all([group, stranger, manager])
    await session.commit()

    for user in (member, manager):
        assert (await service(session).get_group_users_paginated(group.id, 0, 10, user))[1] == 1
    with pytest.raises(HTTPException) as err:
        await service(session).get_group_users_paginated(group.id, 0, 10, stranger)
    assert err.value.status_code == 403


def test_blank_group_name_rejected():
    with pytest.raises(ValueError):
        GroupCreate(name="   ")
    assert GroupCreate(name="  Отдел ").name == "Отдел"
