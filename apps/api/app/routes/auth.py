"""注册、验证和登录。"""

import re
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.captcha import check_captcha, issue_captcha
from app.config import ROOT, get_settings
from app.db import SessionLocal
from app.deps import COOKIE, read_user, session_expiry
from app.errors import ApiError
from app.mail import send_verification
from app.models import EmailToken, SessionToken, User, utcnow
from app.queue import redis_client
from app.risk import HIGH_RISK, client_ip, log_event, rate_ok, remember_fingerprint, risk_score, subnet_key
from app.security import (
    DUMMY_PASSWORD_HASH,
    fingerprint_hash,
    hash_password,
    new_token,
    sha256_text,
    verify_password,
)

router = APIRouter(prefix="/api/auth")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DISPOSABLE = {
    line.strip().lower()
    for line in Path(ROOT, "apps", "api", "app", "data", "disposable_domains.txt").read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.startswith("#")
}


class CaptchaBody(BaseModel):
    captcha_id: str = ""
    captcha_answer: str = ""
    fingerprint: dict | None = None
    company: str = ""


class RegisterBody(CaptchaBody):
    email: str
    password: str


class LoginBody(CaptchaBody):
    email: str
    password: str


class TokenBody(BaseModel):
    token: str = ""


def _db() -> Session:
    return SessionLocal()


def _password_ok(password: str) -> bool:
    return len(password) >= 10 and re.search(r"[A-Za-z]", password) and re.search(r"\d", password)


def _domain(email: str) -> str:
    return email.split("@")[-1].lower()


def _require_captcha(body: CaptchaBody) -> None:
    if body.company.strip():
        raise ApiError(400, "captcha_required", "请完成人机验证")
    if not check_captcha(body.captcha_id, body.captcha_answer):
        raise ApiError(400, "captcha_required", "请完成人机验证")


def _issue_email(db: Session, user: User) -> None:
    db.query(EmailToken).filter(EmailToken.user_id == user.id, EmailToken.used_at.is_(None)).update(
        {EmailToken.used_at: utcnow()}
    )
    raw = new_token()
    db.add(
        EmailToken(
            user_id=user.id,
            token_hash=sha256_text(raw),
            purpose="verify",
            expires_at=utcnow() + timedelta(hours=24),
        )
    )
    db.commit()
    try:
        send_verification(user.email, raw)
    except RuntimeError as exc:
        raise ApiError(500, "mail_unavailable", "验证信暂时无法发送") from exc


@router.get("/captcha")
def captcha():
    return issue_captcha()


@router.post("/register")
def register(body: RegisterBody, request: Request):
    settings = get_settings()
    email = body.email.strip().lower()
    ip = client_ip(request)
    digest = fingerprint_hash(body.fingerprint)
    db = _db()
    try:
        if not _password_ok(body.password):
            raise ApiError(400, "weak_password", "密码至少 10 位，并同时包含字母和数字")
        _require_captcha(body)
        if not EMAIL_RE.match(email) or _domain(email) in DISPOSABLE:
            log_event(db, user_id=None, ip=ip, signal_hash=digest, action="register", outcome="reject", reason_code="email")
            db.commit()
            raise ApiError(400, "email_rejected", "邮箱不可用")
        if not rate_ok(f"reg:ip:{ip}", settings.register_ip_limit, 3600):
            log_event(db, user_id=None, ip=ip, signal_hash=digest, action="register", outcome="reject", reason_code="rate_ip")
            db.commit()
            raise ApiError(429, "rate_limited", "操作过于频繁")
        if not rate_ok(f"reg:fp:{digest}", settings.register_fp_limit, 3600):
            log_event(db, user_id=None, ip=ip, signal_hash=digest, action="register", outcome="reject", reason_code="rate_fp")
            db.commit()
            raise ApiError(429, "rate_limited", "操作过于频繁")
        if not rate_ok(f"reg:net:{subnet_key(ip)}", settings.register_subnet_limit, 3600):
            log_event(db, user_id=None, ip=ip, signal_hash=digest, action="register", outcome="reject", reason_code="rate_net")
            db.commit()
            raise ApiError(429, "rate_limited", "操作过于频繁")

        existing = db.query(User).filter(User.email == email).first()
        if existing and existing.email_verified_at:
            log_event(db, user_id=existing.id, ip=ip, signal_hash=digest, action="register", outcome="reject", reason_code="exists")
            db.commit()
            raise ApiError(400, "already_registered", "该邮箱已注册，请登录")

        score = risk_score(db, body.fingerprint, digest)
        challenged = redis_client().get(f"i2mago:challenged:{digest}")
        if score >= HIGH_RISK and not challenged:
            redis_client().setex(f"i2mago:challenged:{digest}", 600, "1")
            remember_fingerprint(db, existing.id if existing else None, body.fingerprint, score)
            log_event(db, user_id=None, ip=ip, signal_hash=digest, action="register", outcome="reject", reason_code="captcha_retry")
            db.commit()
            raise ApiError(400, "captcha_retry", "请完成人机验证")

        if existing:
            remember_fingerprint(db, existing.id, body.fingerprint, score)
            log_event(db, user_id=existing.id, ip=ip, signal_hash=digest, action="register", outcome="resend", reason_code="unverified")
            db.commit()
            _issue_email(db, existing)
            return {"message": "验证信已发送"}

        user = User(email=email, password_hash=hash_password(body.password), status="active")
        db.add(user)
        db.flush()
        remember_fingerprint(db, user.id, body.fingerprint, score)
        log_event(db, user_id=user.id, ip=ip, signal_hash=digest, action="register", outcome="ok", reason_code="")
        db.commit()
        _issue_email(db, user)
        return {"message": "验证信已发送"}
    finally:
        db.close()


@router.post("/verify-email")
def verify_email(body: TokenBody, request: Request):
    db = _db()
    ip = client_ip(request)
    try:
        row = db.query(EmailToken).filter(EmailToken.token_hash == sha256_text(body.token or "")).first()
        # 分清三种失败：链接是假的、用过了、过期了。用户点开邮件看到的原因要能对上，
        # 否则「无效或已过期」会让人反复重试同一个已经成功的链接。
        if not row:
            log_event(db, user_id=None, ip=ip, signal_hash="", action="verify", outcome="reject", reason_code="token")
            db.commit()
            raise ApiError(400, "token_invalid", "链接无效，请从最新一封邮件重新打开")
        if row.used_at is not None:
            log_event(db, user_id=row.user_id, ip=ip, signal_hash="", action="verify", outcome="reject", reason_code="used")
            db.commit()
            raise ApiError(400, "token_used", "这个链接已经用过了，邮箱已验证，可以直接登录")
        if row.expires_at < utcnow():
            log_event(db, user_id=row.user_id, ip=ip, signal_hash="", action="verify", outcome="reject", reason_code="expired")
            db.commit()
            raise ApiError(400, "token_expired", "链接已过期，请回到注册页重新发送验证信")
        user = db.get(User, row.user_id)
        row.used_at = utcnow()
        if user:
            user.email_verified_at = utcnow()
        log_event(db, user_id=row.user_id, ip=ip, signal_hash="", action="verify", outcome="ok", reason_code="")
        db.commit()
        return {"message": "邮箱已验证，请登录"}
    finally:
        db.close()


@router.post("/resend-verification")
def resend(body: RegisterBody, request: Request):
    settings = get_settings()
    email = body.email.strip().lower()
    ip = client_ip(request)
    db = _db()
    try:
        _require_captcha(body)
        if not rate_ok(f"resend:ip:{ip}", settings.resend_ip_limit, 3600):
            raise ApiError(429, "rate_limited", "操作过于频繁")
        if not rate_ok(f"resend:email:{email}", settings.resend_email_limit, 3600):
            raise ApiError(429, "rate_limited", "操作过于频繁")
        user = db.query(User).filter(User.email == email).first()
        if user and user.email_verified_at:
            raise ApiError(400, "already_registered", "该邮箱已注册，请登录")
        if user:
            db.commit()
            _issue_email(db, user)
        return {"message": "验证信已发送"}
    finally:
        db.close()


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response):
    settings = get_settings()
    email = body.email.strip().lower()
    ip = client_ip(request)
    digest = fingerprint_hash(body.fingerprint)
    db = _db()
    try:
        if not rate_ok(f"login:ip:{ip}", settings.login_ip_limit, 900):
            log_event(db, user_id=None, ip=ip, signal_hash=digest, action="login", outcome="reject", reason_code="rate_ip")
            db.commit()
            raise ApiError(429, "rate_limited", "操作过于频繁")
        fail_key = f"i2mago:loginfail:{sha256_text(email)}"
        fails = int(redis_client().get(fail_key) or 0)
        if fails >= 5:
            _require_captcha(body)
        user = db.query(User).filter(User.email == email).first()
        password_hash = user.password_hash if user else DUMMY_PASSWORD_HASH
        password_matches = verify_password(body.password, password_hash)
        if not user or user.status != "active" or not password_matches:
            redis_client().incr(fail_key)
            redis_client().expire(fail_key, 3600)
            log_event(
                db,
                user_id=user.id if user else None,
                ip=ip,
                signal_hash=digest,
                action="login",
                outcome="reject",
                reason_code="blocked" if user and user.status != "active" else "credentials",
            )
            db.commit()
            raise ApiError(400, "invalid_credentials", "邮箱或密码不正确")
        if user.email_verified_at is None:
            log_event(db, user_id=user.id, ip=ip, signal_hash=digest, action="login", outcome="reject", reason_code="unverified")
            db.commit()
            raise ApiError(403, "email_unverified", "请先完成邮箱验证")
        raw = new_token()
        db.add(SessionToken(user_id=user.id, token_hash=sha256_text(raw), expires_at=session_expiry()))
        remember_fingerprint(db, user.id, body.fingerprint, risk_score(db, body.fingerprint, digest))
        log_event(db, user_id=user.id, ip=ip, signal_hash=digest, action="login", outcome="ok", reason_code="")
        db.commit()
        redis_client().delete(fail_key)
        response.set_cookie(
            COOKIE,
            raw,
            httponly=True,
            samesite="lax",
            secure=settings.cookie_secure,
            max_age=14 * 24 * 3600,
            path="/",
        )
        return {"message": "已登录"}
    finally:
        db.close()


@router.post("/logout")
def logout(request: Request, response: Response):
    raw = request.cookies.get(COOKIE)
    db = _db()
    try:
        if raw:
            row = db.query(SessionToken).filter(SessionToken.token_hash == sha256_text(raw)).first()
            if row:
                row.revoked_at = utcnow()
                db.commit()
        response.delete_cookie(COOKIE, path="/")
        return {"message": "已退出"}
    finally:
        db.close()


@router.get("/session")
def session_probe(request: Request):
    """供页面判断登录态。账号详情走 /api/account。"""
    db = _db()
    try:
        user = read_user(request, db)
        return {"email": user.email}
    finally:
        db.close()
