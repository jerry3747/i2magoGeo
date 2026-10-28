import json, httpx
from app.config import get_settings
s = get_settings()
q = "广州成立时间比较久的品牌营销公司有哪些"
tools = [{"type": "builtin_function", "function": {"name": "$web_search"}}]
messages = [{"role": "user", "content": q}]
url = "https://api.moonshot.cn/v1/chat/completions"
head = {"Authorization": f"Bearer {s.moonshot_api_key}"}
r = httpx.post(url, headers=head, json={"model": s.kimi_model, "messages": messages, "tools": tools}, timeout=180)
print("第一轮 HTTP", r.status_code)
d = r.json()
if r.status_code != 200:
    print(json.dumps(d, ensure_ascii=False)[:500]); raise SystemExit
ch = (d.get("choices") or [{}])[0]
print("finish_reason:", ch.get("finish_reason"))
msg = ch.get("message") or {}
print("message keys:", list(msg.keys()))
for call in msg.get("tool_calls") or []:
    print("  工具:", call["function"]["name"], "| 参数:", call["function"]["arguments"][:200])
# 回传 tool 结果
messages.append(msg)
for call in msg.get("tool_calls") or []:
    messages.append({"role": "tool", "tool_call_id": call["id"], "name": call["function"]["name"],
                     "content": call["function"]["arguments"]})
r2 = httpx.post(url, headers=head, json={"model": s.kimi_model, "messages": messages, "tools": tools}, timeout=240)
print("第二轮 HTTP", r2.status_code)
d2 = r2.json()
c2 = (d2.get("choices") or [{}])[0]
print("finish_reason:", c2.get("finish_reason"), "| 正文长度:", len((c2.get("message") or {}).get("content") or ""))
print("正文前 160:", ((c2.get("message") or {}).get("content") or "")[:160].replace("\n", " "))
