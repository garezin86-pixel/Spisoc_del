import asyncio
import json

from h import *


async def main():
    ids = {
        "task_id": 1,
        "blocker_task_id": 4,
        "client_id": 1,
        "deal_id": 1,
        "group_id": 1,
        "stage_id": 1,
        "pipeline_id": 1,
        "interaction_id": 1,
        "event_id": 1,
        "tag_id": 1,
        "user_id": 8,
        "other_user_id": 4,
        "attachment_id": 1,
        "notification_id": 1,
        "entity_id": 1,
        "token": "x",
        "source": "clients",
    }
    IDS.update(ids)
    steps = [  # (ключ, актёр, метод, путь, тело)
        ("project_id", 2, "POST", "/api/projects", {"name": "Проект A"}),
        ("contact_id", 3, "POST", "/api/clients/1/contacts", {"name": "Контакт A"}),
        ("template_id", 1, "POST", "/api/templates", {"title": "Шаблон A"}),
        ("webhook_id", 3, "POST", "/api/webhooks", {"url": "https://93.184.216.34/hook", "events": ["task.created"]}),
        (
            "field_id",
            1,
            "POST",
            "/api/custom-fields",
            {"entity_type": "client", "name": "Поле A", "field_type": "text"},
        ),
        ("view_id", 3, "POST", "/api/table-views", {"name": "Вид A", "source": "clients"}),
        ("table_id", 3, "POST", "/api/user-custom-tables", {"name": "Таблица A"}),
        ("token_id", 3, "POST", "/api/tokens", {"name": "PAT A"}),
        ("message_id", 3, "POST", "/api/chat/messages", {"content": "Привет"}),
        ("preset_id", 3, "POST", "/api/tasks/presets", {"name": "Пресет A"}),
        ("invite_id", 1, "POST", "/api/workspace/invites", None),
    ]
    async with client() as c:
        await call(c, 1, "/api/tables")
        for key, uid, m, p, b in steps:
            code, r = await send(c, uid, m, p, b)
            val = None
            if code < 300:
                try:
                    j = r.json()
                    val = j.get("id") if isinstance(j, dict) else None
                except Exception:
                    pass
            IDS[key] = val if val is not None else 999999
            print(f"{key:12} {m} {p:34} -> {code} id={val}")
        # зависимые: колонка и строка пользовательской таблицы, пункт чек-листа, пункт шаблона
        t = IDS["table_id"]
        for key, uid, m, p, b in [
            ("column_id", 3, "POST", f"/api/user-custom-tables/{t}/columns", {"name": "Название", "data_type": "text"}),
            ("row_id", 3, "POST", f"/api/user-custom-tables/{t}/rows", {}),
            ("checklist_item_id", 3, "POST", "/api/tasks/1/checklist", {"title": "Пункт"}),
        ]:
            code, r = await send(c, uid, m, p, b)
            val = r.json().get("id") if code < 300 else None
            IDS[key] = val if val is not None else 999999
            print(f"{key:18} {m} {p:44} -> {code} id={val}")
    json.dump(IDS, open(IDS_FILE, "w"), ensure_ascii=False, indent=1)
    await get_engine().dispose()
    from src.core.security import hash_password

    psql(
        f"update users set password_hash='{hash_password('Passw0rd!x')}'", DB
    )  # настоящий хэш: нужен маршруту смены пароля
    psql(f"select pg_terminate_backend(pid) from pg_stat_activity where datname='{DB}' and pid<>pg_backend_pid()")
    psql(f"drop database if exists {TPL}")
    r = psql(f"create database {TPL} template {DB}")
    print("снимок:", r.stderr.strip() or "ok")


asyncio.run(main())
