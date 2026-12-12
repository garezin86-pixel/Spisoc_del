"""Раздача собранного фронтенда: кэширование и сжатие.

Vite кладёт в frontend/dist/assets файлы с хэшем содержимого в имени (index-AbC123.js): при любом изменении имя
меняется, поэтому такой файл можно кэшировать навсегда. А index.html ссылается на текущие имена и кэшироваться не
должен, иначе после обновления браузер продолжит открывать старую версию. Это важно для разбиения бандла на чанки:
крупные библиотеки (react, графики) лежат отдельными файлами и после обновления приложения не скачиваются заново.
"""

from pathlib import Path

from fastapi import FastAPI
from starlette.middleware.gzip import GZipMiddleware
from starlette.staticfiles import StaticFiles

IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"  # можно хранить, но перед использованием спросить сервер (ETag -> 304)


class FrontendFiles(StaticFiles):
    """StaticFiles с заголовками Cache-Control для хэшированных ресурсов и HTML."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            normalized = path.replace("\\", "/")
            if normalized.startswith("assets/"):
                response.headers["Cache-Control"] = IMMUTABLE
            elif normalized in ("", ".", "index.html") or normalized.endswith(".html"):
                response.headers["Cache-Control"] = REVALIDATE
        return response


def mount_frontend(app: FastAPI, directory: Path) -> None:
    """Монтирует фронтенд в корень. Сжатие (gzip) только для статики: API и WebSocket не затрагиваются; за Caddy,
    который уже сжимает, повторно ничего не сжимается (заголовок Content-Encoding уже стоит)."""
    files = FrontendFiles(directory=directory, html=True)
    app.mount("/", GZipMiddleware(files, minimum_size=1024, compresslevel=6), name="static")
