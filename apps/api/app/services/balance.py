"""各平台账户余额，全部走官方接口实时查。

后台的余额卡片原来只有 DeepSeek 是实时值，其余四个平台靠「最近一次余额快照 +
之后的充值 − 之后的消耗」推算——搜索接口没计价的部分不进消耗，数字对不上。
现在五个平台各走自己的官方接口：

- DeepSeek  GET /user/balance                        普通 API Key
- Kimi      GET /v1/users/me/balance                 普通 API Key，单位元
- 豆包      火山引擎 QueryBalanceAcct                AK/SK 签名，SDK 自带
- 元宝      腾讯云 DescribeAccountBalance            SecretId/SecretKey，单位分
- 千问      qianwen billing balance summary         只有 CLI，需管理登录

查不到不猜：返回 ok=False 和原因，调用方决定要不要退回快照推算。宁可标「未配置
凭证」，也不要拿推算值冒充实时值。
"""

import json
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from app.config import get_settings

# 外部接口最慢的一个要一两秒，后台页面每次打开都串行打五个太难受。
# 余额分钟级变化足够，缓存 60 秒。
CACHE_TTL = 60
_cache: dict[str, tuple[float, dict]] = {}


def _ok(balance: float, currency: str = "CNY", **detail) -> dict:
    return {
        "source": "api",
        "ok": True,
        "balance": round(float(balance), 4),
        "currency": currency,
        "message": "",
        "detail": detail,
    }


def _fail(message: str) -> dict:
    # 故意不带 balance 键：前端用 `balance === undefined` 判断「无数可显示」，
    # 给 None 会在 toFixed 上炸。
    return {"source": "api", "ok": False, "currency": "CNY", "message": message, "detail": {}}


def _deepseek() -> dict:
    settings = get_settings()
    if not settings.deepseek_api_key:
        return _fail("未配置 DeepSeek API Key")
    try:
        payload = httpx.get(
            "https://api.deepseek.com/user/balance",
            headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
            timeout=10,
        ).json()
    except Exception as exc:
        return _fail(f"查询失败：{type(exc).__name__}")
    infos = payload.get("balance_infos") or []
    total = sum(float(item.get("total_balance") or 0) for item in infos)
    currency = infos[0].get("currency") if infos else "CNY"
    return _ok(
        total,
        currency,
        available=bool(payload.get("is_available")),
        recharged=sum(float(item.get("topped_up_balance") or 0) for item in infos),
        granted=sum(float(item.get("granted_balance") or 0) for item in infos),
    )


def _kimi() -> dict:
    """普通 Key 走 /v1/users/me/balance，单位是人民币元，字段明确。

    Admin Key 那条（/v1/admin/organizations/account）文档写的单位是「毫分」，
    换算关系容易差一个数量级，没有确切依据不拿来做主路径。
    """
    settings = get_settings()
    if not settings.moonshot_api_key:
        return _fail("未配置 Kimi API Key")
    try:
        payload = httpx.get(
            "https://api.moonshot.cn/v1/users/me/balance",
            headers={"Authorization": f"Bearer {settings.moonshot_api_key}"},
            timeout=10,
        ).json()
    except Exception as exc:
        return _fail(f"查询失败：{type(exc).__name__}")
    data = payload.get("data") or {}
    if "available_balance" not in data:
        error = (payload.get("error") or {}).get("message") or "接口没有返回余额字段"
        return _fail(str(error)[:120])
    return _ok(
        data["available_balance"],
        "CNY",
        cash=data.get("cash_balance"),
        voucher=data.get("voucher_balance"),
    )


def _doubao() -> dict:
    settings = get_settings()
    if not (settings.volc_access_key and settings.volc_secret_key):
        return _fail("未配置火山引擎 AK/SK（方舟推理 Key 查不了账单）")
    try:
        from volcenginesdkbilling import BILLINGApi, QueryBalanceAcctRequest
        from volcenginesdkcore import ApiClient, Configuration

        config = Configuration()
        config.ak = settings.volc_access_key
        config.sk = settings.volc_secret_key
        config.region = settings.volc_region
        result = BILLINGApi(ApiClient(config)).query_balance_acct(QueryBalanceAcctRequest())
    except Exception as exc:
        return _fail(f"查询失败：{type(exc).__name__}：{str(exc)[:100]}")
    # SDK 的属性是 snake_case（available_balance），文档里的 PascalCase 是 HTTP 字段名。
    return _ok(
        float(result.available_balance or 0),
        "CNY",
        cash=float(result.cash_balance or 0),
        credit_limit=float(result.credit_limit or 0),
        frozen=float(result.freeze_amount or 0),
        arrears=float(result.arrears_balance or 0),
    )


def _yuanbao() -> dict:
    settings = get_settings()
    if not (settings.tencent_secret_id and settings.tencent_secret_key):
        return _fail("未配置腾讯云 SecretId/SecretKey")
    try:
        from tencentcloud.billing.v20180709 import billing_client, models
        from tencentcloud.common import credential

        client = billing_client.BillingClient(
            credential.Credential(settings.tencent_secret_id, settings.tencent_secret_key), ""
        )
        response = client.DescribeAccountBalance(models.DescribeAccountBalanceRequest())
        payload = json.loads(response.to_json_string())
    except Exception as exc:
        return _fail(f"查询失败：{type(exc).__name__}：{str(exc)[:100]}")
    # 腾讯云账单接口的金额单位统一是「分」，换算成元。
    return _ok(
        float(payload.get("RealBalance") or 0) / 100,
        "CNY",
        cash=float(payload.get("CashAccountBalance") or 0) / 100,
        granted=float(payload.get("PresentAccountBalance") or 0) / 100,
        frozen=float(payload.get("FreezeAmount") or 0) / 100,
        owed=float(payload.get("OweAmount") or 0) / 100,
    )


# CLI 的金额行形如：Available Amount  ¥12.4 CNY
_TEXT_AMOUNT = re.compile(r"[¥￥]\s*([\d,]+(?:\.\d+)?)")
# JSON 里最可能出现的余额字段名，先精确匹配再模糊找。
_EXACT_KEYS = ("available_amount", "availableamount", "available_balance", "balance")


def _find_balance(node, depth: int = 0):
    """在 CLI 的 JSON 里找余额。字段名官方文档没写，按名字从小到大试。"""
    if depth > 4:
        return None
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, (int, float)) and key.lower() in _EXACT_KEYS:
                return float(value)
        for key, value in node.items():
            name = key.lower()
            if isinstance(value, (int, float)) and "total" not in name and (
                "balance" in name or "available" in name
            ):
                return float(value)
        for value in node.values():
            found = _find_balance(value, depth + 1)
            if found is not None:
                return found
    if isinstance(node, list):
        for item in node:
            found = _find_balance(item, depth + 1)
            if found is not None:
                return found
    return None


def _parse_text_balance(text: str):
    """CLI 不按 JSON 输出时的兜底：从表格里认「Available Amount  ¥12.4 CNY」。"""
    for line in text.splitlines():
        low = line.lower()
        if "available" in low and "amount" in low:
            match = _TEXT_AMOUNT.search(line)
            if match:
                return float(match.group(1).replace(",", ""))
            # 货币符号可能被终端编码吃掉（¥ 在 GBK 下是双字节），退一步取该行数字。
            digits = re.findall(r"\d[\d,]*(?:\.\d+)?", line)
            if digits:
                return float(digits[-1].replace(",", ""))
    match = _TEXT_AMOUNT.search(text)
    return float(match.group(1).replace(",", "")) if match else None


def _qianwen() -> dict:
    """千问的余额只能用 CLI，且要先 `qianwen auth login` 做管理登录。

    API Key 那条路查不了账单，所以没装 CLI 就是查不到，不做别的尝试。
    """
    settings = get_settings()
    cli = shutil.which(settings.qianwen_cli)
    if not cli:
        return _fail("未安装 qianwen CLI：余额需 `qianwen auth login` 管理登录后查询")
    try:
        out = subprocess.run(
            [cli, "billing", "balance", "summary", "--format", "json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
        )
    except Exception as exc:
        return _fail(f"CLI 调用失败：{type(exc).__name__}")
    if out.returncode != 0:
        # CLI 出错时把 JSON 错误体解析出来。原来只取 stderr 最后一行，拿到的是
        # 一个孤零零的「}」，等于没说。
        raw = (out.stdout or "").strip() or (out.stderr or "").strip()
        try:
            error = (json.loads(raw) or {}).get("error") or {}
        except ValueError:
            error = {}
        code = str(error.get("code") or "")
        message = str(error.get("message") or "").strip()
        if code == "AUTH_REQUIRED":
            return _fail("CLI 未登录：需在普通终端执行 qianwen auth login")
        return _fail(message or code or f"CLI 退出码 {out.returncode}")
    # CLI 在部分子命令上会忽略 --format json，直接吐表格。两条路都走一遍：
    # 能当 JSON 解就按 JSON 找字段，解不出来就按表格文字认金额。
    raw = (out.stdout or "").strip()
    amount = None
    try:
        amount = _find_balance(json.loads(raw))
    except ValueError:
        pass
    if amount is None:
        amount = _parse_text_balance(raw)
    if amount is None:
        # 失败时把输出片段带出来，下次对着实际格式补解析。
        snippet = " ".join(raw.split())[:90] or "（无输出）"
        return _fail(f"没能从 CLI 输出里解析出余额，输出片段：{snippet}")
    return _ok(amount, "CNY", raw=raw[:400])


QUERIES = {
    "deepseek": _deepseek,
    "kimi": _kimi,
    "doubao": _doubao,
    "yuanbao": _yuanbao,
    "qwen": _qianwen,
}


def _safe(provider: str) -> dict:
    try:
        return QUERIES[provider]()
    except Exception as exc:  # 单个平台炸掉不能影响整页
        return _fail(f"查询异常：{type(exc).__name__}")


def query_all(providers: list[str]) -> dict[str, dict]:
    """并发查，带 60 秒缓存。最慢的那个决定总耗时，别串行等五个。"""
    now = time.time()
    stale = [
        name
        for name in providers
        if name in QUERIES and (name not in _cache or now - _cache[name][0] > CACHE_TTL)
    ]
    if stale:
        with ThreadPoolExecutor(max_workers=len(stale)) as pool:
            for name, result in zip(stale, pool.map(_safe, stale)):
                _cache[name] = (now, result)
    return {name: _cache[name][1] for name in providers if name in _cache}
