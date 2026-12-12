import asyncio
import os
import pickle
import re
import sys
import tempfile

import asyncpg

results, heavy = pickle.load(open(os.path.join(tempfile.gettempdir(), "perf_results.pkl"), "rb"))
want = sys.argv[1:]
KEEP = re.compile(
    r"(Seq Scan|Index|Bitmap|Sort|Hash|Aggregate|Nested Loop|Merge|Limit|Gather|WindowAgg|Subquery|Execution Time|Planning Time|Rows Removed|Sort Method|Buffers|Heap Fetches)"
)


async def main():
    conn = await asyncpg.connect(
        os.environ.get("PERF_DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5432/spisok_perf").replace(
            "+asyncpg", ""
        )
    )
    for name in want:
        for stmt, params, d in heavy.get(name, []):
            if d * 1000 < 60:
                continue
            print(f"\n===== {name} | {d * 1000:.0f} мс | {re.sub(chr(10), ' ', stmt)[:230]}")
            try:
                async with conn.transaction():
                    rows = await conn.fetch("EXPLAIN (ANALYZE, BUFFERS) " + stmt, *params)
                lines = [r[0] for r in rows]
                keep = [l for l in lines if KEEP.search(l)]
                for l in keep[:22]:
                    print("  ", l[:170])
                if len(keep) > 22:
                    print(f"   ... ещё {len(keep) - 22} строк плана")
            except Exception as e:
                print("   (EXPLAIN не удалось:", str(e)[:150], ")")
    await conn.close()


asyncio.run(main())
