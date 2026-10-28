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
    """只保留和具体品类是同一件东西的叫法。

    判定放宽到三种包含关系：别名含品类、品类含别名、别名含上位品类。
    原来只认第三种，遇到「剃须刀」这种上位品类是「男士理容电器」的情况，
    「电动剃须刀」会被误删，品类别名表直接空掉。
    """
    kept: list[str] = []
    for raw in aliases or []:
        alias = str(raw or "").strip()
        if len(alias) < 2 or alias in {category, parent} or alias in kept:
            continue
        base = ""
        if parent and parent in alias:
            base = parent
        elif category and category in alias:
            base = category
        elif category and alias in category:
            base = alias
        if not base:
            continue
        if any(job in alias and job not in category for job in _OTHER_JOBS):
            continue
        rest = alias.replace(base, "")
        for word in _PACKAGE_WORDS:
            rest = rest.replace(word, "")
        # 去掉基词后只剩包装词（便携、抽取、独立装）的，不是别名。
        if not rest.strip():
            continue
        if any(job in rest for job in _OTHER_JOBS):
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


DIMENSIONS = ("购物推荐", "场景方案", "问题解决", "品类认知")
# 每个维度的最低条数。提示词里也有同样约束，这里做兜底校验。
DIMENSION_FLOOR = {"购物推荐": 8, "场景方案": 8, "问题解决": 5, "品类认知": 3}

# 品牌检测的四个维度。品牌检测问的是「想找一家公司/一个牌子时会不会想到我们」，
# 不是「这个产品买哪个参数」，所以维度不复用品类检测那套（购物推荐/场景方案/
# 问题解决/品类认知），也不设价位、疑虑这类产品向维度。
BRAND_DIMENSIONS = ("地域榜单", "行业实力", "需求匹配", "选型对比")
BRAND_DIMENSION_FLOOR = {"地域榜单": 4, "行业实力": 4, "需求匹配": 4, "选型对比": 3}

# 锚定用的后缀。「品牌营销公司」去掉「公司」后，「广州做品牌营销比较厉害的公司」
# 这种问法才算命中，否则只认整串叫法，会把用户真实问法全过滤掉。
_ANCHOR_SUFFIXES = ("服务公司", "服务商", "服务", "公司", "企业", "团队", "机构")


def _anchor_tokens(names: list[str]) -> set[str]:
    tokens: set[str] = set()
    for raw in names:
        name = str(raw or "").strip()
        if len(name) < 2:
            continue
        tokens.add(name)
        for suffix in _ANCHOR_SUFFIXES:
            if name.endswith(suffix) and len(name) - len(suffix) >= 2:
                tokens.add(name[: -len(suffix)])
                break
    return tokens


# 品牌检测不设计产品问题。这些词一出现，问的就是产品的价格、参数、使用，
# 属于产品检测的范围，测不出「找谁」这件事。
_PRODUCT_DETAIL_TERMS = (
    "多少钱", "价格", "价位", "性价比", "参数", "型号", "功率", "续航", "充电",
    "材质", "重量", "尺寸", "配件", "维修", "保修", "售后", "寿命", "清洗", "保养",
)
SEARCH_VARIANTS = 3
# 场景方案必须带购买意图，否则 AI 会答成通识科普，品牌必然缺席。
PURCHASE_CUES = (
    "推荐", "牌子", "品牌", "买", "哪款", "哪个", "选购", "好物", "神器",
    "装备", "用品", "清单", "值得", "测评", "排行", "榜",
)


def _clean_terms(raw_terms, fallback: str, banned: list[str], leaked: list[str]) -> list[str]:
    """取出一条问题的三个搜索词，过滤禁用词与重复，不足三个用问题本身补齐。"""
    if isinstance(raw_terms, str):
        raw_terms = [raw_terms]
    terms: list[str] = []
    seen: set[str] = set()
    for value in raw_terms or []:
        text = str(value or "").strip()
        if not text:
            continue
        hit = _banned_hit(text, banned)
        if hit:
            leaked.append(hit)
            continue
        key = normalize_query(text)
        # 只做搜索词之间的去重。允许某个搜索词与问题本身相同——
        # 用户给的示例里搜索词1 常常就是问题原句，这是正常的。
        if key in seen:
            continue
        seen.add(key)
        terms.append(search_text_for(text, limit=128))
    while len(terms) < SEARCH_VARIANTS:
        terms.append(search_text_for(fallback, limit=128))
    return terms[:SEARCH_VARIANTS]


def accept_questions(payload: dict, banned: list[str], target: int) -> tuple[list[dict], list[str]]:
    """解析四维度问题集，返回通过的问题与命中的禁用词。

    每条形如 {question, dimension, search_terms[3]}。这里不复用旧的提问式校验：
    新格式的问题标签是「军训降温」这类短语，不满足「完整问句」的长度与问号要求；
    品类不升维的检查改为在问题与三个搜索词的合并文本上判断。
    """
    leaked: list[str] = []
    seen: set[str] = set()
    accepted: list[dict] = []
    context = payload.get("brand_context") or {}
    parent = str(context.get("parent_category") or "")
    category = str(context.get("category") or "")
    specific = [
        name
        for name in [category, *valid_category_aliases(category, parent, context.get("category_aliases") or [])]
        if len(name) >= 2 and name != parent
    ]
    # 场景方案要避开的品类词：具体品类、别名、上位品类，以及「湿巾」这类通用后缀。
    # 只要问题里点了品类，就退化成购物推荐，测不出「AI 会不会主动想到这个品类」。
    category_tokens = {name for name in [category, parent, *(context.get("category_aliases") or [])] if len(name) >= 2}
    if parent:
        category_tokens.add(parent)
    for alias in context.get("category_aliases") or []:
        if len(alias) >= 2:
            category_tokens.add(alias)
    # 「冰感湿巾」里的「湿巾」也是品类词，单字太短的不处理。
    if category and len(category) >= 2:
        category_tokens.add(category[-2:])
    for item in payload.get("questions") or []:
        question = str(item.get("question") or item.get("问题") or "").strip()
        dimension = str(item.get("dimension") or item.get("分类") or "").strip()
        if not question or dimension not in DIMENSIONS:
            continue
        hit = _banned_hit(question, banned)
        if hit:
            leaked.append(hit)
            continue
        terms = _clean_terms(item.get("search_terms") or item.get("搜索词"), question, banned, leaked)
        blob = f"{question} {' '.join(terms)}"
        if dimension == "场景方案":
            # 场景方案只写「场景 + 功能 + 买什么」，一旦点了品类就变成在问湿巾，
            # 既和购物推荐重复，也测不出 AI 会不会主动想到这个品类。
            if any(token in blob for token in category_tokens):
                continue
            # 必须带购买意图，否则会被答成通识科普。
            if not any(cue in blob for cue in PURCHASE_CUES):
                continue
        has_specific = any(name in blob for name in specific)
        # 不升维：除场景方案外都要出现具体品类叫法；场景方案若点了上位品类也要限定。
        if specific:
            if dimension != "场景方案" and not has_specific:
                continue
            if dimension == "场景方案" and parent and parent in blob and not has_specific:
                continue
        key = normalize_query(question)
        if key in seen:
            continue
        seen.add(key)
        accepted.append(
            {
                "cluster": dimension,
                "text": question,
                "search_text": terms[0],
                "search_texts": terms,
                "intent": dimension,
                "funnel_stage": "",
                "desired_mention_angle": "",
                "proof_points": [],
                "content_sources": [],
                "platform_fit": [],
            }
        )
        if len(accepted) >= target:
            break
    return accepted, leaked


def accept_brand_questions(payload: dict, banned: list[str], target: int) -> tuple[list[dict], list[str]]:
    """解析品牌检测的问题集，返回通过的问题与命中的禁用词。

    与品类检测的三处不同：
    1. 维度不同（地域榜单 / 行业实力 / 需求匹配 / 选型对比）。
    2. 每条都必须锚定具体行业或品类——品牌是被测对象，行业/品类是锚。
    3. 不设计产品问题：价格、参数、型号、维修、清洗这类一概不要。
    「问题不带品牌名」这条两者一致：带了品牌名，AI 必然谈到它，测不出泛类可见度。
    """
    leaked: list[str] = []
    seen: set[str] = set()
    accepted: list[dict] = []
    context = payload.get("brand_context") or {}
    parent = str(context.get("parent_category") or "")
    category = str(context.get("category") or "")
    # 锚定词同时取 category、过滤后的别名和原始别名。valid_category_aliases 是按
    # 产品品类写的包含关系规则，「整合营销公司」「品牌策划公司」这类服务行业同义
    # 叫法会被它当成品类之外的东西删掉，而它们恰恰是用户真实会用的问法。
    raw_aliases = [str(item) for item in context.get("category_aliases") or [] if len(str(item or "")) >= 4]
    anchors = _anchor_tokens(
        [
            name
            for name in [
                category,
                *valid_category_aliases(category, parent, context.get("category_aliases") or []),
                *raw_aliases,
            ]
            if len(name) >= 2 and name != parent
        ]
    )
    for item in payload.get("questions") or []:
        question = str(item.get("question") or "").strip()
        dimension = str(item.get("dimension") or "").strip()
        if not question or dimension not in BRAND_DIMENSIONS:
            continue
        hit = _banned_hit(question, banned)
        if hit:
            leaked.append(hit)
            continue
        terms = _clean_terms(item.get("search_terms"), question, banned, leaked)
        blob = f"{question} {' '.join(terms)}"
        # 锚定行业或品类：只写「找一家靠谱的公司」这种，答案没法归到这个行业。
        if anchors and not any(token in blob for token in anchors):
            continue
        # 品牌检测不设计产品问题（价格、参数、维修、清洗、值不值），
        # 那属于产品检测，测不出「想找这家公司/这个牌子时会不会想到它」。
        if any(term in question for term in _PRODUCT_DETAIL_TERMS):
            continue
        key = normalize_query(question)
        if key in seen:
            continue
        seen.add(key)
        accepted.append(
            {
                "cluster": dimension,
                "text": question,
                "search_text": terms[0],
                "search_texts": terms,
                "intent": dimension,
                "funnel_stage": "",
                "desired_mention_angle": "",
                "proof_points": [],
                "content_sources": [],
                "platform_fit": [],
            }
        )
        if len(accepted) >= target:
            break
    return accepted, leaked


def brand_dimension_counts(accepted: list[dict]) -> dict[str, int]:
    counts = {name: 0 for name in BRAND_DIMENSIONS}
    for item in accepted:
        if item["cluster"] in counts:
            counts[item["cluster"]] += 1
    return counts


def dimension_counts(accepted: list[dict]) -> dict[str, int]:
    counts = {name: 0 for name in DIMENSIONS}
    for item in accepted:
        if item["cluster"] in counts:
            counts[item["cluster"]] += 1
    return counts


def accept_queries(payload: dict, banned: list[str]) -> tuple[list[dict], list[str]]:
    """兼容旧格式（query_clusters）。保留给历史数据与再测路径。"""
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
                    "search_texts": [search_text_for(text)],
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
