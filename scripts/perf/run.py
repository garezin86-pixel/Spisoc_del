import asyncio
import json
import pickle
import urllib.parse as up

from common import *


def J(x):
    return up.quote(json.dumps(x, ensure_ascii=False))


T = "/api/tasks/filter"
S = [
    # (имя, uid, путь)
    ("tasks admin user-mode p1", 1, f"{T}?filter_user_group=user&page=1&size=20"),
    ("tasks plain user p1", 5, f"{T}?filter_user_group=user&page=1&size=20"),
    ("tasks plain user group-mode", 5, f"{T}?filter_user_group=group&page=1&size=20"),
    ("tasks admin no filter size50", 1, f"{T}?page=1&size=50"),
    ("tasks admin free", 1, f"{T}?filter_user_group=free&page=1&size=20"),
    ("tasks admin author", 1, f"{T}?filter_user_group=author&page=1&size=20"),
    ("tasks search 'Задача 1234'", 1, f"{T}?search={up.quote('Задача 1234')}&page=1&size=20"),
    ("tasks search plain user", 5, f"{T}?search={up.quote('Описание')}&page=1&size=20"),
    ("tasks status+priority", 1, f"{T}?status=todo&priority=high&page=1&size=20"),
    ("tasks tag", 1, f"{T}?tag_ids=3&page=1&size=20"),
    ("tasks deep page 500", 1, f"{T}?page=500&size=20"),
    ("tasks overdue", 1, f"{T}?overdue=true&page=1&size=20"),
    ("tasks trash", 1, "/api/tasks/trash?page=1&size=20"),
    ("user stats", 1, "/api/users/5/stats"),
    ("clients list p1", 1, "/api/clients?page=1&size=50"),
    ("clients status-counts", 1, "/api/clients/status-counts"),
    ("deals list p1", 1, "/api/deals?page=1&size=50"),
    ("T clients rows default", 1, "/api/tables/clients/rows?page=1&size=50"),
    (
        "T clients rows sort owner_name",
        1,
        f"/api/tables/clients/rows?sort={J([{'field': 'owner_name', 'direction': 'asc'}])}&size=50",
    ),
    (
        "T clients rows sort last_interaction",
        1,
        f"/api/tables/clients/rows?sort={J([{'field': 'last_interaction_at', 'direction': 'desc'}])}&size=50",
    ),
    (
        "T clients rows filter name contains",
        1,
        f"/api/tables/clients/rows?filters={J([{'field': 'name', 'op': 'contains', 'value': 'Клиент 12'}])}&size=50",
    ),
    ("T clients rows deep page 1500", 1, "/api/tables/clients/rows?page=1500&size=50"),
    ("T clients report by status", 1, "/api/tables/clients/report?group_by=status"),
    ("T clients report by owner_name", 1, "/api/tables/clients/report?group_by=owner_name"),
    ("T deals rows default", 1, "/api/tables/deals/rows?size=50"),
    (
        "T deals rows sort amount",
        1,
        f"/api/tables/deals/rows?sort={J([{'field': 'amount', 'direction': 'desc'}])}&size=50",
    ),
    (
        "T deals rows filter stage_kind=won",
        1,
        f"/api/tables/deals/rows?filters={J([{'field': 'stage_kind', 'op': 'eq', 'value': 'won'}])}&size=50",
    ),
    (
        "T deals rows sort client_name",
        1,
        f"/api/tables/deals/rows?sort={J([{'field': 'client_name', 'direction': 'asc'}])}&size=50",
    ),
    ("T deals report by stage_name", 1, "/api/tables/deals/report?group_by=stage_name"),
    ("T deals report by owner_name", 1, "/api/tables/deals/report?group_by=owner_name"),
    ("T deals report by client_name", 1, "/api/tables/deals/report?group_by=client_name"),
    ("T uct_1 rows default", 1, "/api/tables/uct_1/rows?size=50"),
    (
        "T uct_1 rows sort number col",
        1,
        f"/api/tables/uct_1/rows?sort={J([{'field': 'c2', 'direction': 'desc'}])}&size=50",
    ),
    (
        "T uct_1 rows filter text contains",
        1,
        f"/api/tables/uct_1/rows?filters={J([{'field': 'c1', 'op': 'contains', 'value': 'Строка 77'}])}&size=50",
    ),
    (
        "T uct_1 rows filter select eq",
        1,
        f"/api/tables/uct_1/rows?filters={J([{'field': 'c5', 'op': 'eq', 'value': 'B'}])}&size=50",
    ),
    ("T uct_1 rows deep page 1500", 1, "/api/tables/uct_1/rows?page=1500&size=50"),
    ("T uct_1 report by c5", 1, "/api/tables/uct_1/report?group_by=c5"),
    ("uct rows endpoint p1", 1, "/api/user-custom-tables/1/rows?page=1&size=50"),
    ("uct rows endpoint deep p1500", 1, "/api/user-custom-tables/1/rows?page=1500&size=50"),
    (
        "export clients company(~33k)",
        1,
        f"/api/tables/clients/export?filters={J([{'field': 'client_type', 'op': 'eq', 'value': 'company'}])}",
    ),
    (
        "export deals won (~20k)",
        1,
        f"/api/tables/deals/export?filters={J([{'field': 'stage_kind', 'op': 'eq', 'value': 'won'}])}",
    ),
]


def norm(s):
    return re.sub(r"\$\d+(::\w+( \w+)?)?", "?", re.sub(r"\s+", " ", s))[:400]


async def main():
    results = []
    heavy = {}
    async with client() as c:
        await call(c, 1, "/api/tables")
        for name, uid, path in S:
            r1, wall1, q1 = await call(c, uid, path)  # холодный (первое обращение)
            r, wall, q = await call(c, uid, path)  # тёплый (повтор)
            sql_ms = sum(d for *_, d in q) * 1000
            cnt = collections.Counter(norm(s) for s, _, _ in q)
            n1 = [(k, v) for k, v in cnt.items() if v >= 4]
            results.append(
                dict(
                    name=name,
                    status=r.status_code,
                    cold=wall1 * 1000,
                    wall=wall * 1000,
                    n=len(q),
                    sql_ms=sql_ms,
                    n1=n1,
                    kb=len(r.content) / 1024,
                )
            )
            heavy[name] = [(s, p, d) for s, p, d in sorted(q, key=lambda x: -x[2])[:3]]
    pickle.dump((results, heavy), open(os.path.join(__import__("tempfile").gettempdir(), "perf_results.pkl"), "wb"))
    print(f"{'сценарий':40} {'HTTP':>4} {'1-й мс':>7} {'2-й мс':>7} {'SQL':>4} {'SQL мс':>7} {'КБ':>6}  N+1")
    for x in results:
        flag = "!! " + "; ".join(f"x{v}" for _, v in x["n1"]) if x["n1"] else ""
        print(
            f"{x['name'][:40]:40} {x['status']:>4} {x['cold']:7.0f} {x['wall']:7.0f} {x['n']:4d} {x['sql_ms']:7.0f} {x['kb']:6.0f}  {flag}"
        )


asyncio.run(main())
