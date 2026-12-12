# tests/test_comments_access.py
"""Комментарии к задаче читаются и пишутся по тем же правилам, что и сама задача (находка C2 аудита:
GET комментариев раньше проверял только существование задачи)."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.models.group import GroupModel
from src.models.task import SpisokModel
from src.repositories.groups_repository import GroupRepository
from src.repositories.other_repositories import CommentRepository
from src.repositories.task_repository import TaskRepository
from src.schemas.comment import CommentCreate
from src.services.comments_service import CommentService
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


def build_service(session):
    return CommentService(
        task_repo=TaskRepository(session),
        comment_repo=CommentRepository(session),
        group_repo=GroupRepository(session),
    )


async def _task(session, author, assignee=None, group=None):
    task = SpisokModel(
        title="Задача", author_id=author.id, user_id=(assignee or author).id, group_id=group.id if group else None
    )
    session.add(task)
    await session.commit()
    return task


async def _comment(service, task, user, text="Текст"):
    return await service.add_comment(task.id, CommentCreate(content=text), user)


class TestReadingComments:
    async def test_unrelated_user_cannot_read_comments(self, session):
        owner = await make_user(session)
        stranger = await make_user(session)
        task = await _task(session, owner)
        service = build_service(session)
        await _comment(service, task, owner)

        with pytest.raises(HTTPException) as exc:
            await service.get_by_task_paginated(task.id, 0, 50, stranger)

        assert exc.value.status_code == 403

    async def test_author_assignee_manager_and_admin_can_read(self, session):
        author = await make_user(session)
        assignee = await make_user(session)
        manager = await make_user(session, role="manager")
        admin = await make_user(session, role="admin")
        task = await _task(session, author, assignee)
        service = build_service(session)
        await _comment(service, task, author)

        for user in (author, assignee, manager, admin):
            comments, total = await service.get_by_task_paginated(task.id, 0, 50, user)
            assert total == 1 and len(comments) == 1

    async def test_group_member_can_read_and_comment(self, session):
        author = await make_user(session)
        member = await make_user(session)
        group = GroupModel(name="Группа комментариев")
        session.add(group)
        await session.commit()
        repo = GroupRepository(session)
        await repo.add_user_in_group(await repo.get_by_id_users_in_group(group.id), member)
        task = await _task(session, author, group=group)
        service = build_service(session)

        await _comment(service, task, member, "От участника группы")
        comments, total = await service.get_by_task_paginated(task.id, 0, 50, member)

        assert total == 1 and comments[0].content == "От участника группы"

    async def test_missing_task_is_404_before_access(self, session):
        user = await make_user(session)
        with pytest.raises(HTTPException) as exc:
            await build_service(session).get_by_task_paginated(999999, 0, 50, user)
        assert exc.value.status_code == 404

    async def test_unrelated_user_still_cannot_write(self, session):
        owner = await make_user(session)
        stranger = await make_user(session)
        task = await _task(session, owner)
        with pytest.raises(HTTPException) as exc:
            await _comment(build_service(session), task, stranger)
        assert exc.value.status_code == 403


# ── через HTTP: роутер должен передавать group_repo, иначе участник группы не прочтёт и не напишет ──────────


@pytest.fixture
def no_notifications():
    with patch("src.services.comments_service.notify_comment_added", new_callable=AsyncMock):
        yield


async def _login(client, username, password="pass123456"):
    resp = await client.post("/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


class TestCommentsOverHttp:
    async def test_group_member_reads_and_writes_stranger_is_refused(self, engine, client, no_notifications):
        sessions = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        async with sessions() as s:
            author = await make_user(s, username="c_author", password="pass123456")
            member = await make_user(s, username="c_member", password="pass123456")
            await make_user(s, username="c_stranger", password="pass123456")
            group = GroupModel(name="Группа HTTP")
            s.add(group)
            await s.commit()
            repo = GroupRepository(s)
            await repo.add_user_in_group(await repo.get_by_id_users_in_group(group.id), member)
            task = await _task(s, author, group=group)
            task_id = task.id
        member_h = await _login(client, "c_member")
        stranger_h = await _login(client, "c_stranger")

        posted = await client.post(
            f"/comments/tasks/{task_id}/comment", json={"content": "от группы"}, headers=member_h
        )
        assert posted.status_code in (200, 201), posted.text
        listed = await client.get(f"/comments/tasks/{task_id}/comments", headers=member_h)
        assert listed.status_code == 200 and listed.json()["total"] == 1

        denied = await client.get(f"/comments/tasks/{task_id}/comments", headers=stranger_h)
        assert denied.status_code == 403
