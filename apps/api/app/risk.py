"""频率、指纹风险分和安全日志。"""

import ipaddress
from datetime import timedelta

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Fingerprint, RiskEvent, utcnow
from app.queue import allow_fixed_window
from app.security import fingerprint_complete, fingerprint_hash

HIGH_RISK = 70


def client_ip(request) -> str:
    host = request.client.host if request.client else ""
    forwarded = request.headers.get("x-forwarded-for", "")
    if host in {"127.0.0.1", "::1"} and forwarded:
        return forwarded.split(",")[0].strip()
    return host or ""


def subnet_key(ip: str) -> str:
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ip or "unknown"
    if isinstance(address, ipaddress.IPv4Address):
        parts = ip.split(".")
        return ".".join(parts[:3]) if len(parts) == 4 else ip
    return ":".join(ip.split(":")[:4])


def log_event(db: Session, *, user_id, ip: str, signal_hash: str, action: str, outcome: str, reason_code: str = "") -> None:
    db.add(
        RiskEvent(
            user_id=user_id,
            ip=ip[:64],
            signal_hash=signal_hash[:64],
            action=action,
            outcome=outcome,
            reason_code=reason_code[:64],
        )
    )


def remember_fingerprint(db: Session, user_id, signals: dict | None, score: int) -> str:
    digest = fingerprint_hash(signals)
    db.add(Fingerprint(user_id=user_id, signal_hash=digest, risk_score=score, created_at=utcnow()))
    return digest


def risk_score(db: Session, signals: dict | None, digest: str) -> int:
    """分数只决定要不要再验一次，不按指纹封禁。"""
    score = 0 if fingerprint_complete(signals) else 50
    cutoff = utcnow() - timedelta(hours=1)
    recent = (
        db.query(Fingerprint)
        .filter(Fingerprint.signal_hash == digest, Fingerprint.created_at >= cutoff)
        .count()
    )
    if recent >= 3:
        score += 40
    emails = (
        db.query(Fingerprint.user_id)
        .filter(Fingerprint.signal_hash == digest, Fingerprint.user_id.is_not(None))
        .distinct()
        .count()
    )
    if emails >= 3:
        score += 40
    return score


def rate_ok(action_key: str, limit: int, window_seconds: int) -> bool:
    return allow_fixed_window(action_key, limit, window_seconds)


def settings_limits():
    return get_settings()
