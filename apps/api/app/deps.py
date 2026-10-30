"""会话依赖。"""

from datetime import timedelta

from fastapi import Request
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import SessionToken, User, utcnow
from app.security import sha256_text

COOKIE = "i2mago_session"
SESSION_DAYS = 14


def read_admin(request: Request, db: Session) -> User:
    """管理员校验。复用 read_user，再确认 is_admin。

    返回 403 而不是 404：后台入口本身不是秘密（/api/account 已暴露 is_admin），
    这里防的是越权访问，不是防探测。
    """
    user = read_user(request, db)
    if not getattr(user, "is_admin", False):
        raise ApiError(403, "forbidden", "需要管理员权限")
    return user


def session_expiry():
    return utcnow() + timedelta(days=SESSION_DAYS)


def read_user(request: Request, db: Session) -> User:
    raw = request.cookies.get(COOKIE)
    if not raw:
        raise ApiError(401, "unauthorized", "请先登录")
    row = (
        db.query(SessionToken)
        .filter(SessionToken.token_hash == sha256_text(raw), SessionToken.revoked_at.is_(None))
        .first()
    )
    if not row or row.expires_at < utcnow():
        raise ApiError(401, "unauthorized", "请先登录")
    user = db.get(User, row.user_id)
    if not user or user.status != "active" or user.email_verified_at is None:
        raise ApiError(401, "unauthorized", "请先登录")
    return user
