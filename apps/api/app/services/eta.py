"""任务剩余时间预估。

只求数量级正确：让用户知道是「还要等一会儿」还是「快好了」，不做精确预测。

题数是会变的（QUERY_TARGET 改一次，一次任务的样本量就跟着变），所以每个数
都不能写死，必须从任务自己的题库推：

- 样本数 = 该任务的问题集里每题的检索词数之和 × 平台数。**读任务自己的
  query_set**，不读当前 .env——任务跑到一半改配置，不应该影响在跑的这一单。
- 采样耗时与样本数近似线性（实测 0.55–0.90 秒/样本，60 条和 120 条一致）。
- 统计出稿不是线性的：抽取按 CHUNK_SIZE 分批、批间并行 CHUNK_CONCURRENCY，
  所以耗时看「要跑几轮」而不是「多少条」。60 条和 120 条都是一轮，耗时接近；
  240 条才变成两轮。按条数线性外推会把 120 条算成 60 条的两倍，偏高一截。

三段分开算：
- 出题之前（意图/认知/出题）：经验值减已耗时（实测 34–129 秒）。
- 采样阶段：**按实际速率推**。这一段方差最大，写死经验值在并发高时能差一倍。
- 采样之后：从最后一条样本的时间点起算固定预算。若统一用「总预算 − 已耗时」，
  采样比预期快时剩余时间会突然往回跳。
"""

import math
from datetime import datetime

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Query, Sample, Task, utcnow
from app.services.extract import CHUNK_CONCURRENCY, CHUNK_SIZE

TERMINAL = {"completed", "partial", "failed", "cancelled"}
# 等用户确认不算「还需多久」，那时候时间不由系统决定。
WAITING = {"awaiting_confirmation"}

# 出题之前那段：意图判断和认知是固定开销，出题本身跟题数走（30 题要写 30 条）。
# 实测 15 题约 65 秒、30 题约 115 秒，按 3.3 秒/题拟合。
LEAD_BASE_SECONDS = 15
LEAD_PER_QUESTION = 3.3
# 采样阶段每个样本的均摊耗时。两个题数档位实测都是 0.52–0.57，取 0.6 略保守。
PER_SAMPLE_SECONDS = 0.6
# 一批抽取（CHUNK_SIZE 条答案）的耗时，含模型往返。120 条分两块并行实测 TAIL 179 秒。
EXTRACT_PER_CHUNK = 125
# 抽取之后的归并、洞察与成稿，跟条数关系不大。
REPORT_SECONDS = 50


def lead_seconds(per_platform: int) -> int:
    return int(LEAD_BASE_SECONDS + LEAD_PER_QUESTION * max(1, per_platform))


def tail_seconds(total: int) -> int:
    """采样结束到出报告。按抽取批次并行算，不是按条数线性外推。"""
    chunks = max(1, math.ceil(total / CHUNK_SIZE))
    rounds = max(1, math.ceil(chunks / max(1, CHUNK_CONCURRENCY)))
    return rounds * EXTRACT_PER_CHUNK + REPORT_SECONDS


def platforms_for(db: Session, task: Task) -> int:
    """这个任务实际跑几个平台。

    采样开始后以真实出现过的平台为准（配置可能在任务运行中被改过），
    采样之前只能按当前配置估。
    """
    configured = max(1, len(get_settings().platform_names))
    if task.status in {"running_sampling", "running_stats", "running_report"}:
        seen = db.query(Sample.provider).filter(Sample.task_id == task.id).distinct().count()
        if seen >= 2:
            return seen
    return configured


def question_counts(db: Session, task: Task) -> tuple[int, int]:
    """(每平台题数, 平台数)。题数读任务自己的问题集，不读当前配置。"""
    if task.query_set_id:
        rows = db.query(Query).filter(Query.query_set_id == task.query_set_id).all()
        per_platform = sum(max(1, len(row.search_texts or [])) for row in rows)
    else:
        per_platform = 0
    if not per_platform:
        # 还没出题，只能按当前配置估；出题之后立刻以真实题库为准。
        per_platform = get_settings().query_target
    return per_platform, platforms_for(db, task)


def total_samples(db: Session, task: Task) -> int:
    """整个任务的样本条数 = 每平台的题数 × 平台数。"""
    per_platform, platforms = question_counts(db, task)
    return per_platform * platforms


def remaining_seconds(db: Session, task: Task, now: datetime | None = None) -> int | None:
    """还要多久。终态和等待确认返回 None（没有可预估的剩余时间）。

    now 只在回放历史数据时传，线上走默认值。
    """
    if task.status in TERMINAL or task.status in WAITING:
        return None

    now = now or utcnow()
    per_platform, platforms = question_counts(db, task)
    total = per_platform * platforms
    tail = tail_seconds(total)
    elapsed = (now - task.created_at).total_seconds()
    budget = lead_seconds(per_platform) + PER_SAMPLE_SECONDS * total + tail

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


def remaining_range(db: Session, task: Task, now: datetime | None = None) -> tuple[int, int] | None:
    """预估时间的区间，给界面写「约 4–6 分钟」用。

    给区间而不是一个精确秒数，是因为这个估算本来就没有秒级精度：界面上的数字
    每 2 秒变一次会变成倒计时，越看越焦虑，而且准不准一目了然。区间宽窄按阶段
    给——采样阶段有实测速率校正，误差小；出题和出稿阶段只能靠经验预算，放宽些。
    """
    eta = remaining_seconds(db, task, now=now)
    if eta is None:
        return None
    if task.status == "running_sampling":
        low, high = 0.85, 1.15
    else:
        low, high = 0.75, 1.25
    return max(30, int(eta * low)), max(60, int(eta * high))
