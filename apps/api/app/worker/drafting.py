"""从报告缺口起草。没有证据的句子保持待补充。

内容规划围绕**检测对象**展开：标题里的主体是目标本身（如「维达冰感湿巾」），
不是问题维度名。四个维度只作为内容结构的四个板块。
"""

from app.models import Draft, utcnow

DRAFT_TYPES = (
    ("faq", "常见问题"),
    ("compare", "选购对比"),
    ("scenario", "场景问答"),
    ("official", "官网可引用模块"),
)

# 每个维度该写什么，按维度给结构提示，避免四份草稿内容雷同。
DIMENSION_PLAN = {
    "购物推荐": "进入第三方横评、榜单和同价位对比，标题带具体品类名与选购维度。",
    "场景方案": "写场景化选购清单：人群 + 时间 + 地点 + 该买什么，把产品放进「这个场景要买哪几件」。",
    "问题解决": "每个疑虑配可核实解释（成分、检测、适用人群），并在同页给出符合条件的产品。",
    "品类认知": "做方案级横向对比：参数表、适用场景、成本，把产品作为对比项之一。",
}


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
    advice_map = {item.get("cluster"): item.get("text") or "" for item in report.advice or []}

    # 证据只取建议里没被标成「待补充」的条目。
    proofs = [
        item.get("text")
        for item in report.advice or []
        if not item.get("needs_evidence") and item.get("text")
    ]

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
        f"- {row['name']}：目标提及 {row['text']}。{DIMENSION_PLAN.get(row['name'], '')}"
        for row in gaps
    ]
    plan = "\n".join(plan_lines) if plan_lines else "- 暂无可用的维度数据。"

    evidence_block = (
        "已核实事实：\n" + "\n".join(f"- {proof}" for proof in proofs[:6]) + "\n\n"
        if proofs
        else "已核实事实：暂无。补充证据前不要写具体参数、资质、客户或销量。\n\n"
    )

    created = []
    for draft_type, label in DRAFT_TYPES:
        body = (
            f"# {label}：{target}\n\n"
            f"检测对象：{target}。这份草稿围绕该对象组织，其它品牌按竞品处理。\n\n"
            f"## 目标现状\n{plan}\n\n"
            f"## 证据\n{evidence_block}"
        )
        # 最差维度的诊断作为这份草稿的写作要求。
        worst = gaps[0]["name"] if gaps else ""
        if advice_map.get(worst):
            body += f"## 写作要求\n{advice_map[worst]}\n"
        draft = Draft(
            user_id=user_id,
            report_id=report.id,
            cluster=target,
            draft_type=draft_type,
            title=f"{label}：{target}",
            body=body,
            evidence=[{"text": proof} for proof in proofs],
            status="draft",
            updated_at=utcnow(),
        )
        db.add(draft)
        created.append(draft)
    return created
