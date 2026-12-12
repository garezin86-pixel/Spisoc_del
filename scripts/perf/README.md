# Нагрузочные замеры (C4)

Замеряет настоящее приложение (ASGI, без сети) на базе с реалистичным объёмом данных: считает SQL-запросы на каждый
запрос, ищет повторяющиеся (N+1) и снимает `EXPLAIN (ANALYZE, BUFFERS)` для тяжёлых.

## Подготовка (один раз)
1. Отдельная база (в имени `perf` или `test`!), схема — миграциями:
   ```
   docker exec spisoc_postgres psql -U postgres -c "CREATE DATABASE spisok_perf"
   set DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/spisok_perf
   alembic upgrade head
   ```
2. Данные (около 30 секунд; скрипт сам откажется работать на базе без `perf`/`test` в имени):
   ```
   type scripts\perf\seed.sql | docker exec -i spisoc_postgres psql -U postgres spisok_perf -q
   ```
   Пароль и порт подставьте свои. На Linux/macOS: `docker exec -i spisoc_postgres psql -U postgres spisok_perf -q < scripts/perf/seed.sql`.

## Запуск
```
set PERF_DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/spisok_perf
cd scripts\perf
python run.py                          # таблица: время 1-го и 2-го запуска, число SQL, N+1
python explain.py "T uct_1 rows sort number col" "tasks search plain user"   # планы по названиям сценариев
python prof.py                         # профиль Python-части (по умолчанию: сводка сделок по client_name)
```
Кэш в замерах выключен намеренно: меряется холодный путь через БД. Первый запуск включает холодный кэш PostgreSQL,
второй — тёплый; ориентируйтесь на второй.
