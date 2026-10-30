"""把平台单价写进 price_rules 表。

价格不写死在代码里——不同合同价不同，平台也会调价。用法：

    python -m scripts.seed_prices --provider deepseek --model deepseek-flash \
        --chat-input 0.002 --chat-output 0.008 --chat-input-cached 0.0005

单位统一为 **每 1K tokens 的人民币价格**；搜索按次计费，用 `--search 0.03`。
只传部分参数时，其余分项保持不变；`--list` 查看当前价目。

没有配价的组合会被记为「未计价」（unpriced），页面上不会显示成 0 元。
"""

import argparse
import sys
from datetime import datetime, timezone

from sqlalchemy import select

from app.db import SessionLocal
from app.models import PriceRule
from app.services.pricing import reset_cache

KINDS = ("chat_input", "chat_input_cached", "chat_output", "search_call")


def upsert(db, provider: str, model: str, kind: str, price: float, note: str = "") -> str:
    """同一 (provider, model, kind) 只保留最新一条：先删旧的再插。"""
    db.query(PriceRule).filter(
        PriceRule.provider == provider, PriceRule.model == model, PriceRule.kind == kind
    ).delete(synchronize_session=False)
    db.add(
        PriceRule(
            provider=provider,
            model=model,
            kind=kind,
            unit_price=price,
            unit="per_call" if kind == "search_call" else "per_1k_tokens",
            currency="CNY",
            effective_from=datetime.now(timezone.utc),
            note=note,
        )
    )
    return f"{provider}/{model or '*'}/{kind} = {price}"


def main() -> None:
    parser = argparse.ArgumentParser(description="维护模型单价")
    parser.add_argument("--provider", help="deepseek / kimi / doubao / yuanbao / qwen / internal")
    parser.add_argument("--model", default="", help="留空表示该平台所有模型通吃")
    parser.add_argument("--chat-input", type=float, help="每 1K 输入 token 的价格")
    parser.add_argument("--chat-input-cached", type=float, help="命中缓存时每 1K 输入 token 的价格")
    parser.add_argument("--chat-output", type=float, help="每 1K 输出 token 的价格")
    parser.add_argument("--search", type=float, help="每次搜索调用的价格")
    parser.add_argument("--note", default="", help="备注，例如合同编号")
    parser.add_argument("--list", action="store_true", help="列出当前价目")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.list or not args.provider:
            rows = db.execute(select(PriceRule).order_by(PriceRule.provider, PriceRule.kind)).scalars().all()
            if not rows:
                print("价目表是空的：所有消耗都会被标成「未计价」。")
            for row in rows:
                print(f"  {row.provider:9} {row.model or '*':22} {row.kind:18} {float(row.unit_price):.6f} {row.currency} / {row.unit}")
            return

        pairs = [
            ("chat_input", args.chat_input),
            ("chat_input_cached", args.chat_input_cached),
            ("chat_output", args.chat_output),
            ("search_call", args.search),
        ]
        changed = [
            upsert(db, args.provider, args.model, kind, price, args.note)
            for kind, price in pairs
            if price is not None
        ]
        if not changed:
            print("没有要写入的价格，用 --chat-input / --chat-output / --search 指定。")
            sys.exit(1)
        db.commit()
        reset_cache()
        print("已更新：")
        for line in changed:
            print("  " + line)
    finally:
        db.close()


if __name__ == "__main__":
    main()
