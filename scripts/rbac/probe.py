import asyncio
import json
import re
import sys

from h import *

RES = os.path.join(HERE, "results.json")
SKIP_PREFIX = ("/api/auth", "/api/ai", "/api/push", "/metrics", "/health", "/api/demo")
SKIP_PARTS = ("/feed.ics", "/avatar", "/webhooks/{webhook_id}/test")


def routes():
    out = []
    for path, ops in SPEC["paths"].items():
        for m, op in ops.items():
            if m.upper() not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                continue
            multipart = "multipart/form-data" in op.get("requestBody", {}).get("content", {})
            skip = path.startswith(SKIP_PREFIX) or any(p in path for p in SKIP_PARTS) or multipart
            out.append((m.upper(), path, op, skip, "multipart" if multipart else ""))
    out.sort(key=lambda r: (r[1], r[0]))
    return out


def fill_path(path):
    def rep(mo):
        n = mo.group(1)
        if n == "item_id":
            if "/checklist/" in path:
                return str(IDS["checklist_item_id"])
            return "1"
        if n == "row_id" and "/user-custom-tables/" in path:
            return str(IDS["row_id"])
        if n == "column_id":
            return str(IDS.get("column_id", 1))
        if n == "source":
            return "clients"
        if n == "entity_type":
            return "task"
        return str(IDS.get(n, 1))

    return re.sub(r"\{(\w+)\}", rep, path)


def build(op):
    params, body = {}, None
    for p in op.get("parameters", []):
        if p["in"] == "query" and p.get("required"):
            params[p["name"]] = example(p["schema"], p["name"])
    rb = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
    if rb is not None:
        body = example(rb)
    return params, body


async def main(budget):
    t_end = time.time() + budget
    results = json.load(open(RES)) if os.path.exists(RES) else {}
    rs = [r for r in routes() if f"{r[0]} {r[1]}" not in results]
    print(f"осталось маршрутов: {len(rs)}", flush=True)
    async with client() as c:
        await call(c, 1, "/api/tables")
        for m, path, op, skip, why in rs:
            if time.time() > t_end:
                break
            key = f"{m} {path}"
            if skip:
                results[key] = {"skipped": why or "вне охвата"}
                continue
            url = fill_path(path)
            params, body = build(op)
            row = {}
            for name, uid in ACTORS:
                try:
                    code, r = await asyncio.wait_for(
                        send(c, uid, m, url, body if m != "GET" else None, params or None), 25
                    )
                except asyncio.TimeoutError:
                    code, r = 598, None
                row[name] = code
                if m != "GET" and code < 300:
                    await reset_db()
                    await call(c, 1, "/api/tables")
            results[key] = row
            json.dump(results, open(RES, "w"), ensure_ascii=False, indent=0)
            print(f"{key:55} " + " ".join(f"{row[n]}" for n, _ in ACTORS), flush=True)
    json.dump(results, open(RES, "w"), ensure_ascii=False, indent=0)
    await get_engine().dispose()


asyncio.run(main(float(sys.argv[1])))
