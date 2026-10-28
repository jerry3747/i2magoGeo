import json, httpx
from app.config import get_settings
s = get_settings()
body = {
    "model": s.ark_model,
    "input": [{"role": "user", "content": [{"type": "input_text", "text": "广州成立时间比较久的品牌营销公司有哪些"}]}],
    "tools": [{"type": "web_search", "sources": ["doubao"], "max_keyword": 5}],
    "stream": False,
}
r = httpx.post("https://ark.cn-beijing.volces.com/api/v3/responses",
               headers={"Authorization": f"Bearer {s.ark_api_key}"}, json=body, timeout=180)
print("HTTP", r.status_code)
data = r.json()
if r.status_code != 200:
    print(json.dumps(data, ensure_ascii=False)[:600]); raise SystemExit
print("顶层字段:", list(data.keys()))
for item in (data.get("output") or []):
    t = item.get("type")
    print(" item:", t, "|", list(item.keys()))
    if t in ("web_search_call", "function_call"):
        print("   ", json.dumps(item, ensure_ascii=False)[:500])
out = data.get("output_text") or ""
print("正文长度:", len(out))
print("正文前 200:", out[:200].replace("\n", " "))
json.dump(data, open(".probe_doubao.json", "w", encoding="utf-8"), ensure_ascii=False)
