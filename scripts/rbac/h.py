import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# Подключение к PostgreSQL, где можно создавать базы. Примеры (cmd): set RBAC_PG_BASE=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432
#   set RBAC_PSQL=docker exec -i spisoc_postgres psql -U postgres        (psql внутри контейнера)
PG_BASE = os.environ.get("RBAC_PG_BASE", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432")
PSQL = os.environ.get("RBAC_PSQL", "psql -h 127.0.0.1 -U postgres")
DB, TPL = (
    "spisok_rbac",
    "spisok_rbac_tpl",
)  # рабочая база и её снимок; ТОЛЬКО отдельные базы, их пересоздают на каждом шаге
os.environ.setdefault("BOT_TOKEN", "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ012345678")
os.environ["PERF_DATABASE_URL"] = f"{PG_BASE}/{DB}"
sys.path.insert(0, HERE)
SRC_ROOT = os.environ.get("SRC_ROOT", os.path.abspath(os.path.join(HERE, "..", "..")))
os.environ["SRC_ROOT"] = SRC_ROOT
# Исходники проекта должны быть на пути поиска ДО любого `import src...`, независимо от порядка импортов ниже
# (линтер сортирует импорты и не должен ломать запуск).
sys.path.insert(0, SRC_ROOT)
from common import *  # app, client(), token(), captured, NullBackend

from src.db import get_engine  # noqa: E402

ACTORS = [
    ("anon", None),
    ("b_admin", 5),
    ("a_other", 4),
    ("a_owner", 3),
    ("a_manager", 2),
    ("a_admin", 1),
    ("platform_admin", 7),
]
SPEC = app.openapi()
SK = SPEC["components"]["schemas"]
IDS_FILE = os.path.join(HERE, "ids.json")


def psql(sql, db="postgres"):
    import shlex

    return subprocess.run(shlex.split(PSQL) + ["-qAt", "-d", db, "-c", sql], capture_output=True, text=True)


async def reset_db(from_tpl=True):
    await get_engine().dispose()
    psql(f"select pg_terminate_backend(pid) from pg_stat_activity where datname='{DB}' and pid<>pg_backend_pid()")
    psql(f"drop database if exists {DB}")
    r = psql(f"create database {DB} template {TPL}")
    if r.returncode or "ERROR" in r.stderr:
        raise RuntimeError(r.stderr)


def deref(s):
    while isinstance(s, dict) and "$ref" in s:
        s = SK[s["$ref"].split("/")[-1]]
    return s


ID_GUESS = {
    "user_id": 3,
    "assignee_id": 3,
    "owner_id": 3,
    "group_id": 1,
    "client_id": 1,
    "deal_id": 1,
    "stage_id": 1,
    "pipeline_id": 1,
    "project_id": None,
    "task_id": 1,
    "blocker_task_id": 4,
    "tag_id": 1,
    "event_id": 1,
    "contact_id": None,
}


def example(schema, name="", depth=0):
    s = deref(schema)
    if depth > 6 or not isinstance(s, dict):
        return None
    if "default" in s and s["default"] is not None:
        return s["default"]
    if "enum" in s:
        return s["enum"][0]
    for key in ("anyOf", "oneOf"):
        if key in s:
            opts = [o for o in s[key] if deref(o).get("type") != "null"]
            return example(opts[0], name, depth + 1) if opts else None
    if "allOf" in s:
        return example(s["allOf"][0], name, depth + 1)
    t = s.get("type")
    f = s.get("format")
    if t == "object" or "properties" in s:
        out = {}
        for k, v in s.get("properties", {}).items():
            if k in s.get("required", []):
                out[k] = example(v, k, depth + 1)
        return out
    if t == "array":
        return []
    if t == "integer":
        return IDS.get(name) or ID_GUESS.get(name) or 1
    if t == "number":
        return 1
    if t == "boolean":
        return False
    if f == "email":
        return "x@example.com"
    if f == "date-time":
        return "2030-01-01T10:00:00+00:00"
    if f == "date":
        return "2030-01-01"
    if name in ("url",):
        return "https://example.com/hook"
    if name == "password" or name.endswith("password"):
        return "Passw0rd!x"
    if name in ("events",):
        return ["task.created"]
    return "x"


IDS = {}
if os.path.exists(IDS_FILE):
    IDS = json.load(open(IDS_FILE))


def hdr(uid):
    return {"Authorization": f"Bearer {token(uid)}"} if uid else {}


async def send(c, uid, method, path, body=None, params=None):
    kw = {"headers": hdr(uid)}
    if body is not None:
        kw["json"] = body
    if params:
        kw["params"] = params
    try:
        r = await c.request(method, path, **kw)
        return r.status_code, r
    except Exception as e:
        return 599, e
