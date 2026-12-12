# Матрица доступа (C2)

Вызывает каждый маршрут приложения от семи ролей (аноним, admin другой компании, посторонний обычный пользователь, владелец,
manager, admin, platform-admin) на базе из двух компаний и строит `docs/ACCESS_MATRIX.md`. Поведение, а не политика: расхождения
с задуманным отмечайте и правьте.

Нужен PostgreSQL, где можно создавать и удалять базы. Две базы (`spisok_rbac`, `spisok_rbac_tpl`) **пересоздаются на каждом шаге**:
не указывайте рабочие.

## Подготовка (один раз)
```
set RBAC_PG_BASE=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432
set RBAC_PSQL=docker exec -i spisoc_postgres psql -U postgres
%RBAC_PSQL% -c "CREATE DATABASE spisok_rbac"
set DATABASE_URL=%RBAC_PG_BASE%/spisok_rbac
alembic upgrade head
type scripts\rbac\world.sql | %RBAC_PSQL% -d spisok_rbac -q
cd scripts\rbac
python bootstrap.py          :: создаёт недостающие объекты через API и делает снимок базы
```
Пароль и порт подставьте свои. На Linux/macOS: `cat world.sql | docker exec -i ... psql -U postgres -d spisok_rbac -q`.

## Прогон и отчёт
```
python probe.py 280          :: бюджет секунд; прогон возобновляемый, повторяйте до «осталось маршрутов: 0»
python report.py ..\..\docs\ACCESS_MATRIX.md
```
`probe.py` после каждого успешного изменяющего запроса возвращает базу из снимка. Исключены: вход и регистрация, ИИ, push,
метрики, загрузка файлов, демо-данные (см. список в конце отчёта).
