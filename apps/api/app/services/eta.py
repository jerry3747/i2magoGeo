"""任务剩余时间预估。

只求数量级正确：让用户知道是「还要等一会儿」还是「快好了」，不做精确预测。

三段分开算，因为它们的时间来源不一样：
- 出题之前（意图/认知/出题）：用经验预算减已耗时。
- 采样阶段：**按实际速率推**（已落地样本 ÷ 已用时间）。这一段方差最大，写死
  经验值在并发高的时候会差一倍，必须实测。
- 采样之后（统计/出稿）：从最后一条样本的时间点起算固定预算。这一段容易算错：
  如果直接拿「总预算 − 已耗时」，采样比预期快的时候剩余时间会突然往回跳。

系数取自 2026-11-02 的一次 15 题 × 4 平台实测：出题前 45 秒、采样 60 秒、
统计与成稿 140 秒，全程 245 秒。
"""

from datetime import datetime

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Query, Sample, Task, utcnow

TERMINAL = {"completed", "partial", "failed", "cancelled"}
# 等用户确认不算「还需多久」，那时候时间不由系统决定。
WAITING = {"awaiting_confirmation"}

# 出题之前的固定开销：意图判断 + 认知（要读官网）+ 出题。
LEAD_SECONDS = 50
# 采样阶段每个样本的均摊耗时。
PER_SAMPLE_SECONDS = 1.2
# 采样结束后的统计抽取、洞察与成稿，按 60 条样本计。
TAIL_SECONDS = 145
# 样本数超过 60 之后抽取要分批，每多一条加一点。
TAIL_PER_EXTRA_SAMPLE = 2.0
BASE_SAMPLES = 60


def tail_seconds(total: int) -> int:
    return int(TAIL_SECONDS + max(0, total - BASE_SAMPLES) * TAIL_PER_EXTRA_SAMPLE)


def total_samples(db: Session, task: Task) -> int:
    """整个任务的样本条数 = 每个平台的题数 × 平台数。"""
    if task.query_set_id:
        rows = db.query(Query).filter(Query.query_set_id == task.query_set_id).all()
        per_platform = sum(max(1, len(row.search_texts or [])) for row in rows)
    else:
        per_platform = 0
    if not per_platform:
        per_platform = get_settings().query_target
    platforms = max(1, len(get_settings().platform_names))
    return per_platform * platforms


def remaining_seconds(db: Session, task: Task, now: datetime | None = None) -> int | None:
    """还要多久。终态和等待确认返回 None（没有可预估的剩余时间）。

    now 只在回放历史数据时传，线上走默认值。
    """
    if task.status in TERMINAL or task.status in WAITING:
        return None

    now = now or utcnow()
    total = total_samples(db, task)
    tail = tail_seconds(total)
    elapsed = (now - task.created_at).total_seconds()
    budget = LEAD_SECONDS + PER_SAMPLE_SECONDS * total + tail

    if task.status == "queued":
        # 还没开始跑，报整个流程的预算；排队时间不叠加，免得越等数字越离谱。
        return int(budget)

    if task.status in {"running_stats", "running_report"}:
        # 从最后一条样本落地算起，而不是从任务创建算起。采样比预期快的时候，
        # 「总预算 − 已耗时」会突然变大，用户会看到剩余时间往回跳。
        last = (
            db.query(Sample.created_at)
            .filter(Sample.task_id == task.id)
            .order_by(Sample.created_at.desc())
            .first()
        )
        if last:
            since = (now - last[0]).total_seconds()
            return max(12, int(tail - since))
        return max(12, int(budget - elapsed))

    if task.status == "running_sampling":
        rows = (
            db.query(Sample.created_at)
            .filter(Sample.task_id == task.id)
            .order_by(Sample.created_at)
            .all()
        )
        done = len(rows)
        if done >= 3:
            span = (now - rows[0][0]).total_seconds()
            if span > 5:
                rate = done / span
                return max(10, int((total - done) / rate) + tail)

    return max(15, int(budget - elapsed))
