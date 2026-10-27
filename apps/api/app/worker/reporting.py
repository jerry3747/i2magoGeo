"""按模板写报告。指标的分子分母与报告规格一致。"""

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
                "provider": sample.provider,
                "cluster": query.cluster,
                "intent": query.intent,
                "funnel_stage": query.funnel_stage,
                "question": query.text,
                "angle": query.desired_mention_angle,
                "proofs": query.proof_points or [],
                "sources": query.content_sources or [],
                "citations": sample.citations or [],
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
            values.append(item)
        return values

    return {"providers": pack("provider"), "clusters": pack("cluster"), "intents": pack("intent"), "stages": pack("funnel_stage")}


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


# 四个维度的诊断口径。建议必须说清「为什么低」和「该做什么」，不能只重复同一句模板。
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
        "cause": "疑虑类问题 AI 先解释原理与安全性，品牌只会出现在「哪些产品符合要求」的段落。",
        "action": "针对每个疑虑准备可核实的解释（成分、检测报告、适用人群），并在同一页面给出符合条件的产品清单。",
    },
    "品类认知": {
        "cause": "品类对比题 AI 常给方案级结论，具体品牌往往不出现。",
        "action": "做同任务方案的横向对比（参数表、适用场景、成本），把产品作为对比项之一呈现，而不是只讲两类产品的区别。",
    },
}
DEFAULT_ADVICE = {
    "cause": "这类问题下品牌整体缺席。",
    "action": "围绕该主题补充可被检索引用的内容，并在其中出现具体品类名与产品名。",
}


def _advice(slices: dict, verified: list[str]) -> list[dict]:
    verified_set = {item for item in verified if item}
    clusters = slices.get("clusters") or []
    evidence_note = (
        f"已核实事实可引用：{'；'.join(list(verified_set)[:3])}。"
        if verified_set
        else "当前没有已核实的资质、参数或检测证据，补充证据前不要写具体数字。"
    )

    def rate(item: dict) -> float:
        metrics = item["metrics"]
        # 优先看检测对象本身：品类检测里输入可能带品牌，这时竞品的提及率不能代表我们。
        box = (
            metrics.get("target_mention")
            or metrics.get("brand_mention")
            or metrics.get("category_mention")
            or {}
        )
        if not box or not box.get("den"):
            return 1
        return box["num"] / box["den"]

    advice = []
    for item in sorted(clusters, key=rate):
        if len(advice) >= 8:
            break
        metrics = item["metrics"]
        box = (
            metrics.get("target_mention")
            or metrics.get("brand_mention")
            or metrics.get("category_mention")
            or {}
        )
        num, den = box.get("num", 0), box.get("den", 0)
        # 品类检测里 top1/top3 记的是"排第一的品牌"，不是检测对象自己的位次，
        # 这里从排行榜取目标行，避免把竞品的位次当成我们的。
        target_row = next((row for row in metrics.get("ranking") or [] if row.get("is_target")), None)
        if target_row:
            top1, top3 = target_row.get("top1_count", 0), target_row.get("top3_count", 0)
            label = "目标提及"
        else:
            top1 = (metrics.get("top1") or {}).get("num", 0)
            top3 = (metrics.get("top3") or {}).get("num", 0)
            label = "提及"
        copy = DIMENSION_ADVICE.get(item["name"], DEFAULT_ADVICE)
        head = f"「{item['name']}」{label} {num}/{den}" if den else f"「{item['name']}」没有有效样本"
        if den:
            head += f"（{num * 100 // den}%），Top1 命中 {top1} 次、Top3 命中 {top3} 次"
        text = f"{head}。{copy['cause']}{copy['action']}{evidence_note}"
        advice.append(
            {
                "cluster": item["name"],
                "text": text,
                "needs_evidence": not verified_set,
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


def finish_report(db, task: Task, template: str, verified: list[str], baseline: Report | None = None, target: dict | None = None) -> str:
    samples = _valid_samples(db, task)
    overview = _sample_overview(db, task, len(samples))
    if not samples:
        task.status = "failed"
        task.error_code = "running_sampling"
        task.finished_at = utcnow()
        return "failed"
    metrics = brand_metrics(samples) if template == "brand" else category_metrics(samples)
    slices = _slices(samples, template)
    summary = {
        "sample": overview,
        # 检测对象。建议、内容规划、产出都围绕它展开，其它品牌按竞品处理。
        "target": target or {},
        "metrics": metrics,
        "slices": slices,
        "evidence": _evidence(samples, template),
        "query_set_version": _version(db, task),
    }
    if baseline and baseline.summary:
        summary["compare"] = _compare(baseline, summary, samples)
    report = Report(
        task_id=task.id,
        template="compare" if baseline else template,
        baseline_report_id=baseline.id if baseline else None,
        summary=summary,
        advice=_advice(slices, verified),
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
