"""单价与折算。

价格不写死在代码里：不同客户合同价不同，平台也会调价。优先级：

1. `price_rules` 表（带 effective_from，能解释历史金额）
2. 环境变量 `PRICE_<PROVIDER>_<KIND>`（如 PRICE_DEEPSEEK_CHAT_INPUT）
3. 都没有 → 返回 None，成本记为「未计价」，绝不瞎估一个数字

金额在写入 usage_events 时快照，之后改单价不会改写历史。
"""

import logging
import time

from sqlalchemy import select

from app.config import get_settings
from app.models import PriceRule

logger = logging.getLogger("i2mago.pricing")

KINDS = ("chat_input", "chat_input_cached", "chat_output", "search_call")

# 价目表缓存：60 秒。改价后最多一分钟生效，不值得为它做失效通知。
_CACHE: dict[str, tuple[float, list]] = {}
CACHE_TTL = 60.0


def _env_price(provider: str, kind: str) -> float | None:
    key = f"PRICE_{provider.upper()}_{kind.upper()}"
    raw = getattr(get_settings(), key.lower(), "") or ""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _rules(db) -> list:
    hit = _CACHE.get("rules")
    now = time.monotonic()
    if hit and now - hit[0] < CACHE_TTL:
        return hit[1]
    rows = db.execute(select(PriceRule)).scalars().all()
    _CACHE["rules"] = (now, list(rows))
    return _CACHE["rules"][1]


def reset_cache() -> None:
    """改完价目后调用，让下一次读取重新查库。"""
    _CACHE.pop("rules", None)


def price_for(db, provider: str, kind: str, model: str = "") -> tuple[float, str] | None:
    """返回 (单价, 币种)。None 表示这个组合还没配价格。"""
    rows = [
        row
        for row in _rules(db)
        if row.provider == provider and row.kind == kind and (not row.model or not model or row.model == model)
    ]
    if rows:
        # 模型精确匹配优先，其次通配；同一模型取最新的 effective_from。
        rows.sort(key=lambda row: (row.model == model, row.effective_from), reverse=True)
        row = rows[0]
        return float(row.unit_price), row.currency or "CNY"
    value = _env_price(provider, kind)
    if value is not None:
        return value, "CNY"
    return None


def cost_of(
    db,
    provider: str,
    *,
    model: str = "",
    prompt: int = 0,
    completion: int = 0,
    cached: int = 0,
    requests: int = 0,
    search_calls: int = 0,
) -> tuple[float, str, str]:
    """算一次消耗的金额，返回 (金额, 币种, 口径)。

    口径：`measured` 所有分项都配了价；`unpriced` 有消耗但缺价；`unknown` 没消耗。
    """
    if not (prompt or completion or requests or search_calls):
        return 0.0, "CNY", "unknown"

    amount = 0.0
    currency = "CNY"
    missing = False

    if prompt or completion:
        input_rule = price_for(db, provider, "chat_input", model)
        output_rule = price_for(db, provider, "chat_output", model)
        cached_rule = price_for(db, provider, "chat_input_cached", model) or input_rule

        if input_rule is None:
            missing = True
        else:
            currency = input_rule[1]
            base = max(prompt - cached, 0)
            amount += base / 1000 * input_rule[0]
            if cached:
                amount += cached / 1000 * (cached_rule or input_rule)[0]
        if completion:
            if output_rule is None:
                missing = True
            else:
                amount += completion / 1000 * output_rule[0]

    if requests or search_calls:
        search_rule = price_for(db, provider, "search_call", model)
        if search_rule is None:
            # 搜索接口按次计费且不返回 token，没配价就明确标未计价，不按 0 算。
            missing = True
        else:
            amount += (requests or search_calls) * search_rule[0]

    method = "unpriced" if missing else "measured"
    return round(amount, 6), currency, method


def price_sample(db, provider: str, usage: dict) -> tuple[float, str, str]:
    """按一条样本的 usage 折算金额。"""
    chat = usage.get("chat") or {}
    search = usage.get("search") or {}
    return cost_of(
        db,
        provider,
        model=str(usage.get("model") or ""),
        prompt=int(chat.get("prompt_tokens") or 0),
        completion=int(chat.get("completion_tokens") or 0),
        cached=int(chat.get("cached_tokens") or 0),
        requests=int(search.get("calls") or 0),
    )
