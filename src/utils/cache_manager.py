# src/utils/cache_manager.py
"""Инвалидация HTTP-кэша через версии namespace.

Раньше инвалидация сканировала Redis (SCAN по маске `*tasks*`) и удаляла ключи по одному. Это давало две проблемы:
  * гонка: GET, начатый до изменения, мог записать СТАРЫЙ ответ уже после сброса, и он жил до конца TTL;
  * при недоступном Redis сброс молча пропускался.

Теперь ключ кэша содержит номер версии namespace (`fastapi-cache:tasks:v<N>:<digest>`), а инвалидация — один
атомарный INCR счётчика `cache-version:<namespace>`. Запрос, начатый до изменения, запишет ответ под старой
версией, и никто его не прочитает. Старые ключи сами истекают по TTL. Если INCR не удался даже после повтора,
в Redis ставится общая пометка `cache-bypass:<namespace>` (на время максимального TTL), и ВСЕ процессы перестают
использовать кэш этого namespace (см. get_version); локально то же делает is_bypassed.
"""

import asyncio
import logging
import os
import time
from typing import Optional

import structlog
from redis.asyncio import Redis

logger = logging.getLogger(__name__)
event_logger = structlog.get_logger()

VERSION_KEY_PREFIX = "cache-version"
BYPASS_KEY_PREFIX = "cache-bypass"  # общая для всех процессов пометка «сброс не удался, кэшу не верить»
REDIS_OP_TIMEOUT = 1.0
# Не меньше максимального TTL среди кэшируемых эндпоинтов (tasks — 120 с, users/groups — 300 с):
# за это время все записи, оставшиеся от непрошедшей инвалидации, истекут.
BYPASS_SECONDS = 300.0
INCR_ATTEMPTS = 2
INCR_RETRY_DELAY = 0.05


class CacheManager:
    """Менеджер версий кэша."""

    def __init__(self, redis_client: Optional[Redis] = None):
        self.redis = redis_client
        self.testing = os.getenv("TESTING") == "True"
        self._bypass_until: dict[str, float] = {}

    @property
    def active(self) -> bool:
        return not self.testing and self.redis is not None

    def is_bypassed(self, namespace: str) -> bool:
        """True, если инвалидация namespace не удалась и кэшу пока нельзя доверять."""
        until = self._bypass_until.get(namespace)
        if until is None:
            return False
        if time.monotonic() >= until:
            del self._bypass_until[namespace]
            return False
        return True

    async def get_version(self, namespace: str) -> Optional[str]:
        """Текущая версия namespace.

        "0" — кэш неактивен (тесты, нет Redis) или счётчика ещё нет; None — Redis недоступен, и вызывающий
        обязан не пользоваться кэшем для этого запроса.
        """
        redis = self.redis
        if not self.active or redis is None:
            return "0"
        try:
            # Версия и пометка обхода — одним запросом: лишнего обращения к Redis на каждый запрос не прибавляется.
            raw, bypass = await asyncio.wait_for(
                redis.mget(f"{VERSION_KEY_PREFIX}:{namespace}", f"{BYPASS_KEY_PREFIX}:{namespace}"),
                REDIS_OP_TIMEOUT,
            )
        except Exception as e:
            await event_logger.aerror("cache_error", error="version_read_failed", namespace=namespace, detail=str(e))
            return None
        if bypass is not None:
            return None  # другой процесс не смог сбросить кэш: до конца TTL ответам этого namespace верить нельзя
        if raw is None:
            return "0"
        return raw.decode() if isinstance(raw, (bytes, bytearray)) else str(raw)

    async def invalidate_namespace(self, namespace: str) -> bool:
        """Поднимает версию namespace. True — успешно (или кэш неактивен), False — инвалидация не удалась."""
        redis = self.redis
        if not self.active or redis is None:
            return True
        key = f"{VERSION_KEY_PREFIX}:{namespace}"
        last_error: Exception | None = None
        for attempt in range(INCR_ATTEMPTS):
            try:
                new_version = await asyncio.wait_for(redis.incr(key), REDIS_OP_TIMEOUT)
                await event_logger.ainfo("cache_invalidated", namespace=namespace, version=new_version)
                return True
            except Exception as e:
                last_error = e
                if attempt + 1 < INCR_ATTEMPTS:
                    await asyncio.sleep(INCR_RETRY_DELAY)
        self._bypass_until[namespace] = time.monotonic() + BYPASS_SECONDS
        # Пометка в Redis, чтобы обход включился во ВСЕХ процессах, а не только в этом: иначе другой воркер продолжил бы
        # читать записи под прежней версией. Если не получится и она (Redis недоступен целиком) — чтение у остальных
        # воркеров тоже не работает, и они сами обходят кэш (get_version вернёт None).
        try:
            await asyncio.wait_for(
                redis.set(f"{BYPASS_KEY_PREFIX}:{namespace}", "1", ex=int(BYPASS_SECONDS)), REDIS_OP_TIMEOUT
            )
        except Exception:
            pass
        await event_logger.aerror(
            "cache_error",
            error="invalidation_failed_cache_bypassed",
            namespace=namespace,
            bypass_seconds=BYPASS_SECONDS,
            detail=str(last_error),
        )
        logger.error("Cache invalidation failed for %s; cache bypassed for %ss", namespace, BYPASS_SECONDS)
        return False

    async def invalidate_users(self) -> bool:
        """Инвалидировать кэш пользователей"""
        return await self.invalidate_namespace("users")

    async def invalidate_groups(self) -> bool:
        """Инвалидировать кэш групп"""
        return await self.invalidate_namespace("groups")

    async def invalidate_tasks(self) -> bool:
        """Инвалидировать кэш задач"""
        return await self.invalidate_namespace("tasks")


# Глобальный экземпляр (redis подставляется в lifespan, см. src/main.py)
cache_manager = CacheManager()
