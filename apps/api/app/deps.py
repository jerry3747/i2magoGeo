"""会话依赖。"""

from datetime import timedelta

from fastapi import Request
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import SessionToken, User, utcnow
from app.security import sha256_text

COOKIE = "i2mago_session"
SESSION_DAYS = 14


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
