"""五个平台的官方联网搜索与对话。搜索和生成是两个独立的 API 调用。

每个 provider 都是同一组动作：
  search(search_text, question) -> list[dict]   先拿带 title/url 的信源
  answer(search_text, question, results) -> dict 再把信源交给 LLM 生成

浏览器不持有这些密钥。小红书点点只提供对话 API、没有独立搜索接口，不接入。
"""

import logging

import httpx

from app.config import get_settings
from app.worker.http_retry import (
    FatalProviderError,
    RetryableProviderError,
    normalize_result,
    raise_for_status,
)

ANSWER_SYSTEM = (
    "只依据用户消息里给出的资料回答。资料不足就说明资料不足。"
    "需要推荐时使用有序列表，并从 1 开始编号。"
    "回答要直接面向问题，不要复述资料编号。"
    "不要因为这段说明特意提到或避开任何品牌。"
)

# 千问的联网搜索与生成是一次调用，没有单独的资料块可给，用这套提示词。
ANSWER_SYSTEM_SEARCH = (
    "先联网检索，再基于检索到的信息回答。检索不到就说明资料不足，不要编造。"
    "需要推荐时使用有序列表，并从 1 开始编号。"
    "回答要直接面向问题。"
    "不要因为这段说明特意提到或避开任何品牌。"
)

# TokenHub 的内置搜索由模型自主决定是否触发，必须把「先检索」写死。
ANSWER_SYSTEM_SEARCH_FORCED = (
    "必须先联网检索，再基于检索到的信息回答。不要依赖你已有的知识作答。"
    "检索不到资料就直说资料不足。"
    "需要推荐时使用有序列表，并从 1 开始编号。"
    "回答要直接面向问题。"
    "不要因为这段说明特意提到或避开任何品牌。"
)

# DeepSeek 的 query 上限 128 字符，搜索语法会原样透传给搜索服务。
logger = logging.getLogger("i2mago.provider")
QUERY_LIMIT = 128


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


def _sources_block(question: str, results: list[dict]) -> str:
    lines = [f"问题：{question}", "", "资料："]
    if not results:
        lines.append("没有检索到资料。")
    for index, item in enumerate(results[:8], start=1):
        snippet = (item.get("snippet") or "")[:400]
        lines.append(f"{index}. {item.get('title') or '无标题'} {item.get('url') or ''}\n{snippet}")
    return "\n".join(lines)


def _citations(results: list[dict]) -> list[dict]:
    items = []
    for result in results:
        if result.get("url") or result.get("title"):
            items.append({"title": result.get("title") or "", "url": result.get("url") or ""})
    return items


def _chat_text(payload: dict) -> str:
    """OpenAI 兼容对话响应的正文。"""
    choices = payload.get("choices") or [{}]
    return str((choices[0].get("message") or {}).get("content") or "")


async def _openai_chat(url: str, key: str, model: str, question: str, results: list[dict], extra: dict | None = None) -> dict:
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": ANSWER_SYSTEM},
            {"role": "user", "content": _sources_block(question, results)},
        ],
        "stream": False,
    }
    if extra:
        body.update(extra)
    async with httpx.AsyncClient(timeout=90) as client:
        response = await client.post(url, headers={"Authorization": f"Bearer {key}"}, json=body)
    raise_for_status(response)
    payload = response.json()
    return {
        "text": _chat_text(payload),
        "citations": _citations(results),
        "request_id": str(payload.get("id") or ""),
        "raw": payload,
    }


class DeepSeekProvider:
    """DeepSeek 自研搜索 + chat completions，同一密钥。"""

    name = "deepseek"

    async def search(self, search_text: str, question: str) -> list[dict]:
        settings = get_settings()
        if not settings.deepseek_api_key:
            raise FatalProviderError("missing_api_key")
        # 用搜索语法限定语言与站点。localization 只是 IP 提示，实际仍会混入
        # 日文页和港台、海外华人站；lang: 与 -site: 才是引擎层面的过滤。
        excludes = [item.strip() for item in (settings.search_exclude_sites or "").split(",") if item.strip()]
        query, dropped = _build_query(search_text, settings.search_lang, excludes)
        if dropped:
            logger.warning("搜索修饰符超出 128 字符被丢弃：%s", dropped)
        body = {
            "query": query,
            "count": 8,
            "need_content": False,
            "ori_question": question[:128] or None,
        }
        # 用国内 IP 做本地化提示，引擎会优先返回中文信源。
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

    async def answer(self, search_text: str, question: str, results: list[dict]) -> dict:
        settings = get_settings()
        if not settings.deepseek_api_key:
            raise FatalProviderError("missing_api_key")
        return await _openai_chat(
            "https://api.deepseek.com/chat/completions",
            settings.deepseek_api_key,
            settings.deepseek_model,
            question,
            results,
        )


class KimiProvider:
    """Kimi 独立搜索 REST + chat completions，同一密钥。

    Kimi 的对话接口限流较紧，并发 2 就会 429，这里单平台串行。
    """

    name = "kimi"

    async def search(self, search_text: str, question: str) -> list[dict]:
        settings = get_settings()
        if not settings.moonshot_api_key:
            raise FatalProviderError("missing_api_key")
        async with httpx.AsyncClient(timeout=40) as client:
            response = await client.post(
                "https://api.moonshot.cn/v1/tools/search",
                headers={"Authorization": f"Bearer {settings.moonshot_api_key}"},
                json={"text_query": search_text[:128], "limit": 8, "include_content": False},
            )
        raise_for_status(response)
        return [normalize_result(item) for item in response.json().get("search_results") or []]

    async def answer(self, search_text: str, question: str, results: list[dict]) -> dict:
        settings = get_settings()
        if not settings.moonshot_api_key:
            raise FatalProviderError("missing_api_key")
        return await _openai_chat(
            "https://api.moonshot.cn/v1/chat/completions",
            settings.moonshot_api_key,
            settings.kimi_model,
            question,
            results,
        )


class DoubaoProvider:
    """豆包搜索独立服务 + 方舟 chat completions。搜索与对话是两个密钥、两次调用。

    搜索走 feedcoopapi 的独立搜索 API，不再用 Responses API 的 web_search 工具，
    避免搜索和生成混在一次调用里。对话用方舟 OpenAI 兼容端点，模型必须已在控制台开通。
    """

    name = "doubao"

    async def search(self, search_text: str, question: str) -> list[dict]:
        settings = get_settings()
        if not settings.doubao_search_api_key:
            raise FatalProviderError("missing_api_key")
        async with httpx.AsyncClient(timeout=40) as client:
            response = await client.post(
                "https://open.feedcoopapi.com/search_api/web_search",
                headers={"Authorization": f"Bearer {settings.doubao_search_api_key}"},
                json={
                    "Query": search_text[:100],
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

    async def answer(self, search_text: str, question: str, results: list[dict]) -> dict:
        settings = get_settings()
        if not settings.ark_api_key:
            raise FatalProviderError("missing_api_key")
        url = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
        # 方舟的 seed 系列默认开思考，单条要 40–60 秒（推理 token 两千多，正文才两百字）。
        # 我们只需要一段能抽取品牌的答案，关掉思考后 5 秒左右，正文反而更干净。
        try:
            return await _openai_chat(
                url,
                settings.ark_api_key,
                settings.ark_model,
                question,
                results,
                {"thinking": {"type": "disabled"}},
            )
        except FatalProviderError as exc:
            # 换过非 seed 模型时可能不认 thinking 参数，退回默认调用，别让整批采样失败。
            if exc.code != "http_400":
                raise
            logger.warning("豆包不接受 thinking 参数，退回默认调用：%s", settings.ark_model)
            return await _openai_chat(
                url, settings.ark_api_key, settings.ark_model, question, results
            )


class YuanbaoProvider:
    """元宝：腾讯云 TokenHub 的联网搜索已内置进模型，搜索与生成同一次调用。

    Chat API 加 web_search_options.enable 即开启，来源在 choices[0].message.search_results。
    旧的 SearchPro + 独立对话端点已随原平台迁移下线，不再使用。
    没有独立搜索端点，search() 恒返回空，来源在 answer() 里一并取回。
    """

    name = "yuanbao"

    async def search(self, search_text: str, question: str) -> list[dict]:
        # 联网搜索已集成进 TokenHub 模型调用，来源随答案一起返回。
        return []

    async def answer(self, search_text: str, question: str, results: list[dict]) -> dict:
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
                {"role": "system", "content": ANSWER_SYSTEM_SEARCH_FORCED},
                {"role": "user", "content": question},
            ],
            "web_search_options": options,
            # 其他平台不返回思维链，这里也关掉，保持五平台答案口径一致。
            "reasoning_effort": "no_think",
            "stream": False,
        }

        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {settings.hunyuan_api_key}"},
                json=body,
            )
        raise_for_status(response)
        payload = response.json()
        message = ((payload.get("choices") or [{}])[0].get("message")) or {}
        sources = []
        for item in (message.get("search_results") or [])[:8]:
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
        # TokenHub 的搜索由模型自主触发。「怎么办」「为什么」这类问题它可能直接
        # 凭已有知识作答、一次都不检索——这也是用户在这个平台会真实看到的回答，
        # 所以答案要保留，不能当失败丢掉。没有信源只记一条日志，供排查问题设计。
        if not sources:
            logger.warning("元宝未触发检索（答案仍保留）：%s", question[:24])
        return {
            "text": str(message.get("content") or ""),
            "citations": _citations(sources),
            "sources": sources,
            "request_id": str(payload.get("id") or ""),
            "raw": payload,
        }


class QwenProvider:
    """千问：联网搜索是模型内置能力，搜索与生成在同一次调用里完成。

    走 DashScope 协议并开启 enable_search + enable_source，
    响应里的 search_info.search_results 会返回 index/title/url，作为引用来源。
    OpenAI 兼容的 Chat Completions 不返回搜索来源，所以这里不用它。
    没有独立的搜索端点，search() 恒返回空，来源在 answer() 里一并取回。
    """

    name = "qwen"
    # 千问联网搜索限 15 RPS（账号维度），留出余量。

    async def search(self, search_text: str, question: str) -> list[dict]:
        # 千问没有独立搜索 API：搜索与生成绑定在一次模型调用里，
        # 来源随答案一起返回，由 answer() 负责填充。
        return []

    async def answer(self, search_text: str, question: str, results: list[dict]) -> dict:
        settings = get_settings()
        if not settings.dashscope_api_key:
            raise FatalProviderError("missing_api_key")
        url = settings.qwen_chat_url or "https://dashscope.aliyuncs.com/api/v1/services/aigc/text-generation/generation"
        body = {
            "model": settings.qwen_model,
            "input": {
                "messages": [
                    {"role": "system", "content": ANSWER_SYSTEM_SEARCH},
                    {"role": "user", "content": question},
                ]
            },
            "parameters": {
                "enable_search": True,
                "search_options": {
                    "enable_source": True,
                    # 不强制检索：让模型自己判断该不该搜，和元宝、以及真实用户
                    # 在 App 里提问时的行为保持一致。强制检索会把「怎么办」这类
                    # 方法类问题也硬拉成检索题，答案口径和别的平台对不上。
                    "forced_search": False,
                    "search_strategy": "turbo",
                },
                "result_format": "message",
            },
        }
        async with httpx.AsyncClient(timeout=120) as client:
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
        sources = []
        for item in ((output.get("search_info") or {}).get("search_results") or [])[:8]:
            sources.append(
                normalize_result(
                    {
                        "title": item.get("title"),
                        "url": item.get("url"),
                        "source_name": item.get("site_name"),
                    }
                )
            )
        return {
            "text": text,
            "citations": _citations(sources),
            "sources": sources,
            "request_id": str(payload.get("request_id") or ""),
            "raw": payload,
        }


def default_providers() -> list:
    """按 .env 的 ENABLED_PLATFORMS 决定启用哪些平台。"""
    enabled = set(get_settings().platform_names)
    all_providers = {
        "deepseek": DeepSeekProvider,
        "kimi": KimiProvider,
        "doubao": DoubaoProvider,
        "yuanbao": YuanbaoProvider,
        "qwen": QwenProvider,
    }
    return [factory() for name, factory in all_providers.items() if name in enabled]

