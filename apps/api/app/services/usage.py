"""用量记录与成本汇总。

`usage_events` 是成本的唯一真相源：谁（provider）、在哪一步（role）、花了多少
（tokens / requests）、折算多少钱。`samples` 与 `tasks` 上的 cost 列只是快照，
对不上时以本表为准。

内部推理（认知、出题、抽取、成报）也走这里，用 ContextVar 传 role——
否则成本会漏掉一半，因为一条任务里内部调用比采样更贵。
"""

import contextvars
import logging

from sqlalchemy import func, select

from app.models import Task, UsageEvent, utcnow
from app.services.pricing import cost_of

logger = logging.getLogger("i2mago.usage")

# 当前任务与当前步骤。pipeline 在每个 step 开头设置，deepseek_json 记账时读取。
current_task: contextvars.ContextVar[str | None] = contextvars.ContextVar("usage_task", default=None)
current_role: contextvars.ContextVar[str] = contextvars.ContextVar("usage_role", default="internal")

# 记账开关：只有 worker 流水线里才需要，脚本/测试默认关掉避免脏数据。
collector: contextvars.ContextVar[bool] = contextvars.ContextVar("usage_collector", default=False)


def parse_openai_usage(payload: dict, model: str = "") -> dict:
    """从 OpenAI 兼容响应里取用量。DeepSeek 用 prompt_cache_hit_tokens，
    其余平台走 prompt_tokens_details.cached_tokens；推理 token 另算。"""
    raw = payload.get("usage") or {}
    details = raw.get("prompt_tokens_details") or {}
    completion = raw.get("completion_tokens_details") or {}
    cached = raw.get("prompt_cache_hit_tokens")
    if cached is None:
        cached = details.get("cached_tokens")
    return {
        "model": model,
        "prompt_tokens": int(raw.get("prompt_tokens") or 0),
        "completion_tokens": int(raw.get("completion_tokens") or 0),
        "cached_tokens": int(cached or 0),
        "reasoning_tokens": int(completion.get("reasoning_tokens") or 0),
    }


def single_chat_usage(model: str, parsed: dict) -> dict:
    """把一次对话调用包装成 record() 认识的结构。"""
    chat = {**parsed, "model": model, "calls": 1}
    return {
        "version": 1,
        "model": model,
        "chat": chat,
        "search": {"calls": 0, "ok": 0},
        "calls": [{"kind": "chat", "round": 1, **parsed}],
    }


def bind_task(task_id: str, role: str = "internal") -> None:
    current_task.set(str(task_id))
    current_role.set(role)
    collector.set(True)


def bind_role(role: str) -> None:
    current_role.set(role)


def clear() -> None:
    current_task.set(None)
    current_role.set("internal")
    collector.set(False)


def record(db, *, provider: str, usage: dict, role: str = "sample", task_id=None, sample_id=None) -> None:
    """把一个 usage 字典写进 usage_events：chat 逐次一行，search 聚合成一行。"""
    model = str(usage.get("model") or "")
    calls = usage.get("calls") or []

    chat_rows = [item for item in calls if item.get("kind") == "chat"]
    for index, item in enumerate(chat_rows, start=1):
        prompt = int(item.get("prompt_tokens") or 0)
        completion = int(item.get("completion_tokens") or 0)
        cached = int(item.get("cached_tokens") or 0)
        if not (prompt or completion):
            continue
        amount, currency, method = cost_of(
            db, provider, model=model, prompt=prompt, completion=completion, cached=cached
        )
        db.add(
            UsageEvent(
                task_id=task_id,
                sample_id=sample_id,
                provider=provider,
                model=model,
                kind="chat",
                role=role,
                prompt_tokens=prompt,
                completion_tokens=completion,
                cached_tokens=cached,
                requests=1,
                amount=amount,
                currency=currency,
                method=method,
            )
        )

    search = usage.get("search") or {}
    requests = int(search.get("calls") or 0)
    if requests:
        amount, currency, method = cost_of(db, provider, model=model, requests=requests)
        db.add(
            UsageEvent(
                task_id=task_id,
                sample_id=sample_id,
                provider=provider,
                model=model,
                kind="search",
                role=role,
                prompt_tokens=0,
                completion_tokens=0,
                cached_tokens=0,
                requests=requests,
                amount=amount,
                currency=currency,
                method=method,
            )
        )


def record_internal(db, provider: str, usage: dict) -> None:
    """内部推理的记账入口，role 取当前上下文。没有绑定任务时静默跳过。"""
    if not collector.get():
        return
    task_id = current_task.get()
    if not task_id:
        return
    record(db, provider=provider, usage=usage, role=current_role.get(), task_id=task_id)


def task_cost(db, task_id) -> dict:
    """汇总一个任务的成本：总额、按 provider、按 role、token 合计、口径。"""
    rows = db.execute(
        select(
            UsageEvent.provider,
            UsageEvent.role,
            func.sum(UsageEvent.amount),
            func.sum(UsageEvent.prompt_tokens),
            func.sum(UsageEvent.completion_tokens),
            func.count(UsageEvent.id),
            func.min(UsageEvent.method),
            func.max(UsageEvent.method),
        )
        .where(UsageEvent.task_id == task_id)
        .group_by(UsageEvent.provider, UsageEvent.role)
    ).all()

    by_provider: dict[str, float] = {}
    by_role: dict[str, float] = {}
    tokens = {"prompt": 0, "completion": 0}
    amount = 0.0
    currency = "CNY"
    unpriced = False

    for provider, role, sum_amount, prompt, completion, _count, _min, method_max in rows:
        value = float(sum_amount or 0)
        amount += value
        by_provider[provider] = round(by_provider.get(provider, 0) + value, 6)
        by_role[role] = round(by_role.get(role, 0) + value, 6)
        tokens["prompt"] += int(prompt or 0)
        tokens["completion"] += int(completion or 0)
        if method_max == "unpriced":
            unpriced = True

    if not rows:
        method = "unknown"
    elif unpriced:
        method = "unpriced"
    else:
        method = "measured"

    return {
        "amount": round(amount, 6),
        "currency": currency,
        "method": method,
        "by_provider": by_provider,
        "by_role": by_role,
        "tokens": tokens,
    }


def flush_task_cost(db, task: Task) -> dict:
    """把汇总结果写回任务快照，返回同一份数据供报告使用。"""
    cost = task_cost(db, task.id)
    task.cost_amount = cost["amount"]
    task.cost_currency = cost["currency"]
    task.cost_method = cost["method"]
    task.meta = {**(task.meta or {}), "cost": cost}
    return cost


def recent_events(db, task_id, limit: int = 20) -> list[dict]:
    rows = (
        db.execute(
            select(UsageEvent)
            .where(UsageEvent.task_id == task_id)
            .order_by(UsageEvent.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(row.id),
            "provider": row.provider,
            "model": row.model,
            "kind": row.kind,
            "role": row.role,
            "prompt_tokens": row.prompt_tokens,
            "completion_tokens": row.completion_tokens,
            "requests": row.requests,
            "amount": float(row.amount or 0),
            "method": row.method,
            "created_at": row.created_at.isoformat() if row.created_at else utcnow().isoformat(),
        }
        for row in rows
    ]
