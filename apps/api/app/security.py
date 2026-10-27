"""密码、令牌与指纹哈希。不记录原文。"""

import hashlib
import json
import secrets

import bcrypt

DUMMY_PASSWORD_HASH = bcrypt.hashpw(b"timing-placeholder", bcrypt.gensalt(rounds=12)).decode()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def new_token() -> str:
    return secrets.token_urlsafe(32)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def fingerprint_hash(signals: dict | None) -> str:
    """只对提交的信号做规范化哈希，不保留画布原图。"""
    payload = signals or {}
    keys = ("language", "timezone", "screen", "canvas", "webgl")
    canonical = {key: str(payload.get(key) or "") for key in keys}
    raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True)
    return sha256_text(raw)


def fingerprint_complete(signals: dict | None) -> bool:
    payload = signals or {}
    return all(str(payload.get(key) or "").strip() for key in ("language", "timezone", "screen", "canvas", "webgl"))
