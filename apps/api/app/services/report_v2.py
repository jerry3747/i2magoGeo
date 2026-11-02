"""诊断报告的第二层数据：指标口径、竞品、平台、信源，以及给报告用的洞察。

报告页要的是「一页能开会」的东西，所以这里把样本重新按报告口径聚合：

- 可见度：目标出现在多少条答案里（覆盖面）
- 推荐度：目标进了多少条「有明确位次」的推荐名单（强度）
- 信源占比：目标相关的引用条目占全部引用的比例
- Top1/Top3/Top5：目标排在相应位次的答案占比

打标（域名 → 平台、竞品 → 是否同行）和洞察文字都交给内部模型，模型不可用时
退回代码规则，报告不会因为这一步失败而空着。
"""

import json
import logging
import re
from urllib.parse import urlparse

from app.models import utcnow

logger = logging.getLogger("i2mago.report_v2")

# 常见域名兜底映射。模型不可用时至少能把知乎、小红书这类认出来。
KNOWN_DOMAINS = {
    "zhihu.com": ("知乎", "ugc"),
    "xiaohongshu.com": ("小红书", "ugc"),
    "douyin.com": ("抖音", "ugc"),
    "bilibili.com": ("B站", "ugc"),
    "baijiahao.baidu.com": ("百家号", "media"),
    "sohu.com": ("搜狐号", "media"),
    "163.com": ("网易号", "media"),
    "qq.com": ("腾讯内容", "media"),
    "toutiao.com": ("今日头条", "media"),
    "smzdm.com": ("什么值得买", "ugc"),
    "baike.baidu.com": ("百度百科", "encyclopedia"),
    "baike.sogou.com": ("搜狗百科", "encyclopedia"),
    "baike.com": ("互动百科", "encyclopedia"),
    "wikipedia.org": ("维基百科", "encyclopedia"),
    "gmw.cn": ("光明网", "media"),
    "dahenews.cn": ("大河网", "media"),
    "jd.com": ("京东", "commerce"),
    "taobao.com": ("淘宝", "commerce"),
    "tmall.com": ("天猫", "commerce"),
    "qcc.com": ("企查查", "directory"),
    "tianyancha.com": ("天眼查", "directory"),
    "qixin.com": ("启信宝", "directory"),
    "jobui.com": ("职友集", "directory"),
    "zhipin.com": ("BOSS直聘", "directory"),
    "liepin.com": ("猎聘", "directory"),
    "maigoo.com": ("买购网", "directory"),
}

# 域名换成中文名后残下的子域名前缀：wglj.广州市政府官网、m.互动百科。
# 只抹「后面紧跟中文」的那一段，不会误伤 V2EX 这类纯英文名。
_SUBDOMAIN_PREFIX = re.compile(r"\b(?:[a-z0-9][a-z0-9\-]*\.)+(?=[\u4e00-\u9fff])")


def _pct(num: int, den: int) -> float:
    if not den:
        return 0.0
    return round(num * 100 / den, 1)


def domain_of(url: str) -> str:
    try:
        host = urlparse(url or "").hostname or ""
    except ValueError:
        return ""
    host = host.lower()
    return host[4:] if host.startswith("www.") else host


def _label(domain: str) -> tuple[str, str]:
    for suffix, label in KNOWN_DOMAINS.items():
        if domain == suffix or domain.endswith("." + suffix):
            return label
    return ("其他站点", "other")


def _relabel_domains(value, names: dict[str, str]):
    """把洞察里出现的域名换成人能直接读的平台名。

    按长度倒序替换：先换 post.m.smzdm.com，再换 smzdm.com，否则前者会被后者
    切成「post.m.什么值得买」。换完再抹掉残下的子域名前缀——映射表只认主域，
    wglj.gz.gov.cn 会剩成「wglj.广州市政府官网」。
    """
    if isinstance(value, str):
        for domain in sorted(names, key=len, reverse=True):
            if domain in value:
                value = value.replace(domain, names[domain])
        return _SUBDOMAIN_PREFIX.sub("", value)
    if isinstance(value, list):
        return [_relabel_domains(item, names) for item in value]
    if isinstance(value, dict):
        return {key: _relabel_domains(item, names) for key, item in value.items()}
    return value


def _mentioned(sample: dict) -> bool:
    return any(item.get("is_target") for item in sample.get("mentions") or [])


def _target_rank(sample: dict):
    ranks = [item.get("rank") for item in sample.get("mentions") or [] if item.get("is_target")]
    ranks = [rank for rank in ranks if isinstance(rank, int) and rank > 0]
    return min(ranks) if ranks else None


def compute(samples: list[dict], questions: list[dict]) -> dict:
    """按报告口径重新聚合样本。纯计算，不调模型。"""
    answers = len(samples)
    mentioned = [s for s in samples if _mentioned(s)]
    ranked = [s for s in samples if _target_rank(s) is not None]

    top1 = sum(1 for s in samples if _target_rank(s) == 1)
    top3 = sum(1 for s in samples if (_target_rank(s) or 99) <= 3)
    top5 = sum(1 for s in samples if (_target_rank(s) or 99) <= 5)

    total_cites = sum(len(s.get("citations") or []) for s in samples)
    target_cites = sum(len(s.get("citations") or []) for s in mentioned)

    # 平台维度
    providers: dict[str, dict] = {}
    for sample in samples:
        name = sample.get("provider") or ""
        bucket = providers.setdefault(
            name,
            {
                "name": name,
                "answers": 0,
                "mentioned": 0,
                "ranked": 0,
                "top1": 0,
                "top3": 0,
                "top5": 0,
                "ranks": [],
                "cites": 0,
                "sources": set(),
                "domains": {},
            },
        )
        bucket["answers"] += 1
        if _mentioned(sample):
            bucket["mentioned"] += 1
        rank = _target_rank(sample)
        if rank is not None:
            bucket["ranked"] += 1
            bucket["ranks"].append(rank)
            if rank == 1:
                bucket["top1"] += 1
            if rank <= 3:
                bucket["top3"] += 1
            if rank <= 5:
                bucket["top5"] += 1
        for cite in sample.get("citations") or []:
            bucket["cites"] += 1
            domain = domain_of(cite.get("url") or "")
            if domain:
                bucket["sources"].add(domain)
                bucket["domains"][domain] = bucket["domains"].get(domain, 0) + 1
    platform_rows = []
    for row in providers.values():
        platform_rows.append(
            {
                "name": row["name"],
                "answers": row["answers"],
                "visibility": _pct(row["mentioned"], row["answers"]),
                "recommend": _pct(row["ranked"], row["answers"]),
                "top1": _pct(row["top1"], row["answers"]),
                "top3": _pct(row["top3"], row["answers"]),
                "top5": _pct(row["top5"], row["answers"]),
                "avg_rank": round(sum(row["ranks"]) / len(row["ranks"]), 1) if row["ranks"] else None,
                "cites": row["cites"],
                "sources": len(row["sources"]),
                "source_share": _pct(row["cites"], total_cites),
                "_domains": row["domains"],
            }
        )
    # 页面按可见度从高到低读，指标本身不受顺序影响。
    platforms = sorted(platform_rows, key=lambda item: -item["visibility"])

    # 维度：和平台一样要能看全六项核心指标，报告 05 的多维分析直接用它。
    clusters: dict[str, dict] = {}
    for sample in samples:
        name = sample.get("cluster") or "未分类"
        bucket = clusters.setdefault(
            name,
            {
                "name": name,
                "answers": 0,
                "mentioned": 0,
                "ranked": 0,
                "top1": 0,
                "top3": 0,
                "top5": 0,
                "ranks": [],
                "cites": 0,
                "target_cites": 0,
                "leaders": {},
            },
        )
        bucket["answers"] += 1
        cited = len(sample.get("citations") or [])
        bucket["cites"] += cited
        if _mentioned(sample):
            bucket["mentioned"] += 1
            bucket["target_cites"] += cited
        rank = _target_rank(sample)
        if rank is not None:
            bucket["ranked"] += 1
            bucket["ranks"].append(rank)
            if rank == 1:
                bucket["top1"] += 1
            if rank <= 3:
                bucket["top3"] += 1
            if rank <= 5:
                bucket["top5"] += 1
        # 该维度里谁在占位：只算非目标的品牌。
        for item in sample.get("mentions") or []:
            brand = (item.get("brand_name") or "").strip()
            if brand and not item.get("is_target"):
                bucket["leaders"][brand] = bucket["leaders"].get(brand, 0) + 1

    dimensions = [
        {
            "name": row["name"],
            "answers": row["answers"],
            "visibility": _pct(row["mentioned"], row["answers"]),
            "recommend": _pct(row["ranked"], row["answers"]),
            "source_share": _pct(row["target_cites"], row["cites"]),
            "top1": _pct(row["top1"], row["answers"]),
            "top3": _pct(row["top3"], row["answers"]),
            "top5": _pct(row["top5"], row["answers"]),
            "avg_rank": round(sum(row["ranks"]) / len(row["ranks"]), 1) if row["ranks"] else None,
            "leaders": [
                brand
                for brand, _count in sorted(row["leaders"].items(), key=lambda kv: -kv[1])[:2]
            ],
        }
        for row in clusters.values()
    ]
    dimensions.sort(key=lambda item: item["visibility"])

    # 竞品
    brands: dict[str, dict] = {}
    for sample in samples:
        seen: set[str] = set()
        for item in sample.get("mentions") or []:
            name = (item.get("brand_name") or "").strip()
            if not name or item.get("is_target") or name in seen:
                continue
            seen.add(name)
            bucket = brands.setdefault(
                name,
                {"brand": name, "answers": 0, "ranked": 0, "top1": 0, "top3": 0, "top5": 0, "ranks": [], "cites": 0},
            )
            bucket["answers"] += 1
            rank = item.get("rank")
            if isinstance(rank, int) and rank > 0:
                bucket["ranked"] += 1
                bucket["ranks"].append(rank)
                if rank == 1:
                    bucket["top1"] += 1
                if rank <= 3:
                    bucket["top3"] += 1
                if rank <= 5:
                    bucket["top5"] += 1
    # 竞品的信源占比：出现在「提及该品牌答案」里的引用 ÷ 全部引用
    competitor_cites: dict[str, int] = {}
    for sample in samples:
        names = {
            (item.get("brand_name") or "").strip()
            for item in sample.get("mentions") or []
            if (item.get("brand_name") or "").strip() and not item.get("is_target")
        }
        for name in names:
            competitor_cites[name] = competitor_cites.get(name, 0) + len(sample.get("citations") or [])
    competitors = [
        {
            "brand": row["brand"],
            "answers": row["answers"],
            "visibility": _pct(row["answers"], answers),
            "recommend": _pct(row["ranked"], answers),
            "source_share": _pct(competitor_cites.get(row["brand"], 0), total_cites),
            "top1": _pct(row["top1"], answers),
            "top3": _pct(row["top3"], answers),
            "top5": _pct(row["top5"], answers),
            "avg_rank": round(sum(row["ranks"]) / len(row["ranks"]), 1) if row["ranks"] else None,
        }
        for row in brands.values()
    ]
    competitors.sort(key=lambda item: (-item["answers"], item["avg_rank"] or 99))

    # 信源：按域名聚合，同时记下「出现在提及目标的答案里」的次数与各竞品占比
    top_competitors = [row["brand"] for row in competitors[:5]]
    sources: dict[str, dict] = {}
    for sample in samples:
        is_target_answer = _mentioned(sample)
        names = {
            (item.get("brand_name") or "").strip()
            for item in sample.get("mentions") or []
            if (item.get("brand_name") or "").strip() in top_competitors
        }
        seen_domain: set[str] = set()
        for cite in sample.get("citations") or []:
            domain = domain_of(cite.get("url") or "")
            if not domain or domain in seen_domain:
                continue
            seen_domain.add(domain)
            row = sources.setdefault(
                domain, {"domain": domain, "count": 0, "target": 0, "competitors": {}, "providers": set()}
            )
            row["count"] += 1
            row["providers"].add(sample.get("provider") or "")
            if is_target_answer:
                row["target"] += 1
            for name in names:
                row["competitors"][name] = row["competitors"].get(name, 0) + 1
    source_rows = []
    for row in sources.values():
        platform, kind = _label(row["domain"])
        cited_by = sorted(name for name in row["providers"] if name)
        source_rows.append(
            {
                "domain": row["domain"],
                "platform": platform,
                "type": kind,
                "count": row["count"],
                # 被几个平台引用过。一个平台只引到一两次，说明该信源在检索链路里
                # 只是偶发可达，和「内容缺失、值得补」是两件事。
                "platform_count": len(cited_by),
                "providers": cited_by,
                "target": row["target"],
                "target_ratio": _pct(row["target"], row["count"]),
                "competitors": [
                    {"brand": name, "count": row["competitors"].get(name, 0), "ratio": _pct(row["competitors"].get(name, 0), row["count"])}
                    for name in top_competitors
                ],
            }
        )
    source_rows.sort(key=lambda item: -item["count"])

    unique_urls = {
        (cite.get("url") or "").strip()
        for sample in samples
        for cite in sample.get("citations") or []
        if (cite.get("url") or "").strip()
    }

    return {
        "generated_at": utcnow().isoformat(),
        "answers": answers,
        "questions": len(questions),
        "metrics": {
            "visibility": _pct(len(mentioned), answers),
            "recommend": _pct(len(ranked), answers),
            "source_share": _pct(target_cites, total_cites),
            "top1": _pct(top1, answers),
            "top3": _pct(top3, answers),
            "top5": _pct(top5, answers),
            "answers": answers,
        },
        "overview": {
            "answers": answers,
            "questions": len(questions),
            "platforms": len(platforms),
            "competitors": len(competitors),
            "sources": len(unique_urls),
            "domains": len(source_rows),
            "integrity": _pct(answers, answers),
        },
        "platforms": platforms,
        "dimensions": dimensions,
        "competitors": competitors[:10],
        "competitor_total": len(competitors),
        "sources": source_rows[:12],
        "source_total": len(source_rows),
        # 全部域名留给 enrich 打标后再按平台聚合，页面只需要平台维度。
        "_sources_all": source_rows,
        "top_competitors": top_competitors,
        "_llm_input": {
            # 打标范围给到前 60 个域名，覆盖绝大多数引用；剩下的长尾归到「其他站点」。
            # platform_count 是判断信源可达性的关键：只有 1 个平台引到一两次，
            # 和「多个平台反复引用」是两种完全不同的东西。
            # target / target_ratio / competitor_max 用来判断「这个信源抓得到、但里面
            # 没有我们」——那才是真正能争取的缺口；只给 count 会把「抓不到」误判成缺口。
            "domains": [
                {
                    "domain": row["domain"],
                    # 报告里的信源一律用中文名（图表就是这么显示的），模型照着写，
                    # 就不会把域名直接抄进洞察文案。
                    "platform": row["platform"],
                    "count": row["count"],
                    "platform_count": row["platform_count"],
                    "target": row["target"],
                    "target_ratio": row["target_ratio"],
                    "competitor_max": max([item["count"] for item in row["competitors"]] or [0]),
                }
                for row in source_rows[:60]
            ],
            "competitors": top_competitors,
        },
    }


def _fallback_narrative(data: dict, target: str) -> dict:
    metrics = data["metrics"]
    best = data["platforms"][0] if data["platforms"] else {"name": "—", "visibility": 0}
    worst = data["platforms"][-1] if data["platforms"] else {"name": "—", "visibility": 0}
    leader = data["competitors"][0]["brand"] if data["competitors"] else "—"
    return {
        "overview": f"{target} 在 {data['overview']['answers']} 条答案中的可见度为 {metrics['visibility']}%，Top3 占比 {metrics['top3']}%。",
        "competition": {
            "status": f"被提及最多的是 {leader}，目标品牌在 {best['name']} 的可见度最高（{best['visibility']}%）。",
            "focus": ["补齐可见度最低的维度", f"研究 {best['name']} 上被引用的信源类型"],
        },
        "platform": {
            "best": f"{best['name']}（可见度 {best['visibility']}%）",
            "eco": f"{best['name']} 与 {worst['name']} 的可见度相差 {round(best['visibility'] - worst['visibility'], 1)} 个百分点。",
            "advice": f"优先在 {worst['name']} 补齐可被引用的内容。",
        },
        "source": {
            "strength": f"当前共引用 {data['overview']['sources']} 条信源，覆盖 {data['overview']['domains']} 个站点。",
            "opportunity": "高价值信源（百科、行业媒体、专业测评）尚未出现，建议优先补齐。",
        },
        "diagnosis": {
            "challenge": f"可见度 {metrics['visibility']}%，距离可被稳定推荐仍有差距。",
            "opportunity": f"Top3 占比 {metrics['top3']}%，提升位次比扩大覆盖更快见效。",
        },
        "strategy": {
            "short": "先补齐可见度最低的维度，每个维度至少一篇可被引用的清单页。",
            "mid": "进入行业媒体与专业测评的信源池，争取被引用。",
            "long": "沉淀方法论与案例，成为该维度被 AI 优先引用的来源。",
            "source_layout": "优先攻行业媒体与专业测评站点。",
            "moat": "把可核验的案例与方法论做成可被引用的结构化内容。",
            "benchmark": "从「被提到」走向「被当作判断标准」。",
        },
    }


async def enrich(db, task_id, llm, target: str, questions: list[dict]) -> dict:
    """算出报告的第二层数据（指标、竞品、平台、信源、洞察）。

    只依赖 task_id，不依赖报告行——这样可以在落库前就算完，避免出现
    「报告已生成但新版数据还没写进去」的空窗。
    """
    from app.models import Mention, Query, Sample

    rows = db.query(Sample).filter(Sample.task_id == task_id, Sample.status == "succeeded").all()
    # 问题集按任务的 query_set 取，一次查完，避免逐条查。
    from app.models import Task

    queries: dict = {}
    task = db.get(Task, task_id)
    if task and task.query_set_id:
        queries = {row.id: row for row in db.query(Query).filter(Query.query_set_id == task.query_set_id).all()}

    sample_ids = [row.id for row in rows]
    mentions: dict = {}
    if sample_ids:
        for mention in db.query(Mention).filter(Mention.sample_id.in_(sample_ids)).all():
            mentions.setdefault(mention.sample_id, []).append(
                {"brand_name": mention.brand_name, "is_target": mention.is_target, "rank": mention.rank}
            )

    samples = [
        {
            "provider": row.provider,
            "cluster": queries[row.query_id].cluster if row.query_id in queries else "未分类",
            "citations": row.citations or [],
            "mentions": mentions.get(row.id, []),
        }
        for row in rows
    ]

    data = compute(samples, questions)
    llm_input = {
        "target": target,
        "metrics": data["metrics"],
        "platforms": data["platforms"],
        "dimensions": data["dimensions"],
        "competitors": data["competitors"][:5],
        "sources": data["_llm_input"]["domains"],
        "questions": [q.get("text") for q in questions[:8]],
    }
    source_rows = data.pop("_sources_all", [])
    data.pop("_llm_input", None)

    labels: dict = {}
    narrative = None
    try:
        from app.worker.llm import load_report_insight_prompt

        raw = await llm(load_report_insight_prompt(), json.dumps(llm_input, ensure_ascii=False))
        if isinstance(raw, dict) and not raw.get("unavailable"):
            labels = {
                "sources": {
                    str(item.get("domain") or ""): {
                        "platform": str(item.get("platform") or "").strip(),
                        "type": str(item.get("type") or "other").strip(),
                    }
                    for item in raw.get("source_labels") or []
                    if item.get("domain")
                },
                "competitors": {
                    str(item.get("brand") or ""): {
                        "peer": bool(item.get("peer")),
                        "type": str(item.get("type") or "unclear").strip(),
                    }
                    for item in raw.get("competitor_labels") or []
                    if item.get("brand")
                },
            }
            candidate = raw.get("narrative") or {}
            if isinstance(candidate, dict) and candidate.get("overview"):
                narrative = candidate
    except Exception as exc:  # 洞察失败不影响报告主体
        logger.warning("报告洞察生成失败，用规则兜底：%s", exc)

    for row in data["sources"]:
        patch = labels.get("sources", {}).get(row["domain"])
        if patch and patch.get("platform"):
            row["platform"] = patch["platform"]
            row["type"] = patch["type"]
    for row in source_rows:
        patch = labels.get("sources", {}).get(row["domain"])
        if patch and patch.get("platform"):
            row["platform"] = patch["platform"]
            row["type"] = patch["type"]

    # 洞察文案里的信源统一换成人看的平台名。模型写的是 post.smzdm.com 这种域名，
    # 图表用的是「什么值得买」——同一份报告两套叫法，读起来对不上。这里按最终
    # 定名改写，长尾站点保留原样（「其他站点」没有信息量，改完反而更看不懂）。
    if narrative:
        names = {
            row["domain"]: row["platform"]
            for row in source_rows
            if row.get("platform") and row["platform"] != "其他站点"
        }
        if names:
            narrative = _relabel_domains(narrative, names)

    # 平台内部的信源分布：该平台的引用来自哪些信源平台，取前十。
    domain_platform = {row["domain"]: row["platform"] for row in source_rows}
    for row in data["platforms"]:
        counts = row.pop("_domains", {}) or {}
        aggregate: dict[str, int] = {}
        for domain, count in counts.items():
            label = domain_platform.get(domain) or _label(domain)[0]
            aggregate[label] = aggregate.get(label, 0) + count
        total = sum(aggregate.values()) or 1
        # 长尾站点排到最后，别让它压住能用来做决策的具体平台。
        ordered = sorted(
            aggregate.items(),
            key=lambda kv: (kv[0] in {"其他站点", "长尾站点"}, -kv[1]),
        )
        row["source_top"] = [
            {"platform": name, "count": count, "ratio": _pct(count, total)}
            for name, count in ordered[:10]
        ]

    # 按平台聚合（同一平台下多个域名合并），页面看的是平台维度。
    platforms: dict[str, dict] = {}
    for row in source_rows:
        key = row["platform"]
        bucket = platforms.setdefault(
            key,
            {"platform": key, "type": row["type"], "count": 0, "target": 0, "competitors": {}},
        )
        bucket["count"] += row["count"]
        bucket["target"] += row["target"]
        for item in row["competitors"]:
            bucket["competitors"][item["brand"]] = bucket["competitors"].get(item["brand"], 0) + item["count"]
    data["source_platforms"] = sorted(
        [
            {
                "platform": row["platform"],
                "type": row["type"],
                "count": row["count"],
                "target_ratio": _pct(row["target"], row["count"]),
                "competitors": [
                    {
                        "brand": brand,
                        "count": count,
                        "ratio": _pct(count, row["count"]),
                    }
                    for brand, count in sorted(row["competitors"].items(), key=lambda kv: -kv[1])
                ],
            }
            for row in platforms.values()
        ],
        # 长尾站点放最后，避免它靠条数压住具体平台。
        key=lambda item: (item["platform"] in {"其他站点", "长尾站点"}, -item["count"]),
    )
    for row in data["competitors"]:
        patch = labels.get("competitors", {}).get(row["brand"])
        row["peer"] = (patch or {}).get("peer") if patch else None
        row["type"] = (patch or {}).get("type") if patch else "unclear"

    data["narrative"] = narrative or _fallback_narrative(data, target)
    data["labelled"] = bool(narrative)
    return data
