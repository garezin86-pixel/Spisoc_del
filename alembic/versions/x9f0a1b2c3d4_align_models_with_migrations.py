"""выровнять БД и модели: недостающие индексы, лишний unique, NOT NULL у created_at

`alembic check` показывал расхождения между моделями и схемой, собранной миграциями. Сами индексы теперь
объявлены в моделях; эта миграция приводит к тому же состоянию любую существующую БД:

* индексы audit_log (4 шт.) и ix_comments_not_deleted: созданы ранними миграциями, но в части БД сняты
  (автогенерированный DROP в 4c9b58a062c6 был закомментирован уже после применения);
* ix_spisok_del_reminder_pending: миграция 4a3d7909f328 строила его по колонке is_done, которую потом
  удалили вместе с индексом, поэтому на БД, собранной с нуля, его нет; условие — как в модели (status);
* personal_access_tokens_token_hash_key: дублирует уникальный индекс ix_personal_access_tokens_token_hash;
* created_at у task_dependencies, two_factor_recovery_codes, webhooks: в БД допускал NULL, модель — NOT NULL.

Всё идемпотентно (IF NOT EXISTS / IF EXISTS), данные не удаляются. Строки с created_at IS NULL (если есть)
получают now(): настоящее время создания неизвестно.

Revision ID: x9f0a1b2c3d4
Revises: w8e9f0a1b2c3
Create Date: 2026-12-05
"""

import sqlalchemy as sa

from alembic import op

revision = "x9f0a1b2c3d4"
down_revision = "w8e9f0a1b2c3"
branch_labels = None
depends_on = None

_CREATED_AT_TABLES = ("task_dependencies", "two_factor_recovery_codes", "webhooks")


def upgrade() -> None:
    op.create_index("ix_audit_log_entity", "audit_log", ["entity_type", "entity_id", "changed_at"], if_not_exists=True)
    op.create_index("ix_audit_log_user_id", "audit_log", ["user_id", "changed_at"], if_not_exists=True)
    op.create_index("ix_audit_log_action", "audit_log", ["action", "changed_at"], if_not_exists=True)
    op.create_index("ix_audit_log_changed_at", "audit_log", ["changed_at"], if_not_exists=True)
    op.create_index(
        "ix_comments_not_deleted",
        "comments",
        ["task_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
        if_not_exists=True,
    )
    op.create_index(
        "ix_spisok_del_reminder_pending",
        "spisok_del",
        ["deadline"],
        postgresql_where=sa.text("reminder_sent = false AND status != 'done' AND user_id IS NOT NULL"),
        if_not_exists=True,
    )

    # Уникальность token_hash остаётся за уникальным индексом ix_personal_access_tokens_token_hash.
    op.execute("ALTER TABLE personal_access_tokens DROP CONSTRAINT IF EXISTS personal_access_tokens_token_hash_key")

    for table in _CREATED_AT_TABLES:
        op.execute(f"UPDATE {table} SET created_at = now() WHERE created_at IS NULL")
        op.alter_column(table, "created_at", existing_type=sa.DateTime(timezone=True), nullable=False)


def downgrade() -> None:
    # Откатывается только NOT NULL. Индексы и удалённый дубль unique не возвращаем: миграция идемпотентна и не
    # знает, были ли индексы до неё; они безвредны и нужны запросам.
    for table in _CREATED_AT_TABLES:
        op.alter_column(table, "created_at", existing_type=sa.DateTime(timezone=True), nullable=True)
