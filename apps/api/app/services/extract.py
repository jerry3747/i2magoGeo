"""统计阶段的品牌与位次抽取。

这是通用 GEO，输入的品类和品牌不固定，所以实体识别不能用正则或预设词表，
而是把答案交给内部模型，按固定 JSON 格式抽结构化提及。

**批量处理**：所有样本一次调用完成，不是一条一条问。
160 条样本逐条调用要 160 次请求、好几分钟；打包成一批通常 1–3 次就能完成。
"""

EXTRACT_SYSTEM = """你是答案解析器。只输出 JSON，不要输出任何其他内容。

给你若干段 AI 对问题的回答（每段有编号），以及这次检测的背景。你要对每一段分别提取提到的品牌或具体产品名，以及它们在推荐里的位次。

输出格式（严格遵守）：
{
  "results": [
    {
      "id": 1,
      "category_hit": true 或 false,
      "reason": "一句中文，说明这条答案是否确实在讨论目标品类",
      "mentions": [
        {"brand_name": "品牌或产品名", "rank": 1 或 2 或 3 或 null, "is_target": true 或 false, "excerpt": "原文里出现该品牌的那句话"}
      ]
    }
  ]
}

规则：
- results 必须覆盖输入的每一个编号，id 与输入编号一一对应，不能漏、不能重排。
- brand_name 只能是真实的品牌名或具体产品型号名，按原文写法保留。
- 品类词、成分词、功能词、形容词、动作词、身体部位、时间单位都不算品牌。
- rank 只在回答明确给出有序推荐时才有值（编号列表、第 1/2/3、首选/其次/再次），取 1、2 或 3；同一品牌只取最靠前的一个位次。散文里提到但没有顺序，rank 为 null。
- is_target 为 true 仅当该名字就是目标品牌（含目标品牌的别名和完整产品名）。
- excerpt 用原文，不改写，不超过 120 字。
- 某条回答没有提到任何品牌时，该条的 mentions 为空数组。
- category_hit 表示这一条回答是否确实在围绕目标品类展开；跑到相邻品类、只解释无关概念、或声明无法理解，都算 false。
"""

# 单条答案的上限。DeepSeek 上下文是百万级，160 条 × 2000 字也才 32 万字，
# 留 6000 字足够覆盖极端长文，同时给输出留出空间。
ANSWER_CLIP = 6000


def _batch_user(answers: list[str], targets: list[str], category: str, category_aliases: list[str]) -> str:
    parts = []
    if targets:
        parts.append(f"目标品牌：{'、'.join(targets)}")
    if category:
        alias = f"（同义叫法：{'、'.join(category_aliases)}）" if category_aliases else ""
        parts.append(f"目标品类：{category}{alias}")
    parts.append(f"共 {len(answers)} 段回答，逐段抽取：")
    for index, answer in enumerate(answers, start=1):
        parts.append(f"\n=== 回答 {index} ===\n{answer[:ANSWER_CLIP]}")
    return "\n".join(parts)


def _is_target(name: str, llm_flag, targets: set) -> bool:
    """目标判定以模型为准，字符串包含只做兜底，避免「维达冰感湿巾」对不上「维达」。"""
    if isinstance(llm_flag, bool):
        if llm_flag:
            return True
    if name in targets:
        return True
    # 目标别名与答案里的写法互为子串时也算目标。
    return any(t and (t in name or name in t) for t in targets)


# 品牌名后面常跟着品类词、属性词，直接统计会把同一个品牌拆成多条。
# 例：「维达冰感湿巾」「维达」要归并成「维达」；「清风冰感降温湿巾」「清风」归并成「清风」。
_GENERIC_TAIL_WORDS = (
    "湿纸巾", "湿巾", "湿厕纸", "纸巾",
    "凉感", "冰感", "降温", "冷感", "清凉", "冰爽", "冰巾",
    "喷雾", "毛巾", "贴", "凝露", "凝胶",
)


def _canonical_brand(name: str, tokens: list[str]) -> str:
    """把「品牌+品类/属性」收敛到品牌本身。只在能安全剥离时收敛。"""
    text = (name or "").strip()
    if not text:
        return text
    original = text
    # 先剥品类与别名（长的优先，避免「冰感湿巾」被「湿巾」先剥掉）。
    for token in sorted([t for t in tokens if len(t) >= 2], key=len, reverse=True):
        if text.endswith(token) and len(text) > len(token):
            text = text[: -len(token)].strip(" 　·-—_/（）()[]【】")
    # 再剥残留的通用属性词。
    changed = True
    while changed and len(text) > 2:
        changed = False
        for word in _GENERIC_TAIL_WORDS:
            if text.endswith(word) and len(text) - len(word) >= 2:
                text = text[: -len(word)].strip(" 　·-—_/（）()[]【】")
                changed = True
    # 剥完太短就还原，避免把正常品牌名削没了。
    if len(text) < 2:
        return original
    return text


def _normalize(
    items: list,
    targets: set,
    category_hit: bool,
    reason: str,
    fallback_excerpt: str,
    tokens: list[str] | None = None,
) -> list[dict]:
    tokens = tokens or []
    mentions = []
    seen = set()
    for raw in items:
        if not isinstance(raw, dict):
            continue
        raw_name = str(raw.get("brand_name") or "").strip()
        if not raw_name:
            continue
        name = _canonical_brand(raw_name, tokens)
        if name in seen:
            # 同一条答案里既写了「维达」又写了「维达冰感湿巾」，归并后重复，取更靠前的位次。
            continue
        seen.add(name)
        rank = raw.get("rank")
        try:
            rank = int(rank)
            if rank not in (1, 2, 3):
                rank = None
        except (TypeError, ValueError):
            rank = None
        mentions.append(
            {
                "brand_name": name,
                "is_target": _is_target(name, raw.get("is_target"), targets),
                "rank": rank,
                "category_hit": category_hit,
                "excerpt": str(raw.get("excerpt") or "")[:180],
                "reason": reason,
            }
        )
    if not mentions:
        # 没有品牌也要留一条空记录，统计时用它做「品类提及率」的分母。
        mentions.append(
            {
                "brand_name": "",
                "is_target": False,
                "rank": None,
                "category_hit": category_hit,
                "excerpt": fallback_excerpt[:180],
                "reason": reason,
            }
        )
    return mentions


async def extract_mentions_batch(
    llm, answers: list[str], targets: list[str], category: str, category_aliases: list[str]
) -> list[list[dict]] | None:
    """一次调用抽取多条答案。返回与 answers 等长的结果，模型不可用或输出非法时返回 None。"""
    if not answers:
        return []
    result = await llm(EXTRACT_SYSTEM, _batch_user(answers, targets, category, category_aliases))
    if not isinstance(result, dict) or result.get("unavailable"):
        return None
    rows = result.get("results")
    if not isinstance(rows, list):
        return None
    by_id = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            index = int(row.get("id"))
        except (TypeError, ValueError):
            continue
        by_id[index] = row
    target_set = set(targets)
    # 品类与别名作为可剥离的词，用于把「维达冰感湿巾」归并到「维达」。
    tokens = [category, *category_aliases]
    output = []
    for index, answer in enumerate(answers, start=1):
        row = by_id.get(index)
        if row is None:
            # 模型漏了某一条时按「没提到品牌」处理，不因此丢掉整批。
            output.append(
                [
                    {
                        "brand_name": "",
                        "is_target": False,
                        "rank": None,
                        "category_hit": False,
                        "excerpt": answer[:180],
                        "reason": "模型未返回该条结果",
                    }
                ]
            )
            continue
        category_hit = bool(row.get("category_hit"))
        reason = str(row.get("reason") or "")
        mentions = row.get("mentions")
        if not isinstance(mentions, list):
            mentions = []
        output.append(_normalize(mentions, target_set, category_hit, reason, answer, tokens))
    return output

