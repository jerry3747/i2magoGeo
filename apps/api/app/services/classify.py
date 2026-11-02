"""规则初判与意图冲突。"""

import re

MAX_LEN = 200
SYMBOLS = re.compile(r"^[\W_]+$", re.UNICODE)


def normalize_input(value: str) -> str:
    return (value or "").strip()


def classify_input(value: str) -> tuple[str, str | None]:
    """返回检测类型和可选提示。不合法输入抛出 ValueError。"""
    text = normalize_input(value)
    if not text:
        raise ValueError("请输入官网链接或品类名称")
    if SYMBOLS.fullmatch(text):
        raise ValueError("请输入有效的官网链接或品类名称")
    if len(text) > MAX_LEN:
        raise ValueError("请缩短到 200 个字符以内")
    lowered = text.lower()
    if lowered.startswith("http://") or lowered.startswith("https://"):
        return "brand", None
    hint = "如需品牌检测，请加上 https://" if lowered.startswith("www.") else None
    return "category", hint


def decide_intent(rule_type: str, model: dict | None) -> tuple[str, bool, str]:
    """按规则定检测类型，不靠词库、不再让用户确认。

    判断标准是「输入指的是一类产品，还是一个品牌」，落到一个可验证的量上：rest
    ——把品牌名去掉后剩下的部分。rest 里还有产品或类别词，就是品类；什么都不剩，
    才是品牌。

    所以「博朗剃须刀」「戴森吹风机」「维达冰感湿巾」这类「品牌 + 产品」的输入一律
    是品类，模型即使判成 brand 也翻不动——它的 rest 里明摆着有「剃须刀」。
    反过来「博朗」这种只有品牌名的，rest 为空，就是品牌检测。

    模型没按格式返回 rest（字段缺失）时不采信它的 brand 判断，按品类走：误判成品类
    只是问题设计口径不同，误判成品牌会去抓官网，整条流程都跑偏。
    """
    if not model or model.get("unavailable"):
        return rule_type, False, "意图模型不可用，沿用规则"
    if rule_type == "brand":
        # 官网链接本身就是品牌，没有争议。
        return rule_type, False, ""
    if model.get("suggested_type") != "brand":
        return rule_type, False, ""
    rest = model.get("rest")
    if rest is None:
        # 没返回 rest 说明没按格式走，不采信这个 brand 判断。
        return rule_type, False, ""
    if str(rest).strip():
        # 去掉品牌名后还有产品或类别词 —— 就是品类，到此为止。
        return rule_type, False, ""
    # 什么都不剩：输入就是一个品牌名，直接按品牌走。
    return "brand", False, str(model.get("reason") or "输入只有品牌名，按品牌检测处理")
