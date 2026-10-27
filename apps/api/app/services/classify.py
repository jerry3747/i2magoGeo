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
    """规则与模型冲突时停在待确认，不静默改类型。"""
    if not model or model.get("unavailable"):
        return rule_type, False, "意图模型不可用，沿用规则"
    suggested = model.get("suggested_type")
    if model.get("conflict") and suggested in {"brand", "category"} and suggested != rule_type:
        return rule_type, True, str(model.get("reason") or "请确认这是品牌还是品类")
    return rule_type, False, ""
