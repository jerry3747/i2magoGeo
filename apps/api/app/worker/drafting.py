"""从报告缺口生成内容规划。围绕检测对象，按维度给方向、选题与发布渠道。

不再产 4 份近乎相同的草稿，而是一份结构化的内容规划文档。
"""

from app.models import Draft, utcnow

DRAFT_TYPES = (("plan", "内容规划"),)


def _box(metrics: dict) -> dict:
    return (
        metrics.get("target_mention")
        or metrics.get("brand_mention")
        or metrics.get("category_mention")
        or {}
    )


def _pct(box: dict) -> str:
    den = box.get("den") or 0
    if not den:
        return "无有效样本"
    num = box.get("num", 0)
    return f"{num}/{den}（{num * 100 // den}%）"


def build_drafts(db, report, user_id) -> list[Draft]:
    summary = report.summary or {}
    target = (summary.get("target") or {}).get("name") or "检测对象"
    clusters = ((summary.get("slices") or {}).get("clusters")) or []
    advice = {item.get("cluster"): item for item in report.advice or []}

    # 维度缺口，按目标提及率从低到高，先处理最差的。
    gaps = []
    for item in clusters:
        box = _box(item.get("metrics") or {})
        den = box.get("den") or 0
        gaps.append(
            {
                "name": item.get("name") or "未命名",
                "text": _pct(box),
                "ratio": (box.get("num", 0) / den) if den else 1.0,
            }
        )
    gaps.sort(key=lambda row: row["ratio"])

    plan_lines = [
        f"- {row['name']}：目标提及 {row['text']}"
        for row in gaps
    ]
    plan = "\n".join(plan_lines) if plan_lines else "- 暂无可用的维度数据。"

    # 按维度写规划：方向、选题、发布渠道。选题就是该维度下真实的问题。
    parts = [f"# 内容规划：{target}\n\n检测对象：{target}。围绕它组织内容，其它品牌按竞品处理。\n\n## 现状\n{plan}\n\n"]
    for index, row in enumerate(gaps, 1):
        info = advice.get(row["name"]) or {}
        direction = info.get("direction") or ""
        topics = info.get("topics") or []
        channels = info.get("channels") or ""
        block = f"## {index}. {row['name']}（目标提及 {row['text']}）\n\n"
        if direction:
            block += f"- 内容方向：{direction}\n"
        if topics:
            block += "- 选题：" + "、".join(topics[:4]) + "\n"
        if channels:
            block += f"- 发布：{channels}\n"
        if not (direction or topics or channels):
            block += "- 已达基准，先观察，不优先投入。\n"
        parts.append(block + "\n")
    body = "".join(parts)

    draft = Draft(
        user_id=user_id,
        report_id=report.id,
        cluster=target,
        draft_type="plan",
        title=f"内容规划：{target}",
        body=body,
        evidence=[],
        status="draft",
        updated_at=utcnow(),
    )
    db.add(draft)
    return [draft]
