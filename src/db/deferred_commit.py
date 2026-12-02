# src/db/deferred_commit.py
"""Отложенный коммит: несколько записей сервисов в одной транзакции (Smart Tables, этап 10).

Сервисы и репозитории CRM коммитят сами, после каждой записи. Чтобы вставка диапазона из Excel шла «всё или ничего»,
не переписывая их, на время блока `commit()` сессии превращается во `flush()`: изменения уходят в базу (слушатели аудита
и `rows_changed` видят их на flush), но транзакция остаётся открытой. Настоящий `commit()` или `rollback()` вызывает
владелец блока после его завершения. Откат отбрасывает и аудит, и ожидающие события `rows_changed`; коммит отправляет
события один раз на всю пачку.

Блок не вложенный и действует на одну сессию (один запрос). Код внутри блока не должен вызывать `rollback()` сам:
он отбросил бы и уже записанное.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession


@asynccontextmanager
async def deferred_commit(session: AsyncSession) -> AsyncIterator[None]:
    """Внутри блока `session.commit()` только сбрасывает изменения в базу (flush); коммитит и откатывает вызывающий."""
    if "commit" in session.__dict__:
        raise RuntimeError("deferred_commit не вкладывается")

    async def flush_only() -> None:
        await session.flush()

    session.__dict__["commit"] = flush_only  # атрибут экземпляра заслоняет метод класса только для этой сессии
    try:
        yield
    finally:
        session.__dict__.pop("commit", None)
