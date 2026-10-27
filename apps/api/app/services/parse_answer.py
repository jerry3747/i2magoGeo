"""答案的拒答判定。品牌与位次抽取在 services/extract.py 由内部模型完成。"""


def is_refusal(text: str) -> bool:
    body = (text or "").strip()
    if not body:
        return True
    markers = ("我无法回答", "无法处理该请求", "我不能回答", "抱歉，我无法")
    return len(body) < 80 and any(marker in body for marker in markers)
