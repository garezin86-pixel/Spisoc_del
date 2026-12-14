"""Раздача фронтенда: кэш для хэшированных ресурсов, no-cache для HTML, сжатие, 404 для устаревших чанков."""

import gzip

import httpx
import pytest
from fastapi import FastAPI

from src.core.frontend_files import IMMUTABLE, REVALIDATE, mount_frontend

pytestmark = pytest.mark.asyncio

JS = "export const answer = 42;\n" * 400  # заведомо больше minimum_size и хорошо сжимается


@pytest.fixture
def web(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>t</title>", encoding="utf-8")
    (tmp_path / "assets" / "index-AbC123.js").write_text(JS, encoding="utf-8", newline="\n")
    (tmp_path / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    app = FastAPI()

    @app.get("/api/ping")
    async def ping():
        return {"pong": True}

    mount_frontend(app, tmp_path)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def test_hashed_asset_is_cached_forever(web):
    r = await web.get("/assets/index-AbC123.js")
    assert r.status_code == 200
    assert r.headers["cache-control"] == IMMUTABLE


async def test_html_must_be_revalidated(web):
    for path in ("/", "/index.html"):
        r = await web.get(path)
        assert r.status_code == 200, path
        assert r.headers["cache-control"] == REVALIDATE, path


async def test_other_files_keep_default_caching(web):
    r = await web.get("/favicon.svg")
    assert r.status_code == 200
    assert "cache-control" not in r.headers


async def test_missing_old_chunk_is_404_not_index_html(web):
    """После обновления старое имя чанка исчезает: ответ 404 (а не index.html) даёт браузеру понятную ошибку загрузки
    модуля, по которой фронтенд перезагружает страницу."""
    r = await web.get("/assets/Dashboard-OLDHASH.js")
    assert r.status_code == 404


async def test_assets_are_gzipped_when_client_accepts(web):
    r = await web.get("/assets/index-AbC123.js", headers={"Accept-Encoding": "gzip"})
    assert r.headers["content-encoding"] == "gzip"
    assert int(r.headers["content-length"]) < len(JS) / 5
    assert r.text == JS  # httpx распаковал


async def test_no_compression_without_accept_encoding(web):
    r = await web.get("/assets/index-AbC123.js", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in r.headers
    assert r.text == JS


async def test_conditional_request_returns_304(web):
    first = await web.get("/assets/index-AbC123.js", headers={"Accept-Encoding": "identity"})
    again = await web.get(
        "/assets/index-AbC123.js",
        headers={"If-None-Match": first.headers["etag"], "Accept-Encoding": "identity"},
    )
    assert again.status_code == 304


async def test_api_routes_are_not_shadowed_or_compressed(web):
    r = await web.get("/api/ping", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.json() == {"pong": True}
    assert "content-encoding" not in r.headers


def test_gzip_helper_sanity():
    assert gzip.decompress(gzip.compress(JS.encode())) == JS.encode()
