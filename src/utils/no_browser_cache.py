# src/utils/no_browser_cache.py
"""Запрет браузерного кэширования ответов API.

fastapi-cache2 добавляет к каждому кэшируемому ответу заголовки `Cache-Control: max-age=<TTL>` и `ETag`. Серверный
кэш у нас версионный и сбрасывается при изменении данных, но браузер про это не знает: он держит GET /tasks/filter
(120 с), /users и /groups (300 с) у себя и после обновления страницы показывает прежние данные, хотя PATCH уже
записан (канбан не кэшируется и поэтому показывал правильный статус). Заменяем такой max-age на no-store: решение
«отдать из кэша» принимает только сервер, где оно согласовано с инвалидацией.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

NO_STORE = "no-store"


class NoBrowserCacheMiddleware:
    """ASGI-middleware: у ответов API на GET/HEAD Cache-Control с max-age превращается в no-store."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("GET", "HEAD"):
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                cache_control = headers.get("cache-control", "")
                if "max-age" in cache_control and "immutable" not in cache_control:
                    headers["cache-control"] = NO_STORE
                    if "etag" in headers:
                        del headers["etag"]  # без кэша в браузере условные запросы не нужны
            await send(message)

        await self.app(scope, receive, send_wrapper)
