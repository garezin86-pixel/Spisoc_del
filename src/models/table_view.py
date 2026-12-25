# src/models/table_view.py
"""Сохранённые виды таблиц (Smart Tables, этап 8): набор колонок, фильтров и сортировки одного источника.

Вид принадлежит КОМПАНИИ (TenantMixin); `owner_id` — автор (ON DELETE SET NULL, чтобы при увольнении автора общий вид
не пропадал). Личный вид видит только автор, общий — вся компания (если ей доступен источник). Колонки, фильтры и
сортировка хранятся так, как их принимает запрос таблицы (`/api/tables/{source}/rows`); при открытии вида интерфейс
отбрасывает то, чего в таблице больше нет (например, удалённое своё поле). Удаление мягкое.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.db import Base
from src.models.audit import AuditMixin, SoftDeleteMixin
from src.models.mixins import TenantMixin


class TableViewVisibility(str, Enum):
    private = "private"  # только автор
    shared = "shared"  # вся компания (создают и делают общими admin и manager)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TableViewModel(AuditMixin, SoftDeleteMixin, TenantMixin, Base):
    __tablename__ = "table_views"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)  # clients | deals | deal_items | uct_<id>
    visibility: Mapped[str] = mapped_column(
        String(10), nullable=False, default=TableViewVisibility.private.value, server_default="private"
    )
    owner_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    columns: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )  # пусто — колонки источника по умолчанию
    filters: Mapped[list[dict[str, Any]] | dict[str, Any]] = mapped_column(JSON, nullable=False, default=list)
    sort: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    # ширины, закрепление, итоги, группировка; NULL — вид не меняет оформление пользователя
    layout: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON(none_as_null=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    __table_args__ = (Index("ix_table_views_source", "source"), Index("ix_table_views_owner_id", "owner_id"))

    def __str__(self):
        return f"{self.name} (id={self.id}, source={self.source})"


class TableViewDefaultModel(TenantMixin, Base):
    """Стартовый вид пользователя для источника. `view_key` — `view:<id>` или `builtin:<slug>`."""

    __tablename__ = "table_view_defaults"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    view_key: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (UniqueConstraint("user_id", "source", name="uq_table_view_defaults_user_source"),)
