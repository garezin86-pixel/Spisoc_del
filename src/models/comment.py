# src/models/comment.py
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.db import Base
from src.models.audit import AuditMixin, SoftDeleteMixin
from src.models.mixins import TenantMixin

if TYPE_CHECKING:
    from src.models.user import (
        UserModel,
    )


class CommentModel(AuditMixin, SoftDeleteMixin, TenantMixin, Base):
    __tablename__ = "comments"

    __table_args__ = (Index("ix_comments_not_deleted", "task_id", postgresql_where=text("deleted_at IS NULL")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    content: Mapped[str] = mapped_column(Text)
    task_id: Mapped[int] = mapped_column(ForeignKey("spisok_del.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    task = relationship("SpisokModel", back_populates="comments")
    user: Mapped["UserModel"] = relationship(back_populates="comments")

    def __str__(self):
        return f"{self.content}"
