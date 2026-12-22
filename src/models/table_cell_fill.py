# src/models/table_cell_fill.py
"""Заливка ячеек Smart Tables: цвет, которым пользователи отметили ячейку (как заливка в Excel).

Заливка принадлежит КОМПАНИИ (TenantMixin) и видна всем, кто видит таблицу. Ячейка задаётся тройкой
(источник, id строки, ключ колонки): таблицы CRM — это живые запросы к данным, поэтому «клетки» в самой базе нет.
Цвет — только имя из белого списка (`FILL_COLORS` в src/schemas/tables.py), а не произвольный CSS.
Удаление строки или колонки заливку не стирает, но и не показывает: читаются только заливки строк текущей страницы.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.db import Base
from src.models.mixins import TenantMixin


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TableCellFillModel(TenantMixin, Base):
    __tablename__ = "table_cell_fills"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)  # clients | deals | deal_items | uct_<id>
    row_id: Mapped[int] = mapped_column(Integer, nullable=False)
    column_key: Mapped[str] = mapped_column(String(64), nullable=False)
    color: Mapped[str] = mapped_column(String(16), nullable=False)
    updated_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("workspace_id", "source", "row_id", "column_key", name="uq_table_cell_fills_cell"),
        Index("ix_table_cell_fills_source_row", "workspace_id", "source", "row_id"),
    )

    def __str__(self):
        return f"{self.source}#{self.row_id}.{self.column_key}={self.color}"
