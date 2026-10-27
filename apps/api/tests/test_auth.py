import json
import uuid

from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import Base, Subject, Task, User
from app.queue import redis_client
from app.security import hash_password
from app.db import engine

ORIGIN = {"origin": "http://localhost:3000"}


def setup_module():
    Base.metadata.create_all(engine)
    client = redis_client()
    for key in client.scan_iter("i2mago:*"):
        client.delete(key)


def test_register_login_and_same_error_for_unknown_email():
    client = TestClient(app)
    email = f"user-{uuid.uuid4().hex[:8]}@example.com"
    body = {"email": email, "password": "secretpass1", "captcha_id": "x", "captcha_answer": "x", "fingerprint": _fp(), "company": ""}
    with _captcha_ok():
        registered = client.post("/api/auth/register", json=body, headers=ORIGIN)
    assert registered.status_code == 200
    assert registered.json()["message"] == "验证信已发送"
    mail = json.loads(redis_client().lpop("i2mago:devmail"))
    token = mail["url"].split("token=")[1]
    verified = client.post("/api/auth/verify-email", json={"token": token}, headers=ORIGIN)
    assert verified.status_code == 200
    logged = client.post(
        "/api/auth/login",
        json={"email": email, "password": "secretpass1", "fingerprint": _fp()},
        headers=ORIGIN,
    )
    assert logged.status_code == 200
    account = client.get("/api/account")
    assert account.status_code == 200
    assert account.json()["email"] == email
    wrong = client.post(
        "/api/auth/login",
        json={"email": email, "password": "wrongpass12", "fingerprint": _fp()},
        headers=ORIGIN,
    )
    missing = client.post(
        "/api/auth/login",
        json={"email": f"missing-{uuid.uuid4().hex[:6]}@example.com", "password": "wrongpass12", "fingerprint": _fp()},
        headers=ORIGIN,
    )
    assert wrong.json()["error"]["message"] == missing.json()["error"]["message"] == "邮箱或密码不正确"


def test_verified_email_cannot_register_again():
    client = TestClient(app)
    email = f"again-{uuid.uuid4().hex[:8]}@example.com"
    _verified_user(email)
    with _captcha_ok():
        response = client.post(
            "/api/auth/register",
            json={"email": email, "password": "secretpass1", "captcha_id": "x", "captcha_answer": "x", "fingerprint": _fp(), "company": ""},
            headers=ORIGIN,
        )
    assert response.status_code == 400
    assert response.json()["error"]["message"] == "该邮箱已注册，请登录"


def test_unverified_cannot_open_account():
    client = TestClient(app)
    email = f"open-{uuid.uuid4().hex[:8]}@example.com"
    with _captcha_ok():
        client.post(
            "/api/auth/register",
            json={"email": email, "password": "secretpass1", "captcha_id": "x", "captcha_answer": "x", "fingerprint": _fp(), "company": ""},
            headers=ORIGIN,
        )
    response = client.post(
        "/api/auth/login",
        json={"email": email, "password": "secretpass1", "fingerprint": _fp()},
        headers=ORIGIN,
    )
    assert response.status_code == 403
    assert response.json()["error"]["message"] == "请先完成邮箱验证"


def test_detection_requires_login_and_hides_other_users_report():
    client = TestClient(app)
    denied = client.post(
        "/api/detections",
        json={"input_text": "轻便水杯", "captcha_id": "x", "captcha_answer": "x", "fingerprint": _fp()},
        headers=ORIGIN,
    )
    assert denied.status_code == 401
    owner = TestClient(app)
    other = TestClient(app)
    _login(owner, f"owner-{uuid.uuid4().hex[:6]}@example.com")
    _login(other, f"other-{uuid.uuid4().hex[:6]}@example.com")
    with _captcha_ok():
        created = owner.post(
            "/api/detections",
            json={"input_text": "轻便水杯", "captcha_id": "x", "captcha_answer": "x", "fingerprint": _fp()},
            headers=ORIGIN,
        )
    assert created.status_code == 200
    assert created.json()["detected_type"] == "category"
    report_id = _insert_report(created.json()["id"])
    hidden = other.get(f"/api/reports/{report_id}")
    assert hidden.status_code == 404


def _fp():
    # 同一次测试里的注册、登录、重试必须用同一个指纹（同一台设备），
    # 但整个测试进程内要唯一：固定指纹会在 fingerprints 表里累积，
    # 把风控分数顶到阈值，导致后续注册被误判为 captcha_retry。
    return _FP


_FP = {
    "language": "zh-CN",
    "timezone": "Asia/Shanghai",
    "screen": "1440x900",
    "canvas": f"c-{uuid.uuid4().hex}",
    "webgl": f"w-{uuid.uuid4().hex}",
}


def _captcha_ok():
    from contextlib import ExitStack
    from unittest.mock import patch

    stack = ExitStack()
    stack.enter_context(patch("app.routes.auth.check_captcha", return_value=True))
    stack.enter_context(patch("app.routes.detections.check_captcha", return_value=True))
    # 测试不能往生产队列里塞真任务：worker 会真的去采样，
    # 白白消耗各平台的 API 额度，还把队列堵住。
    stack.enter_context(patch("app.routes.detections.enqueue", return_value=None))
    return stack


def _verified_user(email: str) -> User:
    from app.models import utcnow

    db = SessionLocal()
    user = User(email=email, password_hash=hash_password("secretpass1"), email_verified_at=utcnow(), status="active")
    db.add(user)
    db.commit()
    db.refresh(user)
    db.close()
    return user


def _login(client: TestClient, email: str):
    _verified_user(email)
    response = client.post(
        "/api/auth/login",
        json={"email": email, "password": "secretpass1", "fingerprint": _fp()},
        headers=ORIGIN,
    )
    assert response.status_code == 200


def _insert_report(task_id: str) -> str:
    from app.models import Report

    db = SessionLocal()
    task = db.get(Task, uuid.UUID(task_id))
    report = Report(task_id=task.id, template="category", summary={"metrics": {"category_mention": {"num": 0, "den": 1, "ratio": 0}}}, advice=[])
    db.add(report)
    db.commit()
    db.refresh(report)
    report_id = str(report.id)
    db.close()
    return report_id
