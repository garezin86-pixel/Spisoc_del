# src/services/table_access.py
"""Права участника таблицы с ограниченным доступом: личные и полученные через группы (берётся наибольшее)."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.group import user_group
from src.models.user_custom_table import UserCustomTableMemberModel, UserTableGroupAccessModel


@dataclass(frozen=True)
class MemberAccess:
    can_edit: bool  # менять строки
    is_admin: bool = False  # настройки, колонки, участники (но не удаление таблицы)

    def merge(self, other: "MemberAccess | None") -> "MemberAccess":
        if other is None:
            return self
        return MemberAccess(self.can_edit or other.can_edit, self.is_admin or other.is_admin)


async def member_access_map(session: AsyncSession, user_id: int) -> dict[int, MemberAccess]:
    """id таблицы → права пользователя как участника (напрямую или через группу)."""
    member, group = UserCustomTableMemberModel, UserTableGroupAccessModel
    direct = select(member.table_id, member.can_edit, member.is_admin).where(
        member.user_id == user_id, member.not_deleted_filter()
    )
    groups = select(user_group.c.group_id).where(user_group.c.user_id == user_id)
    through = select(group.table_id, group.can_edit, group.is_admin).where(group.group_id.in_(groups))
    found: dict[int, MemberAccess] = {}
    for query in (direct, through):
        for table_id, can_edit, is_admin in (await session.execute(query)).all():
            access = MemberAccess(bool(can_edit or is_admin), bool(is_admin))
            found[table_id] = access.merge(found.get(table_id))
    return found
