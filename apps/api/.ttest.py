import asyncio, time
from app.worker.providers import default_providers

Q = "广州成立时间比较久的品牌营销公司有哪些"

async def one(p):
    t0 = time.time()
    try:
        r = await p.run(Q)
        print(f"\n=== {p.name} | {time.time()-t0:.1f}s | {r['rounds']} 轮 {len(r.get('queries') or [])} 词 {len(r.get('citations') or [])} 源")
        for q in (r.get("queries") or [])[:6]:
            print("   搜:", q)
        print("   答:", (r["text"] or "")[:160].replace("\n", " "))
    except Exception as e:
        print(f"\n=== {p.name} | {time.time()-t0:.1f}s | 失败 {type(e).__name__} {getattr(e,'code','')} {str(e)[:100]}")

async def main():
    for p in default_providers():
        await one(p)

asyncio.run(main())
