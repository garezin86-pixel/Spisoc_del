import asyncio
import signal

import structlog

from src.bot import setup as bot_setup
from src.core.logging import setup_logging
from src.core.redis import redis as shared_redis
from src.core.sentry import setup_sentry
from src.core.ws_manager import ws_manager
from src.db.task_cache_invalidation import wait_idle as wait_cache_invalidations
from src.utils.cache_manager import cache_manager

setup_sentry()
setup_logging()

logger = structlog.get_logger()


def setup_cache() -> None:
    """Даёт процессу бота Redis для сброса кэшей. Без этого `cache_manager` здесь пуст, и изменения из бота не
    сбрасывают ни список задач, ни дашборд в веб-интерфейсе (lifespan из src/main.py в этом процессе не выполняется)."""
    cache_manager.redis = shared_redis


async def main() -> None:
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    await logger.ainfo("bot_service_starting")
    setup_cache()
    # WebSocket-клиенты живут в процессе API; бот публикует им события (сообщения
    # чата из Telegram, принудительное отключение заблокированных) через Redis.
    await ws_manager.start_redis_bridge(shared_redis, listen=False)
    await bot_setup.start_bot()
    if bot_setup.polling_task is None:
        raise RuntimeError("Bot polling did not start")

    try:
        await stop_event.wait()
    finally:
        await bot_setup.stop_bot()
        await wait_cache_invalidations()  # сбросы идут фоновыми задачами: дождаться их до закрытия процесса
        await ws_manager.stop_redis_bridge()
        await logger.ainfo("bot_service_stopped")


if __name__ == "__main__":
    asyncio.run(main())
