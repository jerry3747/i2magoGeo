"""从报告缺口起草。没有证据的句子保持待补充。"""

from app.models import Draft, utcnow

DRAFT_TYPES = (
    ("faq", "常见问题"),
    ("compare", "选购对比"),
    ("scenario", "场景问答"),
    ("official", "官网可引用模块"),
)


def build_drafts(db, report, user_id) -> list[Draft]:
    summary = report.summary or {}
    clusters = ((summary.get("slices") or {}).get("clusters")) or [{"name": "检测问题", "proofs": [], "angle": ""}]
    verified = []
    for item in report.advice or []:
        if not item.get("needs_evidence"):
            verified.append(item.get("text") or "")
    # 证据以问题里保存的、且建议未标成待补充的事实为准。这里只引用问题簇上的 proof。
    proofs = []
    for cluster in clusters:
        for proof in cluster.get("proofs") or []:
            if proof and proof not in proofs:
                proofs.append(proof)
    focus = clusters[0]["name"] if clusters else "检测问题"
    created = []
    for draft_type, label in DRAFT_TYPES:
        if proofs:
            fact_lines = "\n".join(f"- {proof}" for proof in proofs[:6])
            body = (
                f"# {label}：{focus}\n\n"
                f"下面只使用检测里已经核实的事实。\n\n"
                f"已核实事实：\n{fact_lines}\n\n"
                f"待补充：\n未出现在上述事实中的参数、资质、客户和销量不要写入。\n"
            )
        else:
            body = f"# {label}：{focus}\n\n待补充：\n目前没有可引用的已核实证据。补充证据后再写，不要编造参数或资质。\n"
        draft = Draft(
            user_id=user_id,
            report_id=report.id,
            cluster=focus,
            draft_type=draft_type,
            title=f"{label}：{focus}",
            body=body,
            evidence=[{"text": proof} for proof in proofs],
            status="draft",
            updated_at=utcnow(),
        )
        db.add(draft)
        created.append(draft)
    return created
