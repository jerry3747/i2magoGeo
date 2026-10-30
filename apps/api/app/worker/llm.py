"""内部推理只走 DeepSeek 对话接口，不代替各平台采样。

内部模型只用于意图复核、认知提取、问题设计和统计抽取。
"""

import json
import logging
import re

import httpx

from app.config import get_settings
from app.worker.http_retry import FatalProviderError, raise_for_status

logger = logging.getLogger("i2mago.llm")


def load_query_prompt() -> str:
    text = get_settings().prompt_path.read_text(encoding="utf-8")
    marker = text.find("# 角色")
    return text[marker:] if marker >= 0 else text


def load_brand_query_prompt() -> str:
    text = get_settings().brand_prompt_path.read_text(encoding="utf-8")
    marker = text.find("# 角色")
    return text[marker:] if marker >= 0 else text


def load_report_insight_prompt() -> str:
    text = get_settings().report_insight_path.read_text(encoding="utf-8")
    marker = text.find("# 角色")
    return text[marker:] if marker >= 0 else text


def load_content_plan_prompt() -> str:
    text = get_settings().content_plan_path.read_text(encoding="utf-8")
    marker = text.find("# 角色")
    return text[marker:] if marker >= 0 else text



def _parse_json(content: str) -> dict:
    raw = (content or "").strip()
    fenced = re.search(r"\{.*\}", raw, re.DOTALL)
    if not fenced:
        raise FatalProviderError("invalid_json")
    return json.loads(fenced.group(0))


def _record_usage(payload: dict, model: str) -> None:
    """内部推理也要记账。

    一条任务里认知、出题、抽取、洞察至少 5 次调用，抽取一次还能吞上百条答案，
    不记这部分成本会少算一半以上。记账失败绝不能影响主流程。
    """
    try:
        from app.db import SessionLocal
        from app.services import usage as usage_service

        if not usage_service.collector.get():
            return
        task_id = usage_service.current_task.get()
        if not task_id:
            return
        parsed = usage_service.parse_openai_usage(payload, model)
        if not (parsed["prompt_tokens"] or parsed["completion_tokens"]):
            return
        db = SessionLocal()
        try:
            usage_service.record(
                db,
                provider="internal",
                usage=usage_service.single_chat_usage(model, parsed),
                role=usage_service.current_role.get(),
                task_id=task_id,
            )
            db.commit()
        finally:
            db.close()
    except Exception:  # 记账永远不能打断业务
        logger.warning("内部模型用量记账失败", exc_info=True)


async def deepseek_json(system: str, user: str) -> dict:
    settings = get_settings()
    if not settings.deepseek_api_key:
        return {"unavailable": True}
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            "https://api.deepseek.com/chat/completions",
            headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
            json={
                "model": settings.deepseek_model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "stream": False,
            },
        )
    raise_for_status(response)
    payload = response.json()
    _record_usage(payload, settings.deepseek_model)
    content = ((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    try:
        return _parse_json(content)
    except json.JSONDecodeError as exc:
        raise FatalProviderError("invalid_json") from exc


INTENT_SYSTEM = (
    "你只输出 JSON。字段 suggested_type 只能是 brand 或 category；"
    "conflict 为布尔值，只有当规则初判明显错误时才为 true；reason 为一句中文。"
    "不要编造资质。规则初判为 brand 表示用户输入的是官网链接，为 category 表示用户输入的是名称。"
)
