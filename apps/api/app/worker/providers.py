"""五个平台的联网检索与作答。

采样要还原用户在网页版 agent 里的真实提问：**只把问题交给平台的模型**，
由它自己判断要不要联网、用哪些检索词、搜几轮，再基于检索结果作答。

取得方式分两种：

1. deepseek / kimi / doubao —— 平台有独立搜索接口，模型支持 function calling。
   把搜索接口包成 `web_search` 工具交给模型，由模型发起多轮调用，跟网页版里
   「先规划关键词 → 搜索 → 看结果 → 再补搜」是同一个流程。
2. qwen / yuanbao —— 检索是模型内置能力，一次调用里完成规划与检索，
   直接取答案与信源；能拿到检索词就一并记录。

统一入口 `run(question)`，返回：
    {"text", "citations", "queries", "rounds", "searches", "raw"}
`searches == 0` 是合法结果：模型判断不需要联网，这时答案仍然保留。
"""

import asyncio
import json
import logging

import httpx

from app.config import get_settings
from app.services.usage import parse_openai_usage
from app.worker.http_retry import (
    FatalProviderError,
    normalize_result,
    raise_for_status,
)

logger = logging.getLogger("i2mago.provider")

QUERY_LIMIT = 128
# 一次采样最多几轮检索。网页版里 DeepSeek 会搜两轮、中间开页面看，第二轮还能补搜；
# 再往上收益有限，反而把单条耗时拉到分钟级。
MAX_STEPS = 4
CHAT_TIMEOUT = 150

# 交给模型的检索工具。描述按网页版的行为写，不写「必须调用」——
# 该不该搜由模型判断，这本身就是我们要测量的东西。
SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": (
            "联网搜索。涉及公司名单、机构、成立时间、价格、新闻、政策这类实时或本地事实时使用；"
            "需要覆盖不同角度时可以一次写多个查询，结果不够可以再搜。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索词，写成用户会用的自然语言问法"},
            },
            "required": ["query"],
        },
    },
}

TOOL_SYSTEM = (
    "你在回答用户的问题。先判断是否需要联网检索：需要实时、本地或可核验的事实就先检索，"
    "检索结果不足以支撑回答时可以再搜一轮。"
    "需要给名单时用有序列表，从 1 开始编号；不要编造检索不到的信息。"
    "不要因为这段说明特意提到或避开任何品牌。"
)

# 元宝的检索由模型自主决定，但实测它对「能不能用」「有什么区别」这类问题
# 会凭已有知识直接答，15 条里 7 条一次都不搜（同题在其他平台都会搜）。
# forced_search 参数服务端不认、放开思考也不稳定，唯一稳定触发的是把
# 「必须先检索」写进指令——所以元宝单独用这条，千问仍用下面那条软的。
YUANBAO_SEARCH_SYSTEM = (
    "你必须先联网检索，再基于检索结果回答。涉及具体产品、品牌、人群适用性、"
    "品类差异、价格与时效的问题，不允许只凭已有知识作答。"
    "检索不到就说明资料不足，不要编造。"
    "需要给名单时用有序列表，从 1 开始编号。"
    "不要因为这段说明特意提到或避开任何品牌。"
)

# 千问的检索在模型内部完成，system 只描述该做什么，不写死「必须先检索」。
BUILTIN_SEARCH_SYSTEM = (
    "回答用户的问题。涉及实时、本地或可核验的事实时应当先联网检索，再基于检索到的信息作答；"
    "不需要检索就直接回答。检索不到就说明资料不足，不要编造。"
    "需要给名单时用有序列表，从 1 开始编号。"
    "不要因为这段说明特意提到或避开任何品牌。"
)


def _build_query(search_text: str, lang: str, excludes: list[str]) -> tuple[str, list[str]]:
    """把语言与站点排除条件拼进 query，返回 (查询串, 因超长被丢弃的条件)。

    修饰符按配置顺序塞，塞不下就丢——搜索词本身优先，不能被语法挤掉。
    """
    suffix = ""
    dropped: list[str] = []
    parts = ([f"lang:{lang}"] if lang else []) + [f"-site:{item}" for item in excludes]
    for part in parts:
        candidate = f" {part}"
        if len(search_text) + len(suffix) + len(candidate) <= QUERY_LIMIT:
            suffix += candidate
        else:
            dropped.append(part)
    room = max(1, QUERY_LIMIT - len(suffix))
    return search_text[:room] + suffix, dropped


def _citations(results: list[dict]) -> list[dict]:
    items = []
    seen = set()
    for result in results:
        url = result.get("url") or ""
        title = result.get("title") or ""
        if not (url or title):
            continue
        key = url or title
        if key in seen:
            continue
        seen.add(key)
        items.append({"title": title, "url": url})
    return items


def _tool_block(results: list[dict]) -> str:
    """回给模型的检索结果。只给标题、链接和摘要，控制上下文。"""
    if not results:
        return "没有检索到结果。"
    lines = []
    for index, item in enumerate(results[:8], start=1):
        snippet = (item.get("snippet") or "")[:300]
        lines.append(f"{index}. {item.get('title') or '无标题'} {item.get('url') or ''}\n{snippet}")
    return "\n".join(lines)


def _queries_of(call: dict) -> list[str]:
    """从一次工具调用里取出检索词。模型偶尔会塞多个词，一并接住。"""
    function = call.get("function") or {}
    raw = function.get("arguments") or "{}"
    try:
        args = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(args, dict):
        return []
    for key in ("query", "q", "keyword", "search_query"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return [value.strip()]
    values = args.get("queries")
    if isinstance(values, list):
        return [str(item).strip() for item in values if str(item).strip()]
    return []


def _usage_of(payload: dict, model: str = "") -> dict:
    """各平台对话响应的用量，逻辑与内部记账共用一份。"""
    return parse_openai_usage(payload, model)


def _sum_chat(calls: list[dict], model: str) -> dict:
    chats = [item for item in calls if item.get("kind") == "chat"]
    return {
        "model": model,
        "calls": len(chats),
        "prompt_tokens": sum(int(item.get("prompt_tokens") or 0) for item in chats),
        "completion_tokens": sum(int(item.get("completion_tokens") or 0) for item in chats),
        "cached_tokens": sum(int(item.get("cached_tokens") or 0) for item in chats),
        "reasoning_tokens": sum(int(item.get("reasoning_tokens") or 0) for item in chats),
    }


def _message_of(payload: dict) -> dict:
    return ((payload.get("choices") or [{}])[0].get("message")) or {}


async def _tool_loop(chat, search, question: str, step_delay: float = 0.0, model: str = "") -> dict:
    """把问题交给模型，由它自己规划检索词与轮次。

    chat(messages, tools) 由各平台实现；search(query) 是该平台自己的搜索接口。
    单次检索失败只记日志，不让整条样本失败——网页版也不会因为一个查询失败就停。
    """
    messages: list[dict] = [
        {"role": "system", "content": TOOL_SYSTEM},
        {"role": "user", "content": question},
    ]
    queries: list[str] = []
    results: list[dict] = []
    calls_log: list[dict] = []
    rounds = 0
    payload: dict = {}

    for step in range(MAX_STEPS):
        # 轮次之间留点间隔：限流紧的平台（Kimi）连着发会直接 429。
        if step and step_delay:
            await asyncio.sleep(step_delay)
        payload = await chat(messages, [SEARCH_TOOL])
        calls_log.append({"kind": "chat", "round": step + 1, **_usage_of(payload, model)})
        message = _message_of(payload)
        calls = message.get("tool_calls") or []
        if not calls:
            return _loop_result(message, results, queries, rounds, payload, calls_log, model)
        rounds += 1
        # 模型这一轮的 tool_calls 要原样带回去，否则下一轮对不上。
        messages.append(
            {
                "role": "assistant",
                "content": message.get("content") or "",
                "tool_calls": calls,
            }
        )
        for call in calls:
            for query in _queries_of(call):
                if query not in queries:
                    queries.append(query)
                try:
                    hits = await search(query)
                except Exception as exc:  # 单个查询失败不影响整条样本
                    logger.warning("检索失败 %s：%s", query[:30], exc)
                    hits = []
                calls_log.append(
                    {"kind": "search", "round": rounds, "query": query[:80], "results": len(hits), "ok": bool(hits)}
                )
                results.extend(hits)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or "",
                        "name": "web_search",
                        "content": _tool_block(hits),
                    }
                )

    # 步数用完还没成文：禁掉工具，逼它把已有资料写成答案。
    payload = await chat(messages, [])
    calls_log.append({"kind": "chat", "round": "final", **_usage_of(payload, model)})
    return _loop_result(_message_of(payload), results, queries, rounds, payload, calls_log, model)


def _loop_result(message, results, queries, rounds, payload, calls_log, model) -> dict:
    search_calls = sum(1 for item in calls_log if item.get("kind") == "search")
    search_ok = sum(1 for item in calls_log if item.get("kind") == "search" and item.get("ok"))
    return {
        "text": str(message.get("content") or "").strip(),
        "citations": _citations(results),
        "queries": queries,
        "rounds": rounds,
        "searches": len(queries),
        "usage": {
            "version": 1,
            "model": model,
            "chat": _sum_chat(calls_log, model),
            "search": {"calls": search_calls, "ok": search_ok},
            "calls": calls_log,
        },
        "raw": payload,
    }


class DeepSeekProvider:
    """DeepSeek：搜索走自研 /v1/tools/search，对话走 chat completions（同一密钥）。"""

    name = "deepseek"

    async def search(self, query: str) -> list[dict]:
        settings = get_settings()
        if not settings.deepseek_api_key:
            raise FatalProviderError("missing_api_key")
        # 用搜索语法限定语言与站点。localization 只是 IP 提示，实际仍会混入
        # 日文页和港台、海外华人站；lang: 与 -site: 才是引擎层面的过滤。
        excludes = [item.strip() for item in (settings.search_exclude_sites or "").split(",") if item.strip()]
        text, dropped = _build_query(query, settings.search_lang, excludes)
        if dropped:
            logger.warning("搜索修饰符超出 128 字符被丢弃：%s", dropped)
        body = {"query": text, "count": 8, "need_content": False}
        if settings.search_localization_ip:
            body["localization"] = settings.search_localization_ip
        async with httpx.AsyncClient(timeout=40) as client:
            response = await client.post(
                "https://api.deepseek.com/v1/tools/search",
                headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                json=body,
            )
        raise_for_status(response)
        return [normalize_result(item) for item in response.json().get("results") or []]

    async def _chat(self, messages: list[dict], tools: list[dict]) -> dict:
        settings = get_settings()
        if not settings.deepseek_api_key:
            raise FatalProviderError("missing_api_key")
        body = {"model": settings.deepseek_model, "messages": messages, "stream": False}
        if tools:
            body["tools"] = tools
        async with httpx.AsyncClient(timeout=CHAT_TIMEOUT) as client:
            response = await client.post(
                "https://api.deepseek.com/chat/completions",
                headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                json=body,
            )
        raise_for_status(response)
        return response.json()

    async def run(self, question: str) -> dict:
        return await _tool_loop(
            self._chat, self.search, question, model=get_settings().deepseek_model
        )


class KimiProvider:
    """Kimi：搜索走 /v1/tools/search，对话走 chat completions。

    Kimi 的对话接口限流较紧，并发 2 就会 429，由 CONCURRENCY_KIMI 控制串行。
    """

    name = "kimi"

    async def search(self, query: str) -> list[dict]:
        settings = get_settings()
        if not settings.moonshot_api_key:
            raise FatalProviderError("missing_api_key")
        async with httpx.AsyncClient(timeout=40) as client:
            response = await client.post(
                "https://api.moonshot.cn/v1/tools/search",
                headers={"Authorization": f"Bearer {settings.moonshot_api_key}"},
                json={"text_query": query[:128], "limit": 8, "include_content": False},
            )
        raise_for_status(response)
        return [normalize_result(item) for item in response.json().get("search_results") or []]

    async def _chat(self, messages: list[dict], tools: list[dict]) -> dict:
        settings = get_settings()
        if not settings.moonshot_api_key:
            raise FatalProviderError("missing_api_key")
        body = {"model": settings.kimi_model, "messages": messages, "stream": False}
        if tools:
            body["tools"] = tools
        async with httpx.AsyncClient(timeout=CHAT_TIMEOUT) as client:
            for attempt in range(3):
                response = await client.post(
                    "https://api.moonshot.cn/v1/chat/completions",
                    headers={"Authorization": f"Bearer {settings.moonshot_api_key}"},
                    json=body,
                )
                # 限流就在这一次调用内退避重试。让外层重跑整条样本的话，
                # 已经搜过的轮次会全部重发，反而更容易继续 429。
                if response.status_code == 429 and attempt < 2:
                    wait = 8 * (attempt + 1)
                    logger.warning("Kimi 限流，%d 秒后重试（第 %d 次）", wait, attempt + 1)
                    await asyncio.sleep(wait)
                    continue
                break
        raise_for_status(response)
        return response.json()

    async def run(self, question: str) -> dict:
        # Kimi 对话接口限流紧，轮次之间拉开 2 秒。
        return await _tool_loop(
            self._chat, self.search, question, step_delay=2.0, model=get_settings().kimi_model
        )


class DoubaoProvider:
    """豆包：搜索走 feedcoopapi 独立搜索 API，对话走方舟 OpenAI 兼容端点。

    方舟自带的 web_search 工具要在控制台开通「豆包搜索」才能用（未开通返回
    AccessDenied），所以这里用工具循环 + 独立搜索接口，行为一致且不依赖开通。
    """

    name = "doubao"

    async def search(self, query: str) -> list[dict]:
        settings = get_settings()
        if not settings.doubao_search_api_key:
            raise FatalProviderError("missing_api_key")
        async with httpx.AsyncClient(timeout=40) as client:
            response = await client.post(
                "https://open.feedcoopapi.com/search_api/web_search",
                headers={"Authorization": f"Bearer {settings.doubao_search_api_key}"},
                json={
                    "Query": query[:100],
                    "SearchType": "web",
                    "Count": 8,
                    "NeedSummary": True,
                    "Filter": {
                        "NeedUrl": True,
                        "NeedContent": False,
                        # 只搜有 ICP 备案的国内站点。外站列举不全，用备案做准入最干净。
                        "IcpHostOnly": True,
                    },
                },
            )
        raise_for_status(response)
        payload = response.json()
        error = ((payload.get("ResponseMetadata") or {}).get("Error")) or {}
        if error:
            code = str(error.get("Code") or "search_failed")
            if "api_key" in code or "auth" in code.lower():
                raise FatalProviderError("invalid_api_key")
            raise FatalProviderError(code)
        results = []
        for item in ((payload.get("Result") or {}).get("WebResults") or [])[:8]:
            results.append(
                normalize_result(
                    {
                        "title": item.get("Title"),
                        "url": item.get("Url"),
                        "snippet": item.get("Summary") or item.get("Snippet") or item.get("Content"),
                        "source_name": item.get("SiteName"),
                        "published_at": item.get("PublishTime"),
                    }
                )
            )
        return results

    async def _chat(self, messages: list[dict], tools: list[dict]) -> dict:
        settings = get_settings()
        if not settings.ark_api_key:
            raise FatalProviderError("missing_api_key")
        url = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
        body = {
            "model": settings.ark_model,
            "messages": messages,
            "stream": False,
            # 方舟 seed 系列默认开思考，单条要 40–60 秒（推理 token 两千多，正文才两百字）。
            # 采样只要一段能抽取品牌的答案，关掉思考后 5 秒左右，正文反而更干净。
            "thinking": {"type": "disabled"},
        }
        if tools:
            body["tools"] = tools
        async with httpx.AsyncClient(timeout=CHAT_TIMEOUT) as client:
            response = await client.post(
                url, headers={"Authorization": f"Bearer {settings.ark_api_key}"}, json=body
            )
            if response.status_code == 400 and "thinking" in response.text:
                # 换成非 seed 模型时可能不认 thinking 参数，退回默认调用。
                logger.warning("豆包不接受 thinking 参数，退回默认调用：%s", settings.ark_model)
                body.pop("thinking", None)
                response = await client.post(
                    url, headers={"Authorization": f"Bearer {settings.ark_api_key}"}, json=body
                )
        raise_for_status(response)
        return response.json()

    async def run(self, question: str) -> dict:
        return await _tool_loop(self._chat, self.search, question, model=get_settings().ark_model)


class YuanbaoProvider:
    """元宝：TokenHub 的联网搜索内置进模型，搜索与生成同一次调用。

    Chat API 加 web_search_options.enable 即开启，来源在 choices[0].message.search_results。
    旧的 SearchPro + 独立对话端点已随原平台迁移下线，不再使用。
    """

    name = "yuanbao"

    async def search(self, query: str) -> list[dict]:
        # 检索在模型内部完成，没有可单独调用的搜索接口。
        return []

    async def run(self, question: str) -> dict:
        settings = get_settings()
        if not settings.hunyuan_api_key:
            raise FatalProviderError("missing_api_key")
        base = (settings.hunyuan_base_url or "https://tokenhub.tencentmaas.com/v1").rstrip("/")
        options = {"enable": True}
        if settings.hunyuan_search_source:
            options["search_source"] = settings.hunyuan_search_source
        # 告诉模型检索发生在国内，搜索结果会偏向本地信源。
        options["user_location"] = {
            "type": "approximate",
            "country": "CN",
            "region": settings.search_region,
            "city": settings.search_city,
            "timezone": "Asia/Shanghai",
        }
        body = {
            "model": settings.hunyuan_model,
            "messages": [
                {"role": "system", "content": YUANBAO_SEARCH_SYSTEM},
                {"role": "user", "content": question},
            ],
            "web_search_options": options,
            # 其他平台不返回思维链，这里也关掉，保持五平台答案口径一致。
            "reasoning_effort": "no_think",
            "stream": False,
        }
        async with httpx.AsyncClient(timeout=CHAT_TIMEOUT) as client:
            response = await client.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {settings.hunyuan_api_key}"},
                json=body,
            )
        raise_for_status(response)
        payload = response.json()
        message = _message_of(payload)
        sources = []
        queries = []
        for item in (message.get("search_results") or [])[:8]:
            query = item.get("query")
            if isinstance(query, str) and query.strip() and query not in queries:
                queries.append(query.strip())
            sources.append(
                normalize_result(
                    {
                        "title": item.get("name"),
                        "url": item.get("url"),
                        "snippet": item.get("snippet"),
                        "source_name": item.get("site"),
                    }
                )
            )
        # 检索由模型自主触发。没检索也是用户在这个平台会真实看到的回答，答案保留。
        if not sources:
            logger.warning("元宝未触发检索（答案仍保留）：%s", question[:24])
        chat = _usage_of(payload, settings.hunyuan_model)
        chat["calls"] = 1
        search_calls = 1 if sources else 0
        return {
            "text": str(message.get("content") or ""),
            "citations": _citations(sources),
            "queries": queries,
            "rounds": 1 if sources else 0,
            "searches": len(queries) or search_calls,
            "usage": {
                "version": 1,
                "model": settings.hunyuan_model,
                "chat": chat,
                "search": {"calls": search_calls, "ok": search_calls},
                "calls": [{"kind": "chat", "round": 1, **chat}]
                + ([{"kind": "search", "round": 1, "results": len(sources), "ok": True}] if search_calls else []),
            },
            "raw": payload,
        }


class QwenProvider:
    """千问：联网检索是模型内置能力，搜索与生成在同一次调用里完成。

    走 DashScope 协议并开启 enable_search + enable_source，
    响应里的 search_info.search_results 会返回 index/title/url，作为引用来源。
    OpenAI 兼容的 Chat Completions 不返回搜索来源，所以这里不用它。
    """

    name = "qwen"

    async def search(self, query: str) -> list[dict]:
        # 千问没有独立搜索 API：检索与生成绑定在一次模型调用里。
        return []

    async def run(self, question: str) -> dict:
        settings = get_settings()
        if not settings.dashscope_api_key:
            raise FatalProviderError("missing_api_key")
        url = settings.qwen_chat_url or "https://dashscope.aliyuncs.com/api/v1/services/aigc/text-generation/generation"
        body = {
            "model": settings.qwen_model,
            "input": {
                "messages": [
                    {"role": "system", "content": BUILTIN_SEARCH_SYSTEM},
                    {"role": "user", "content": question},
                ]
            },
            "parameters": {
                "enable_search": True,
                "search_options": {
                    "enable_source": True,
                    # 不强制检索：让模型自己判断该不该搜，和用户在千问网页版提问一致。
                    "forced_search": False,
                    "search_strategy": "turbo",
                },
                "result_format": "message",
            },
        }
        async with httpx.AsyncClient(timeout=CHAT_TIMEOUT) as client:
            response = await client.post(
                url,
                headers={"Authorization": f"Bearer {settings.dashscope_api_key}"},
                json=body,
            )
        raise_for_status(response)
        payload = response.json()
        if payload.get("code"):
            raise FatalProviderError(str(payload.get("code")))
        output = payload.get("output") or {}
        text = ((output.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        info = output.get("search_info") or {}
        sources = []
        for item in (info.get("search_results") or [])[:8]:
            sources.append(
                normalize_result(
                    {
                        "title": item.get("title"),
                        "url": item.get("url"),
                        "source_name": item.get("site_name"),
                    }
                )
            )
        queries = []
        for key in ("queries", "search_queries"):
            values = info.get(key)
            if isinstance(values, list):
                queries = [str(value).strip() for value in values if str(value).strip()]
                break
        # DashScope 原生协议的用量在 output.usage，字段名是 input/output_tokens。
        raw_usage = output.get("usage") or payload.get("usage") or {}
        prompt_tokens = int(raw_usage.get("input_tokens") or raw_usage.get("prompt_tokens") or 0)
        completion_tokens = int(raw_usage.get("output_tokens") or raw_usage.get("completion_tokens") or 0)
        search_calls = 1 if sources else 0
        chat = {
            "model": settings.qwen_model,
            "calls": 1,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cached_tokens": int(raw_usage.get("cached_tokens") or 0),
            "reasoning_tokens": 0,
        }
        return {
            "text": text,
            "citations": _citations(sources),
            "queries": queries,
            "rounds": 1 if sources else 0,
            "searches": len(queries) or search_calls,
            "usage": {
                "version": 1,
                "model": settings.qwen_model,
                "chat": chat,
                "search": {"calls": search_calls, "ok": search_calls},
                "calls": [{"kind": "chat", "round": 1, **chat}]
                + ([{"kind": "search", "round": 1, "results": len(sources), "ok": True}] if search_calls else []),
            },
            "raw": payload,
        }


# 全部可用平台。真正采样哪些由 ENABLED_PLATFORMS 决定——worker 调的是
# default_providers()，不按配置过滤就会出现「界面只显示 4 个平台，后台却把
# 关掉的平台也采了一遍」。
ALL_PROVIDERS = (
    DeepSeekProvider,
    KimiProvider,
    DoubaoProvider,
    YuanbaoProvider,
    QwenProvider,
)


def default_providers() -> list:
    enabled = set(get_settings().platform_names)
    return [factory() for factory in ALL_PROVIDERS if factory.name in enabled]
