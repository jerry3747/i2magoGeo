"""账号与配额。不返回指纹分数和密钥。"""

from fastapi import APIRouter, Request

from app.db import SessionLocal
from app.deps import read_user
from app.models import RiskEvent
from app.quota import open_tasks, remaining

router = APIRouter(prefix="/api")

HINTS = {
    "captcha_retry": "检测到异常注册环境，已要求人机验证",
    "rate_ip": "最近有操作因为过于频繁被拒绝",
    "rate_fp": "最近有操作因为过于频繁被拒绝",
    "rate_net": "最近有操作因为过于频繁被拒绝",
}


@router.get("/account")
def account(request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        event = (
            db.query(RiskEvent)
            .filter(RiskEvent.user_id == user.id, RiskEvent.outcome == "reject")
            .order_by(RiskEvent.created_at.desc())
            .first()
        )
        return {
            "email": user.email,
            "is_admin": bool(getattr(user, "is_admin", False)),
            "email_verified": user.email_verified_at is not None,
            "quota_remaining": remaining(db, user.id),
            "open_tasks": open_tasks(db, user.id),
            "security_hint": HINTS.get(event.reason_code, "") if event else "",
        }
    finally:
        db.close()
