import asyncio
import cProfile
import io
import pstats

from common import *


async def main():
    async with client() as c:
        await call(c, 1, "/api/tables")
        await call(c, 1, "/api/tables/deals/report?group_by=client_name")
        pr = cProfile.Profile()
        pr.enable()
        r, w, q = await call(c, 1, "/api/tables/deals/report?group_by=client_name")
        pr.disable()
        d = r.json()
        print(
            "HTTP",
            r.status_code,
            "wall мс",
            round(w * 1000),
            "групп в ответе:",
            len(d.get("groups", [])),
            "truncated:",
            d.get("truncated"),
            "SQL мс:",
            round(sum(x[2] for x in q) * 1000),
        )
        s = io.StringIO()
        pstats.Stats(pr, stream=s).sort_stats("tottime").print_stats(10)
        print("\n".join(l[:150] for l in s.getvalue().splitlines() if l.strip())[:3200])


asyncio.run(main())
