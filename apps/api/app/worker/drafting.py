"""内容规划：由模型读报告，定位内容供给缺口，给出可执行的生产计划。

不是把报告里的建议抄一遍，而是回答内容团队关心的三件事：缺什么内容、
用什么形式发在哪个平台、要拉动哪个指标。

模型不可用时退回结构化模板（按维度给方向与渠道），保证功能不空转。
"""

import json
import logging

from app.models import Cognition, Draft, Query, Task, utcnow
from app.worker.llm import load_content_plan_prompt

logger = logging.getLogger("i2mago.drafting")

DRAFT_TYPES = (("plan", "内容规划"),)

# 平台与形式限定在固定词表内，前端要按这两个字段做标签。
PLATFORMS = (
    "小红书", "抖音", "知乎", "公众号", "视频号", "B站",
    "什么值得买", "官网", "本地媒体", "行业媒体", "电商详情页",
)
FORMATS = ("测评", "攻略", "清单", "榜单", "对比", "避坑", "问答", "案例拆解", "数据报告", "口播")

MAX_ITEMS = 12
BENCH_PCT = 60


def _box(metrics: dict) -> dict:
    return (
        metrics.get("target_mention")
        or metrics.get("brand_mention")
        or metrics.get("category_mention")
        or {}
    )


def _pct(box: dict) -> int:
    """百分比取整。没有样本时算 0，同时由调用方标出无样本。"""
    den = box.get("den") or 0
    if not den:
        return 0
    return round((box.get("num", 0) / den) * 100)


def _pct_text(box: dict) -> str:
    den = box.get("den") or 0
    if not den:
        return "无有效样本"
    return f"{box.get('num', 0)}/{den}（{_pct(box)}%）"


def _plan_input(db, report) -> dict:
    """把报告里与内容生产有关的部分挑出来，喂给模型。

    只给判断所需的东西：缺口、占位者、真实问法。整份报告塞进去会让模型
    抓不住重点，也更容易跑题。
    """
    summary = report.summary or {}
    target = summary.get("target") or {}
    cognition = db.query(Cognition).filter(Cognition.task_id == report.task_id).first()
    payload = cognition.payload if cognition else {}
    metrics = summary.get("metrics") or {}
    slices = summary.get("slices") or {}

    dimensions = []
    for item in slices.get("clusters") or []:
        box = _box(item.get("metrics") or {})
        if not box.get("den"):
            continue
        dimensions.append(
            {
                "name": item.get("name"),
                "mention": _pct(box),
                "num": box.get("num", 0),
                "den": box.get("den", 0),
                "top1": (item.get("metrics") or {}).get("top1", {}).get("num", 0),
                "top3": (item.get("metrics") or {}).get("top3", {}).get("num", 0),
            }
        )

    platforms = []
    for item in slices.get("providers") or []:
        box = _box(item.get("metrics") or {})
        if not box.get("den"):
            continue
        ranking = (item.get("metrics") or {}).get("ranking") or []
        platforms.append(
            {
                "name": item.get("name"),
                "mention": _pct(box),
                "top3": [row.get("brand") for row in ranking[:3] if row.get("brand")],
            }
        )

    opportunities = [
        {
            "question": row.get("question"),
            "dimension": row.get("cluster"),
            "state": row.get("state"),
            "target_hits": row.get("target_hits"),
            "samples": row.get("providers"),
            "leaders": (row.get("leaders") or [])[:3],
        }
        for row in summary.get("opportunities") or []
    ][:10]

    # 问题集不在摘要里，按任务取一次。这是内容选题最直接的素材。
    questions = []
    task = db.get(Task, report.task_id)
    if task and task.query_set_id:
        rows = (
            db.query(Query)
            .filter(Query.query_set_id == task.query_set_id)
            .order_by(Query.position)
            .all()
        )
        by_cluster: dict[str, list[str]] = {}
        for row in rows:
            by_cluster.setdefault(row.cluster or "未分类", []).append(row.text)
        questions = [{"dimension": name, "texts": texts} for name, texts in by_cluster.items()]

    overall = {
        "mention": _pct(_box(metrics) or metrics.get("target_mention") or {}),
        "top1": (metrics.get("top1") or {}).get("num", 0),
        "top3": (metrics.get("top3") or {}).get("num", 0),
        "den": (_box(metrics) or {}).get("den", 0),
    }

    return {
        "target": {
            "name": target.get("name") or target.get("display_name") or "",
            "category": target.get("category") or payload.get("category") or "",
            "region": payload.get("region") or "",
            "industry": payload.get("industry") or "",
            "main_business": payload.get("main_business") or "",
            "strengths": payload.get("strengths") or [],
        },
        "metrics": overall,
        "dimensions": dimensions,
        "platforms": platforms,
        "opportunities": opportunities,
        "questions": questions,
        "template": report.template,
    }


def _clean_plan(raw: dict) -> dict:
    """只保留词表内的平台与形式，并限条数。

    模型偶尔会自创「自媒体」「大号」这类平台名，前端没法做标签，
    这里直接丢掉，别让脏字段流到页面。
    """
    gaps = []
    total = 0
    for gap in raw.get("gaps") or []:
        if not isinstance(gap, dict):
            continue
        items = []
        for item in gap.get("items") or []:
            if total >= MAX_ITEMS:
                break
            if not isinstance(item, dict):
                continue
            platform = str(item.get("platform") or "").strip()
            fmt = str(item.get("format") or "").strip()
            title = str(item.get("title") or "").strip()
            if platform not in PLATFORMS or fmt not in FORMATS or not title:
                continue
            keywords = [str(word).strip() for word in item.get("keywords") or [] if str(word).strip()]
            items.append(
                {
                    "platform": platform,
                    "format": fmt,
                    "title": title[:120],
                    "angle": str(item.get("angle") or "").strip(),
                    "keywords": keywords[:6],
                    "metric": str(item.get("metric") or "").strip(),
                    "priority": str(item.get("priority") or "").strip() or "中",
                }
            )
            total += 1
        if not items:
            continue
        gaps.append(
            {
                "dimension": str(gap.get("dimension") or "").strip(),
                "metric": str(gap.get("metric") or "目标提及率").strip(),
                "current": gap.get("current"),
                "target": gap.get("target") or BENCH_PCT,
                "diagnosis": str(gap.get("diagnosis") or "").strip(),
                "items": items,
            }
        )
    return {
        "summary": str(raw.get("summary") or "").strip(),
        "gaps": gaps,
        "notes": [str(note).strip() for note in raw.get("notes") or [] if str(note).strip()][:5],
    }


def _fallback_plan(plan_input: dict) -> dict:
    """模型不可用时的退路：按维度缺口给方向，不编标题。"""
    rows = sorted(plan_input["dimensions"], key=lambda row: row.get("mention", 0))
    gaps = []
    channel = {
        "购物推荐": ["什么值得买", "知乎"],
        "场景方案": ["小红书", "抖音"],
        "问题解决": ["知乎", "官网"],
        "品类认知": ["知乎", "公众号"],
        "产品使用": ["知乎", "小红书"],
        "区域榜单": ["本地媒体", "知乎"],
        "行业实力": ["行业媒体", "公众号"],
        "业务匹配": ["知乎", "公众号"],
    }
    for row in rows:
        if row.get("mention", 0) >= BENCH_PCT:
            continue
        name = row.get("name") or ""
        gaps.append(
            {
                "dimension": name,
                "metric": "目标提及率",
                "current": row.get("mention"),
                "target": BENCH_PCT,
                "diagnosis": f"该维度目标提及率 {row.get('mention')}%，AI 在这里没有引到我们的内容。",
                "items": [
                    {
                        "platform": platform,
                        "format": "清单",
                        "title": f"{name}：先补齐可被引用的清单页",
                        "angle": "内容方向待补齐，先按该维度真实问题做成清单页，再补具体标题。",
                        "keywords": [],
                        "metric": f"{name} 目标提及率 {row.get('mention')}% → {BENCH_PCT}%",
                        "priority": "中",
                    }
                    for platform in channel.get(name, ["知乎"])
                ],
            }
        )
    return {
        "summary": "模型暂不可用，这里按维度缺口给出了方向与渠道，标题需要人工补齐。",
        "gaps": gaps,
        "notes": ["重新生成可以拿到完整的选题与平台分配。"],
    }


def _to_markdown(plan: dict, target_name: str) -> str:
    """同一份规划的可导出文本。页面看结构化，导出走 Markdown。"""
    lines = [f"# 内容规划：{target_name}", ""]
    if plan.get("summary"):
        lines += [plan["summary"], ""]
    for index, gap in enumerate(plan.get("gaps") or [], 1):
        lines.append(
            f"## {index}. {gap.get('dimension')}（{gap.get('current')}% → {gap.get('target')}%）"
        )
        if gap.get("diagnosis"):
            lines += ["", f"缺口：{gap['diagnosis']}"]
        lines.append("")
        for item in gap.get("items") or []:
            lines.append(f"### {item.get('platform')}｜{item.get('format')}｜{item.get('title')}")
            if item.get("angle"):
                lines.append(f"- 角度：{item['angle']}")
            if item.get("keywords"):
                lines.append(f"- 关键词：{'、'.join(item['keywords'])}")
            if item.get("metric"):
                lines.append(f"- 目标：{item['metric']}")
            lines.append("")
    if plan.get("notes"):
        lines.append("## 执行提醒")
        lines += [f"- {note}" for note in plan["notes"]]
    return "\n".join(lines).strip() + "\n"


async def build_drafts(db, report, user_id, llm) -> list[Draft]:
    """为一份报告生成内容规划。成功返回一条 Draft，模型失败时走兜底模板。"""
    plan_input = _plan_input(db, report)
    target_name = plan_input["target"]["name"] or plan_input["target"]["category"] or "检测对象"

    plan = None
    try:
        raw = await llm(load_content_plan_prompt(), json.dumps(plan_input, ensure_ascii=False))
        if isinstance(raw, dict) and not raw.get("unavailable"):
            plan = _clean_plan(raw)
    except Exception as exc:  # 模型抽风不能把这一步弄挂，退到模板
        logger.warning("内容规划生成失败，改用模板：%s", exc)

    if not plan or not plan.get("gaps"):
        plan = _fallback_plan(plan_input)

    if not plan.get("summary"):
        worst = min(
            plan.get("gaps") or [{"dimension": "—", "current": 0}],
            key=lambda gap: gap.get("current") or 0,
        )
        plan["summary"] = (
            f"最大缺口在「{worst.get('dimension')}」（目标提及率 {worst.get('current')}%），"
            "先把这一块的内容补起来。"
        )

    draft = Draft(
        user_id=user_id,
        report_id=report.id,
        cluster=target_name,
        draft_type="plan",
        title=f"内容规划：{target_name}",
        body=_to_markdown(plan, target_name),
        evidence={"plan": plan},
        status="draft",
        updated_at=utcnow(),
    )
    db.add(draft)
    return [draft]
