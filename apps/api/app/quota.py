"""每日配额。冻结占 1 次，失败和取消退回，完成与部分完成结算。"""

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import ApiError
from app.models import QuotaLedger, Task, utcnow

TERMINAL = {"completed", "partial", "failed", "cancelled"}
SHANGHAI = ZoneInfo("Asia/Shanghai")


def day_start() -> datetime:
    now = datetime.now(SHANGHAI)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def remaining(db: Session, user_id) -> int:
    quota = get_settings().daily_detection_quota
    used = (
        db.query(func.coalesce(func.sum(QuotaLedger.delta), 0))
        .filter(QuotaLedger.user_id == user_id, QuotaLedger.created_at >= day_start())
        .scalar()
    )
    return int(quota) + int(used or 0)


def open_tasks(db: Session, user_id) -> int:
    return db.query(Task).filter(Task.user_id == user_id, Task.status.notin_(TERMINAL)).count()


def freeze(db: Session, user_id, task_id) -> None:
    if remaining(db, user_id) < 1:
        raise ApiError(429, "quota_exceeded", "今日检测次数已用完")
    if open_tasks(db, user_id) >= get_settings().detect_concurrency:
        raise ApiError(429, "rate_limited", "进行中的检测已达上限")
    db.add(QuotaLedger(user_id=user_id, task_id=task_id, delta=-1, reason="freeze", created_at=utcnow()))


def settle(db: Session, user_id, task_id, outcome: str) -> None:
    """outcome 为 consume 或 refund。同一任务只结算一次。"""
    done = (
        db.query(QuotaLedger)
        .filter(QuotaLedger.task_id == task_id, QuotaLedger.reason.in_(("consume", "refund")))
        .first()
    )
    if done:
        return
    delta = 1 if outcome == "refund" else 0
    db.add(QuotaLedger(user_id=user_id, task_id=task_id, delta=delta, reason=outcome, created_at=utcnow()))
