import hashlib
import uuid
from typing import Any

from fastapi import Request, Response

from src.utils.cache_manager import cache_manager


async def user_scoped_key_builder(
    func,
    namespace: str = "",
    *,
    request: Request | None = None,
    response: Response | None = None,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> str:
    """Build stable, versioned cache keys for endpoints that depend on the current user."""
    user = kwargs.get("current_user")
    user_id = getattr(user, "id", "anonymous")

    if request is not None:
        raw_key = f"{request.method}:{request.url.path}?{request.url.query}:user={user_id}"
    else:
        raw_key = f"{func.__module__}:{func.__name__}:user={user_id}:{kwargs}"

    digest = hashlib.md5(raw_key.encode()).hexdigest()

    # Версия namespace входит в ключ: инвалидация поднимает версию (см. cache_manager), и ответы, посчитанные
    # до изменения, оказываются под старой версией — их никто не читает, даже если запишутся позже сброса.
    # Если инвалидация не удалась или Redis недоступен — уникальный ключ: кэш для этого запроса не используется.
    short_namespace = namespace.rsplit(":", 1)[-1]
    if cache_manager.is_bypassed(short_namespace):
        return f"{namespace}:bypass:{uuid.uuid4().hex}"
    version = await cache_manager.get_version(short_namespace)
    if version is None:
        return f"{namespace}:bypass:{uuid.uuid4().hex}"
    return f"{namespace}:v{version}:{digest}"
