"""问题集校验：禁用词、问句、去重。品牌词监控问题不进入采样。"""

import re

from app.config import get_settings

PUNCT = re.compile(r"[\s\W_]+", re.UNICODE)
QUESTION = re.compile(r"[?？]|吗|呢|么")


def normalize_query(text: str) -> str:
    return PUNCT.sub("", text or "").lower()


def search_text_for(question: str, limit: int = 128) -> str:
    """截到平台搜索上限，优先停在标点处。再测必须复用保存下来的结果。"""
    text = (question or "").strip()
    if len(text) <= limit:
        return text
    window = text[:limit]
    for mark in ("。", "，", ",", " ", "？", "?"):
        position = window.rfind(mark)
        if position >= max(12, limit // 3):
            return window[:position].strip()
    return window.strip()


def _banned_hit(query: str, banned: list[str]) -> str | None:
    folded = normalize_query(query)
    for term in banned:
        token = normalize_query(term)
        if len(token) >= 2 and token in folded:
            return term
    return None


def _is_question(text: str) -> bool:
    stripped = (text or "").strip()
    return len(stripped) >= 8 and bool(QUESTION.search(stripped))


# 这些词只说明包装或携带方式，不能把上位品类变成具体品类。
_PACKAGE_WORDS = ("便携", "抽取", "独立装", "独立包装", "袋装", "盒装", "家庭装", "大包装", "小包装", "迷你", "旅行装")
# 这些是另一种用途。category 本身不含该词时，不能当作别名。
_OTHER_JOBS = ("止汗", "消毒", "杀菌", "除菌", "卸妆", "清洁", "去油", "厨房", "婴儿", "卫生", "化妆", "湿厕")


def valid_category_aliases(category: str, parent: str, aliases: list) -> list[str]:
    """只保留和具体品类是同一件东西的叫法。"""
    kept: list[str] = []
    for raw in aliases or []:
        alias = str(raw or "").strip()
        if len(alias) < 2 or alias in {category, parent} or alias in kept:
            continue
        if parent and parent not in alias:
            continue
        if any(job in alias and job not in category for job in _OTHER_JOBS):
            continue
        rest = alias.replace(parent, "") if parent else alias
        for word in _PACKAGE_WORDS:
            rest = rest.replace(word, "")
        if parent and not rest.strip():
            continue
        kept.append(alias)
    return kept


def _too_broad(item: dict, context: dict) -> bool:
    """具体品类被写成上位品类，或被包装词、另一种用途替换时丢弃。"""
    parent = str(context.get("parent_category") or "")
    category = str(context.get("category") or "")
    specific = [category, *valid_category_aliases(category, parent, context.get("category_aliases") or [])]
    specific = [name for name in specific if len(name) >= 2 and name != parent]
    if not specific or not parent:
        return False
    text = str(item.get("query") or "")
    if any(name in text for name in specific):
        return False
    # 发现和替代可以完全不点名产品。一旦点了上位品类，仍然要写明具体品类。
    if str(item.get("intent") or "") in {"发现", "替代"} and parent not in text:
        return False
    return True


# 价格、渠道、囤货和采购不会让 AI 在具体品类里推荐产品，所以不进入检测问题。
_COMMERCE_TERMS = ("价格", "多少钱", "价位", "渠道", "在哪买", "哪里买", "哪儿买", "囤货", "囤一批", "怎么囤", "采购", "批量采购", "保质期")


def _is_commerce(cluster: str, text: str) -> bool:
    blob = f"{cluster}\n{text}"
    return any(term in blob for term in _COMMERCE_TERMS)


def accept_queries(payload: dict, banned: list[str]) -> tuple[list[dict], list[str]]:
    """返回通过的问题，以及命中的禁用词。"""
    leaked: list[str] = []
    seen: set[str] = set()
    accepted: list[dict] = []
    context = payload.get("brand_context") or {}
    for cluster in payload.get("query_clusters") or []:
        name = str(cluster.get("cluster") or "未命名")
        for item in cluster.get("queries") or []:
            text = str(item.get("query") or "").strip()
            if not text:
                continue
            hit = _banned_hit(text, banned)
            if hit:
                leaked.append(hit)
                continue
            if not _is_question(text):
                continue
            if _is_commerce(name, text):
                continue
            if _too_broad(item, context):
                continue
            key = normalize_query(text)
            if key in seen:
                continue
            seen.add(key)
            accepted.append(
                {
                    "cluster": name,
                    "text": text,
                    "search_text": search_text_for(text),
                    "intent": str(item.get("intent") or ""),
                    "funnel_stage": str(item.get("funnel_stage") or ""),
                    "desired_mention_angle": str(item.get("desired_mention_angle") or ""),
                    "proof_points": [str(point) for point in item.get("our_proof_points") or []],
                    "content_sources": [str(source) for source in item.get("content_sources") or []],
                    "platform_fit": [str(name) for name in item.get("platform_fit") or []],
                }
            )
            if len(accepted) >= get_settings().query_target:
                return accepted, leaked
    return accepted, leaked
