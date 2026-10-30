"""按官方文档写入默认单价。

价格来源（2026-10-30 查）：
- DeepSeek: https://api-docs.deepseek.com/zh-cn/quick_start/pricing/
  取高峰时段价（工作日 9–12、14–18 点）：输入 2 元/百万、缓存命中 0.04、输出 8 元/百万；
  搜索 5 元 / 1000 次。空闲时段是半价，这里取上限，避免低估。
- 豆包: https://docs.volcengine.com/docs/ark/model-pricing
  doubao-seed-2.1-lite 在线推理（常规）：输入 0.80、缓存命中 0.16、输出 2.70 元/百万。
- 千问: https://platform.qianwenai.com/docs/developer-guides/getting-started/model-prices
  qwen-plus ≤128K 非思考：输入 0.8、输出 2.0、隐式缓存命中 0.16 元/百万。
- 混元: https://cloud.tencent.com/document/product/1823/130055
  Hy3：输入 1、输出 4、缓存命中 0.25 元/百万。

联网检索（按次计费，与 token 分开）：
- DeepSeek Search: 5 元 / 1000 次 = 0.005 元/次（官方价格页「网页搜索与抓取价格」）
- 豆包联网搜索 API（feedcoop search_api/web_search）: 0.02 元/次。
  注意别按「联网内容插件 4 元/千次」算——那是另一个产品，价格差 5 倍。
- 千问内置工具「联网搜索」: 4 元 / 1000 次，turbo 策略 3 元 / 1000 次 = 0.003 元/次
  https://platform.qianwenai.com/docs/developer-guides/getting-started/pricing
- 元宝（TokenHub 内置检索）: 轻量版 7 元/千次、标准版 12 元/千次。
  实际用哪档由 HUNYUAN_SEARCH_SOURCE 决定，脚本按配置自动取价。

换算：库里的单位是「元 / 1K tokens」，所以每百万价除以 1000。
搜索：只有 DeepSeek 单列计费；豆包搜索接口、千问与元宝的内置检索没有单列价格，
按 0 记（这几家的检索消耗已经体现在输入 token 里），note 写明。

用法：python -m scripts.seed_prices_default
"""

from datetime import datetime, timezone

from app.config import get_settings
from app.db import SessionLocal
from app.models import PriceRule
from app.services.pricing import reset_cache

# 元宝内置检索按档位计价：轻量 7 元/千次，标准 12 元/千次。
_SETTINGS = get_settings()
_SEARCH_SOURCE = (_SETTINGS.hunyuan_search_source or "standard").strip().lower()
YUANBAO_SEARCH = 0.007 if _SEARCH_SOURCE in {"lite", "light", "轻量", "轻量版"} else 0.012

# provider, model(空=通配), input/1K, cached/1K, output/1K, search/次, 备注
TABLE = [
    ("deepseek", "deepseek-flash", 0.002, 0.00004, 0.008, 0.005, "DeepSeek 官方价·高峰；搜索 5 元/千次"),
    ("internal", "deepseek-flash", 0.002, 0.00004, 0.008, 0.0, "内部推理走 DeepSeek，同价"),
    ("doubao", "doubao-seed-2-1-lite-260915", 0.0008, 0.00016, 0.0027, 0.02, "方舟官方价；豆包搜索 API 0.02 元/次"),
    ("qwen", "qwen-plus", 0.0008, 0.00016, 0.002, 0.003, "千问官方价；联网搜索 turbo 3 元/千次"),
    (
        "yuanbao",
        "hy3",
        0.001,
        0.00025,
        0.004,
        YUANBAO_SEARCH,
        f"TokenHub 官方价；检索按 {_SEARCH_SOURCE} 档（{YUANBAO_SEARCH * 1000:.0f} 元/千次）",
    ),
]


def main() -> None:
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        written = 0
        for provider, model, chat_in, cached, chat_out, search, note in TABLE:
            for kind, price in (
                ("chat_input", chat_in),
                ("chat_input_cached", cached),
                ("chat_output", chat_out),
                ("search_call", search),
            ):
                db.query(PriceRule).filter(
                    PriceRule.provider == provider,
                    PriceRule.model == model,
                    PriceRule.kind == kind,
                ).delete(synchronize_session=False)
                db.add(
                    PriceRule(
                        provider=provider,
                        model=model,
                        kind=kind,
                        unit_price=price,
                        unit="per_call" if kind == "search_call" else "per_1k_tokens",
                        currency="CNY",
                        effective_from=now,
                        note=note,
                    )
                )
                written += 1
        db.commit()
        reset_cache()

        rows = db.query(PriceRule).order_by(PriceRule.provider, PriceRule.kind).all()
        print(f"写入 {written} 条，当前价目：")
        for row in rows:
            print(
                f"  {row.provider:9} {row.model or '*':30} {row.kind:18} "
                f"{float(row.unit_price):.6f} 元/{row.unit}"
            )
    finally:
        db.close()


if __name__ == "__main__":
    main()
