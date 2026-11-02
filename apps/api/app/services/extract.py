"""统计阶段的品牌与位次抽取。

这是通用 GEO，输入的品类和品牌不固定，所以实体识别不能用正则或预设词表，
而是把答案交给内部模型，按固定 JSON 格式抽结构化提及。

**批量处理**：所有样本一次调用完成，不是一条一条问。
160 条样本逐条调用要 160 次请求、好几分钟；打包成一批通常 1–3 次就能完成。

**品牌归一**：同一品牌会有多种写法（「紫鹿」「紫鹿0酒精」），单条答案里看不出来，
抽完后在整个任务范围内再让模型归并一次。
"""

import asyncio
import json
import logging
import re

from app.worker.http_retry import FatalProviderError

logger = logging.getLogger("i2mago.extract")

# 一批多少条答案。按实测：60 条输出的 JSON 约 4 万字，稳定；120 条就必坏。
CHUNK_SIZE = 60
# 同时跑几批。统计是单任务里最慢的一步（3–5 分钟），并行后能压到 1–2 分钟；
# 但内部模型也是要花钱的，批次并发不宜过高，3 批时的瞬时 token 量已经在可控范围。
CHUNK_CONCURRENCY = 3

EXTRACT_SYSTEM = """你是答案解析器。只输出 JSON，不要输出任何其他内容。

给你若干段 AI 对问题的回答（每段有编号），以及这次检测的背景。你要对每一段分别提取提到的品牌或具体产品名，以及它们在推荐里的位次。

输出格式（严格遵守）：
{
  "results": [
    {
      "id": 1,
      "category_hit": true 或 false,
      "mentions": [
        {"brand_name": "品牌或产品名", "rank": 1 或 2 或 3 或 null, "is_target": true 或 false, "excerpt": "原文里出现该品牌的那句话"}
      ]
    }
  ]
}

规则：
- results 必须覆盖输入的每一个编号，id 与输入编号一一对应，不能漏、不能重排。
- brand_name 写品牌本身，不要带属性词、规格词、品类词。原文写「紫鹿0酒精」就填「紫鹿」，
  写「维达冰感湿巾」就填「维达」，写「清风冰感降温湿巾」就填「清风」。
  只有当原文提到的是没有母品牌的独立产品名时才保留全名。
- 同一段回答里同一品牌只出现一次，取最靠前的位次。
- 品类词、成分词、功能词、形容词、动作词、身体部位、时间单位都不算品牌。
- rank 只在回答明确给出有序推荐时才有值（编号列表、第 1/2/3、首选/其次/再次），取 1、2 或 3；同一品牌只取最靠前的一个位次。散文里提到但没有顺序，rank 为 null。
- is_target 为 true 仅当该名字就是目标品牌（含目标品牌的别名和完整产品名）。
- excerpt 用原文，不改写，不超过 120 字。
- 某条回答没有提到任何品牌时，该条的 mentions 为空数组。
- category_hit 判断这条回答是否在讲目标品类。以下都算命中：出现品类名或其同义叫法；
  用带修饰语的说法（「冰感降温去汗湿巾」「电动剃须刀」）；
  只列该品类内品牌或型号的清单式回答（「1. 博朗9系 2. 飞利浦7系」）。
  以下不算：只讲通用方法或原理、只讨论其他品类、声明无法回答。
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


# 品类词里常见的功能修饰。「冰感湿巾」拆开是 功能词「冰感」+ 核心词「湿巾」，
# 答案常写成「冷感湿巾」「冰感降温去汗湿巾」「强调冰感体验的湿巾」，都不是连续整串。
FUNC_WORDS = ("冰感", "凉感", "冷感", "清凉", "降温", "冰凉", "冰爽", "清凉感", "降暑", "解暑")


def _squash(text: str) -> str:
    return re.sub(r"[\s\u3000]+", "", (text or "").lower())


def category_hit_in(text: str, tokens: list[str], window: int = 12) -> bool:
    """品类命中：答案在讲这个品类就算命中。

    两级判定，都是确定性的、可复核的：
    1. 原文出现具体品类或任一别名，直接命中；
    2. 否则看「功能词 + 品类核心词」是否邻近。品类词拆成前段功能词与末两字
       核心词（冰感湿巾 → 冰感 / 湿巾），答案里两者相距不超过 window 字也算命中。
       这一步覆盖「冷感湿巾」「冰感降温去汗湿巾」这类换了修饰语或插入词的写法。
    """
    blob = _squash(text)
    if not blob:
        return False
    keys = [_squash(token) for token in tokens if token]
    for key in keys:
        if len(key) >= 2 and key in blob:
            return True
    cores = {key[-2:] for key in keys if len(key) >= 4}
    funcs = {key[:-2] for key in keys if len(key) >= 4}
    funcs.update(FUNC_WORDS)
    if not cores:
        return False
    for core in cores:
        start = blob.find(core)
        while start >= 0:
            left = max(0, start - window)
            right = min(len(blob), start + len(core) + window)
            if any(func in blob[left:right] for func in funcs):
                return True
            start = blob.find(core, start + 1)
    return False


CONSOLIDATE_SYSTEM = """你是品牌名归一器。只输出 JSON，不要输出其他内容。

给你一批从 AI 答案里抽出来的名字，里面可能有同一个品牌的不同写法：带了属性、规格、口味、品类词，或者只写了品牌名。

输出格式（严格遵守）：
{"mapping": [{"names": ["紫鹿0酒精", "紫鹿冰感湿巾"], "brand": "紫鹿"}]}

规则：
- 只有确实指同一个品牌时才归并。品牌后的属性、规格、品类词要剥掉：
  「紫鹿」「紫鹿0酒精」「紫鹿无酒精」「紫鹿冰感湿巾」都归到「紫鹿」。
- 独立产品线、子品牌、系列名不要并到母品牌。「花王乐而雅」是独立产品线，
  不要并成「花王」；「维达商用」也不并成「维达」。
- 只是同一品牌大小写、空格、全半角差异的，归到其中写法最规范的一个。
- 已经干净的品牌名原样保留，不要为了凑组去合并无关品牌。
- 必须覆盖输入的每一个名字，且每个名字只能出现在一个组里。
- brand 不能为空字符串。
"""


async def consolidate_brand_names(llm, names: list[str], category: str, all_names: dict[str, int]) -> dict[str, str]:
    """让内部模型把同一品牌的不同写法归到一个名字，返回 {原名: 品牌名}。

    单条答案内部看不出「紫鹿」和「紫鹿0酒精」是同一个品牌，必须在整个任务
    范围内做一次语义归一。模型不可用时退回代码规则。
    """
    unique = sorted({(name or "").strip() for name in names if (name or "").strip()})
    if not unique:
        return {}
    if len(unique) == 1:
        return {unique[0]: unique[0]}
    payload = {"category": category, "names": unique}
    result = await llm(CONSOLIDATE_SYSTEM, json.dumps(payload, ensure_ascii=False))
    mapping: dict[str, str] = {}
    if isinstance(result, dict) and not result.get("unavailable"):
        for group in result.get("mapping") or []:
            if not isinstance(group, dict):
                continue
            brand = str(group.get("brand") or "").strip()
            if not brand:
                continue
            for name in group.get("names") or []:
                text = str(name or "").strip()
                if text in unique:
                    mapping[text] = brand
    missing = [name for name in unique if name not in mapping]
    if missing:
        # 模型漏掉的名字用代码规则补，避免归并后名字凭空消失。
        fallback = consolidate_by_affix(missing)
        mapping.update(fallback)
    return mapping


def consolidate_by_affix(names: list[str], max_affix: int = 12) -> dict[str, str]:
    """把同一品牌的多种写法收敛到一个代表名，返回 {原名: 代表名}。

    不靠品类词表——写法和属性组合无穷尽（「紫鹿」「紫鹿0酒精」），
    改用跨样本的名字关系：短名是长名的前缀或后缀时，并到短名。

    例：紫鹿 / 紫鹿0酒精 -> 紫鹿；维达 / 维达冰感湿巾 -> 维达。
    要求短名至少 2 字，且长名多出来的部分不超过 max_affix 字，
    避免把「维达」和一个长句子并到一起。
    """
    unique = []
    seen = set()
    for name in names:
        text = (name or "").strip()
        if text and text not in seen:
            seen.add(text)
            unique.append(text)
    # 短的先当代表，长的再去找它前缀/后缀里已有的代表。
    unique.sort(key=len)
    mapping: dict[str, str] = {}
    for name in unique:
        if name in mapping:
            continue
        mapping[name] = name
    for name in unique:
        if mapping[name] != name:
            continue
        for short in unique:
            if short == name or len(short) < 2 or len(short) >= len(name):
                continue
            if len(name) - len(short) > max_affix:
                continue
            if name.startswith(short) or name.endswith(short):
                mapping[name] = mapping.get(short, short)
                break
    # 代表名本身也可能是别的名字的子串，统一收敛一次。
    for name, rep in list(mapping.items()):
        chain = 0
        while mapping.get(rep, rep) != rep and chain < 5:
            rep = mapping[rep]
            chain += 1
        mapping[name] = rep
    return mapping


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
        name = raw_name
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


async def _extract_once(
    llm, answers: list[str], targets: list[str], category: str, category_aliases: list[str]
) -> list[list[dict]] | None:
    """一次调用抽取这批复述里的所有答案。返回与 answers 等长的结果。"""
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

async def extract_mentions_batch(
    llm, answers: list[str], targets: list[str], category: str, category_aliases: list[str]
) -> list[list[dict]] | None:
    """抽取全部答案的提及，返回与 answers 等长的结果。

    先按整批一次调用（和原来一样，短答案的品类检测仍是一次请求）。
    模型偶尔会吐出非法 JSON——批量一大、输出十几万字时就容易在某些引号上断掉。
    这时把这一批拆成两半各自重试，直到每条能解析；拆到单条还失败才算这一步失败。
    拆分后每组独立编号、结果按顺序拼回，所以顺序与 answers 一致。
    """
    if not answers:
        return []

    # 超过这个条数就直接切批发，不要先赌一次整批：120 条一次性送出去，
    # 输出十几万字，模型基本都会在某个引号上吐坏，白等三四分钟才走二分。
    if len(answers) > CHUNK_SIZE:
        parts = [answers[start : start + CHUNK_SIZE] for start in range(0, len(answers), CHUNK_SIZE)]
        logger.info(
            "答案 %d 条，按 %d 条一批分 %d 批，并发 %d",
            len(answers), CHUNK_SIZE, len(parts), min(CHUNK_CONCURRENCY, len(parts)),
        )
        gate = asyncio.Semaphore(CHUNK_CONCURRENCY)

        async def one(part: list[str]) -> list[list[dict]] | None:
            async with gate:
                return await extract_mentions_batch(llm, part, targets, category, category_aliases)

        # gather 保证返回顺序与 parts 一致，所以拼回来仍然和 answers 对齐。
        chunks = await asyncio.gather(*(one(part) for part in parts))
        if any(chunk is None for chunk in chunks):
            return None
        return [row for chunk in chunks for row in chunk or []]

    async def run(part: list[str]) -> list[list[dict]] | None:
        try:
            return await _extract_once(llm, part, targets, category, category_aliases)
        except FatalProviderError as exc:
            if exc.code != "invalid_json" or len(part) < 2:
                raise
            mid = len(part) // 2
            logger.warning("抽取返回非法 JSON，拆成 %d + %d 条重试", mid, len(part) - mid)
            left = await run(part[:mid])
            right = await run(part[mid:])
            return left + right

    return await run(answers)
