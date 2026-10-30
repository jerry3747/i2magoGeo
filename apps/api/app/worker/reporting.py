"""按模板写报告。指标的分子分母与报告规格一致。"""

import logging

logger = logging.getLogger("i2mago.reporting")
from app.config import get_settings
from app.models import Mention, Query, QuerySet, Report, Sample, Task, utcnow
from app.quota import settle
from app.services.metrics import brand_metrics, category_metrics, delta_points


def enabled_platform_names() -> list[str]:
    """本次启用的平台。关掉的平台不计入「样本不足」判定。"""
    return get_settings().platform_names


def _valid_samples(db, task: Task) -> list[dict]:
    rows = (
        db.query(Sample, Query)
        .join(Query, Query.id == Sample.query_id)
        .filter(Sample.task_id == task.id, Sample.status == "succeeded")
        .all()
    )
    samples = []
    for sample, query in rows:
        mentions = db.query(Mention).filter(Mention.sample_id == sample.id).all()
        category_hit = any(item.category_hit for item in mentions) if mentions else False
        reason = next((item.reason for item in mentions if item.reason), "")
        samples.append(
            {
                "id": str(sample.id),
                "query_id": str(query.id),
                "provider": sample.provider,
                "cluster": query.cluster,
                "intent": query.intent,
                "funnel_stage": query.funnel_stage,
                "question": query.text,
                "angle": query.desired_mention_angle,
                "proofs": query.proof_points or [],
                "sources": query.content_sources or [],
                "citations": sample.citations or [],
                "search_queries": list(sample.search_queries or []),
                "search_rounds": int(sample.search_rounds or 0),
                "category_hit": category_hit,
                "reason": reason,
                "mentions": [
                    {"brand_name": item.brand_name, "is_target": item.is_target, "rank": item.rank, "excerpt": item.excerpt}
                    for item in mentions
                ],
            }
        )
    return samples


def _slices(samples: list[dict], template: str) -> dict:
    metric = brand_metrics if template == "brand" else category_metrics

    def pack(key: str) -> list[dict]:
        values = []
        seen = []
        for sample in samples:
            if sample.get(key) and sample[key] not in seen:
                seen.append(sample[key])
        for value in seen:
            group = [sample for sample in samples if sample.get(key) == value]
            item = {"name": value, "metrics": metric(group)}
            if key == "cluster" and group:
                item["angle"] = group[0].get("angle") or ""
                item["sources"] = group[0].get("sources") or []
                item["proofs"] = group[0].get("proofs") or []
            if key == "provider" and group:
                # 这个平台平均搜几轮、用几个词、多少比例的样本真的触发了检索。
                searched = [row for row in group if row.get("search_rounds")]
                item["search"] = {
                    "rounds": round(sum(row.get("search_rounds") or 0 for row in group) / len(group), 1),
                    "queries": round(sum(len(row.get("search_queries") or []) for row in group) / len(group), 1),
                    "searched_ratio": round(len(searched) / len(group), 3),
                }
            values.append(item)
        return values

    return {"providers": pack("provider"), "clusters": pack("cluster"), "intents": pack("intent"), "stages": pack("funnel_stage")}


def _search_trace(samples: list[dict]) -> list[dict]:
    """按维度汇总模型实际用过的检索词。

    GEO 最有说服力的一条证据：AI 搜的那些词里，压根没有你。所以这里保留原话，
    只做计数，不改写。
    """
    buckets: dict[str, dict[str, int]] = {}
    order: list[str] = []
    for sample in samples:
        dimension = sample.get("cluster") or ""
        if dimension not in buckets:
            buckets[dimension] = {}
            order.append(dimension)
        for query in sample.get("search_queries") or []:
            text = str(query or "").strip()
            if text:
                buckets[dimension][text] = buckets[dimension].get(text, 0) + 1
    trace = []
    for dimension in order:
        counted = buckets[dimension]
        top = sorted(counted.items(), key=lambda item: (-item[1], item[0]))[:8]
        if not top:
            continue
        trace.append(
            {
                "dimension": dimension,
                "queries": [{"text": text, "count": count} for text, count in top],
                "total": sum(counted.values()),
            }
        )
    return trace


def _evidence(samples: list[dict], template: str) -> list[dict]:
    def mentioned(sample: dict) -> bool:
        return any(item.get("is_target") for item in sample["mentions"])

    ordered = sorted(samples, key=lambda sample: (mentioned(sample) if template == "brand" else sample.get("category_hit"), sample["provider"]))
    items = []
    for sample in ordered[:12]:
        excerpt = ""
        for mention in sample["mentions"]:
            if mention.get("excerpt"):
                excerpt = mention["excerpt"]
                break
        items.append(
            {
                "question": sample["question"],
                "provider": sample["provider"],
                "excerpt": excerpt,
                "citations": sample["citations"],
                "category_hit": sample["category_hit"],
                "reason": sample["reason"],
            }
        )
    return items


# 各维度的内容方向与发布渠道。建议不是一句模板，而是给出能落地的三件事：
# 内容方向、选题（直接用该维度下真实的问题）、发布平台。
DIMENSION_PLAN = {
    "购物推荐": {
        "direction": "把检测对象写进第三方横评、年度榜单和同价位对比，标题带具体品类与选购维度。",
        "channels": "什么值得买、知乎好物推荐、小红书、京东/淘宝内容频道",
    },
    "场景方案": {
        "direction": "做场景化选购清单：人群 + 时间 + 地点 + 该买什么，把产品放进「这个场景要买哪几件」。",
        "channels": "知乎、小红书、B站图文、公众号",
    },
    "问题解决": {
        "direction": "按痛点各写一篇解决方案：先说清楚这种情况为什么会难受、有哪几类解法，再把产品作为其中一类解法给出，文末落到买什么。",
        "channels": "知乎问答、小红书、公众号、B站图文",
    },
    "品类认知": {
        "direction": "写品类入门与选购框架：分哪几类、有哪些形态规格、价格区间、和相邻品类的边界，把品牌放在类型介绍里而不是硬广。",
        "channels": "知乎、什么值得买、公众号、官网选购指南",
    },
    "产品使用": {
        "direction": "按顾虑点各写一篇：孕妇/宝宝/敏感肌/生理期能不能用，先给判断依据（适用人群与禁忌），再给符合条件的产品清单。",
        "channels": "知乎问答、小红书、公众号、电商详情页 FAQ",
    },
    # 品牌检测的四个维度：问的是「想找这家公司/这个牌子时会不会想到它」。
    "区域榜单": {
        "direction": "按城市与省份出本地行业榜单内容，标题直接写「广州十大品牌营销公司」这类地名+行业+榜单的结构，让地域问法能召回。",
        "channels": "本地媒体、知乎、公众号、行业协会与商会渠道",
    },
    "行业实力": {
        "direction": "做行业实力向的内容（团队规模、方法论、代表案例拆解），进入「行业里哪几家比较强」这类回答的名单位置。",
        "channels": "知乎、垂直行业媒体、公众号、行业白皮书",
    },
    "业务匹配": {
        "direction": "按典型需求各写一篇（新品牌上市、预算有限、单一平台投放），把公司放进该需求的推荐名单与做法里。",
        "channels": "知乎、公众号、小红书、行业社群",
    },
}
DEFAULT_PLAN = {
    "direction": "围绕该主题补充可被检索引用的内容，并在其中出现具体品类名与产品名。",
    "channels": "知乎、小红书、什么值得买",
}

DIMENSION_ADVICE = {
    "购物推荐": {
        "cause": "AI 在这类问题上会直接给品牌清单，能不能进清单取决于有没有被榜单、横评、测评反复引用。",
        "action": "优先进入第三方测评合集、年度榜单和同价位横评，标题与正文都带具体品类名和选购维度（成分、含液量、适用人群）。",
    },
    "场景方案": {
        "cause": "场景题容易被答成通用降温或防暑方法，AI 只讲怎么做、不列产品，品牌自然缺席。",
        "action": "写场景化选购内容（人群 + 时间 + 地点 + 该买什么），把产品放进「这个场景需要买哪几件」的清单里，而不是只讲原理。",
    },
    "问题解决": {
        "cause": "痛点类问题 AI 容易只讲解决办法、不列具体产品，品牌自然出现在不了答案里。",
        "action": "把每个痛点的解决方案写成「为什么难受 + 有哪几类解法 + 具体买什么」，让产品作为一类解法出现在清单里。",
    },
    "品类认知": {
        "cause": "品类认知题 AI 给的是分类、规格和价格区间，不谈具体产品，品牌很难被提及。",
        "action": "做品类入门内容（分类、形态规格、价格区间、与相邻品类的边界），把品牌作为某一类型的代表写进类型介绍。",
    },
    "产品使用": {
        "cause": "能不能用这类问题 AI 先给适用人群和禁忌说明，只有在「符合条件的产品」段落才会提到品牌。",
        "action": "针对每个顾虑点准备可核实的适用说明（人群、时期、使用限制），并在同一页面给出符合条件的产品清单。",
    },
}
DEFAULT_ADVICE = {
    "cause": "这类问题下品牌整体缺席。",
    "action": "围绕该主题补充可被检索引用的内容，并在其中出现具体品类名与产品名。",
}


def _opportunities(samples: list[dict]) -> list[dict]:
    """机会清单：检测对象缺席或提及很弱的问题，以及这些问题里谁赢了。

    「缺席」是一条都没提；「微弱」是目标出现的样本不到这个问题的三分之一。
    这才是可直接动手的地方——AI 在这个问题下列了别人，把你漏掉或弱化了。
    """
    by_query: dict[str, dict] = {}
    for sample in samples:
        bucket = by_query.setdefault(sample["query_id"], {"question": sample["question"], "cluster": sample["cluster"], "samples": []})
        bucket["samples"].append(sample)
    gaps = []
    for bucket in by_query.values():
        rows = bucket["samples"]
        target_hits = sum(
            1 for sample in rows if any(item.get("is_target") for item in sample["mentions"])
        )
        rate = target_hits / len(rows) if rows else 0
        if rate >= 0.34:
            continue
        leaders: dict[str, int] = {}
        for sample in rows:
            for item in sample["mentions"]:
                name = (item.get("brand_name") or "").strip()
                if name and not item.get("is_target"):
                    leaders[name] = leaders.get(name, 0) + 1
        leaders_sorted = sorted(leaders.items(), key=lambda item: -item[1])
        gaps.append(
            {
                "question": bucket["question"],
                "cluster": bucket["cluster"],
                "providers": len(rows),
                "target_hits": target_hits,
                "state": "缺席" if target_hits == 0 else "微弱",
                "leaders": [name for name, _ in leaders_sorted[:3]],
            }
        )
    gaps.sort(key=lambda gap: (gap["target_hits"], gap["question"]))
    return gaps


def _advice(slices: dict, queries: list[dict]) -> list[dict]:
    """只针对真实缺口给建议，并落到内容规划：内容方向、选题、发布渠道。

    选题直接取该维度下真实的问题，渠道按维度给。达标就不写，全部达标给整体结论。
    """
    clusters = slices.get("clusters") or []
    BENCH_MARK = 0.6
    MIN_DEN = 6

    topics: dict[str, list[str]] = {}
    for q in queries or []:
        topics.setdefault(str(q["cluster"]), []).append(str(q["text"]))

    def box_of(metrics: dict) -> dict:
        # 优先看检测对象本身；没有目标就看品类提及率。
        return (
            metrics.get("target_mention")
            or metrics.get("brand_mention")
            or metrics.get("category_mention")
            or {}
        )

    rows = []
    for item in clusters:
        metrics = item["metrics"]
        box = box_of(metrics)
        den = box.get("den", 0)
        if not den or den < MIN_DEN:
            continue
        rows.append({
            "name": item["name"],
            "rate": box["num"] / den,
            "num": box["num"],
            "den": den,
            "top1": (metrics.get("top1") or {}).get("num", 0),
            "top3": (metrics.get("top3") or {}).get("num", 0),
            "metrics": metrics,
        })
    rows.sort(key=lambda r: r["rate"])

    advice: list[dict] = []
    for row in rows:
        if row["rate"] >= BENCH_MARK:
            continue
        gap = max(1, round((BENCH_MARK - row["rate"]) * row["den"]))
        label = "目标提及" if row["metrics"].get("target_mention") else "提及"
        plan = DIMENSION_PLAN.get(row["name"], DEFAULT_PLAN)
        topics_here = topics.get(row["name"], [])[:4]
        advice.append(
            {
                "cluster": row["name"],
                "text": (
                    f"「{row['name']}」{label} {row['num']}/{row['den']}（{row['rate'] * 100:.0f}%），"
                    f"离基准 60% 还差约 {gap} 条答案。Top1 命中 {row['top1']} 次、Top3 命中 {row['top3']} 次。"
                ),
                "direction": plan["direction"],
                "channels": plan["channels"],
                "topics": topics_here,
                "needs_evidence": False,
            }
        )

    if not advice:
        best = max(rows, key=lambda r: r["rate"], default=None)
        names = "、".join(f"「{r['name']}」{r['rate'] * 100:.0f}%" for r in rows) if rows else "—"
        advice.append(
            {
                "cluster": "整体",
                "text": (
                    f"各维度目标提及率均已达 60% 以上（{names}），当前没有明显短板。"
                    + (f"其中「{best['name']}」{best['rate'] * 100:.0f}% 最稳。" if best else "")
                    + "建议先观察一段，再决定是否加投内容，不要为了凑建议而盲目产内容。"
                ),
                "direction": "",
                "channels": "",
                "topics": [],
                "needs_evidence": False,
                "no_action_needed": True,
            }
        )
    return advice


def _sample_overview(db, task: Task, valid: int) -> dict:
    """采样概况。计划条数 = 问题数 × 每题搜索词数 × 平台数。"""
    planned_queries = 0
    planned_variants = 0
    if task.query_set_id:
        rows = db.query(Query).filter(Query.query_set_id == task.query_set_id).all()
        planned_queries = len(rows)
        # 每题按自己的搜索词数算，兼容历史数据（单搜索词）。
        planned_variants = sum(max(1, len(row.search_texts or [])) for row in rows)
    names = enabled_platform_names()
    planned = planned_variants * len(names)
    by_provider = {}
    for name in names:
        by_provider[name] = (
            db.query(Sample).filter(Sample.task_id == task.id, Sample.provider == name, Sample.status == "succeeded").count()
        )
    insufficient = valid == 0 or any(count == 0 for count in by_provider.values()) or (planned and valid * 2 < planned)
    return {
        "valid": valid,
        "planned": planned,
        "questions": planned_queries,
        "variants_per_question": round(planned_variants / planned_queries, 2) if planned_queries else 0,
        "platforms": len(names),
        "by_provider": by_provider,
        "insufficient": insufficient,
    }


def finish_report(
    db,
    task: Task,
    template: str,
    verified: list[str],
    baseline: Report | None = None,
    target: dict | None = None,
    v2: dict | None = None,
) -> str:
    samples = _valid_samples(db, task)
    overview = _sample_overview(db, task, len(samples))
    if not samples:
        task.status = "failed"
        task.error_code = "running_sampling"
        task.finished_at = utcnow()
        # 没有有效样本也要结算成本：采样失败同样烧了 token。
        try:
            from app.services.usage import flush_task_cost

            flush_task_cost(db, task)
        except Exception:
            logger.warning("成本汇总失败 task=%s", task.id, exc_info=True)
        return "failed"
    metrics = brand_metrics(samples) if template == "brand" else category_metrics(samples)
    slices = _slices(samples, template)
    summary = {
        "sample": overview,
        # 检测对象。建议、内容规划、产出都围绕它展开，其它品牌按竞品处理。
        "target": target or {},
        "metrics": metrics,
        "slices": slices,
        "opportunities": _opportunities(samples),
        "search_trace": _search_trace(samples),
        "evidence": _evidence(samples, template),
        "query_set_version": _version(db, task),
    }
    # 成本：以 usage_events 为准汇总，写成任务快照并进报告摘要。
    try:
        from app.services.usage import flush_task_cost

        summary["cost"] = flush_task_cost(db, task)
    except Exception:
        logger.warning("成本汇总失败 task=%s", task.id, exc_info=True)
    if v2:
        summary["v2"] = v2
    if baseline and baseline.summary:
        summary["compare"] = _compare(baseline, summary, samples)
    report = Report(
        task_id=task.id,
        template="compare" if baseline else template,
        baseline_report_id=baseline.id if baseline else None,
        summary=summary,
        advice=_advice(
            slices,
            [
                {"cluster": q.cluster, "text": q.text}
                for q in db.query(Query).filter(Query.query_set_id == task.query_set_id).order_by(Query.position).all()
            ],
        ),
    )
    db.add(report)
    all_providers = all(overview["by_provider"][name] > 0 for name in overview["by_provider"])
    half = overview["planned"] == 0 or overview["valid"] * 2 >= overview["planned"]
    task.status = "completed" if all_providers and half else "partial"
    task.finished_at = utcnow()
    settle(db, task.user_id, task.id, "consume")
    return task.status


def _version(db, task: Task) -> int:
    row = db.get(QuerySet, task.query_set_id) if task.query_set_id else None
    return row.version if row else 0


def _compare(baseline: Report, current: dict, samples: list[dict]) -> dict:
    base_metrics = (baseline.summary or {}).get("metrics") or {}
    current_metrics = current["metrics"]
    keys = [key for key in current_metrics if isinstance(current_metrics.get(key), dict) and "num" in (current_metrics.get(key) or {})]
    metrics = {}
    for key in keys:
        metrics[key] = {
            "baseline": base_metrics.get(key),
            "retest": current_metrics.get(key),
            "delta": delta_points(base_metrics.get(key), current_metrics.get(key)),
        }
    base_evidence = {(item.get("question"), item.get("provider")): item for item in (baseline.summary or {}).get("evidence") or []}
    pairs = []
    for sample in samples[:12]:
        previous = base_evidence.get((sample["question"], sample["provider"]))
        excerpt = ""
        for mention in sample["mentions"]:
            if mention.get("excerpt"):
                excerpt = mention["excerpt"]
                break
        pairs.append(
            {
                "question": sample["question"],
                "provider": sample["provider"],
                "baseline_excerpt": (previous or {}).get("excerpt") or "",
                "retest_excerpt": excerpt,
            }
        )
    return {"baseline_report_id": str(baseline.id), "metrics": metrics, "evidence_pairs": pairs}
