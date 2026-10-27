"""验证信通过自有 SMTP 发出。未配置 SMTP 时，开发环境把链接写入本地文件。"""

import json
import logging
import smtplib
from email.message import EmailMessage
from pathlib import Path

from app.config import ROOT, get_settings
from app.queue import redis_client

logger = logging.getLogger("i2mago.mail")


def send_verification(email: str, raw_token: str) -> None:
    settings = get_settings()
    link = f"{settings.app_origin}/verify-email?token={raw_token}"
    if settings.smtp_host:
        _send_smtp(email, link)
        return
    if settings.app_env == "production":
        logger.error("生产环境未配置 SMTP，验证信未发出")
        raise RuntimeError("smtp_unconfigured")
    record = {"email": email, "url": link}
    redis_client().lpush("i2mago:devmail", json.dumps(record, ensure_ascii=False))
    path = Path(ROOT) / ".local" / "mail.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(link + "\n")
    logger.info("开发环境验证信已写入本地邮件队列，收件人=%s", email)


def _send_smtp(email: str, link: str) -> None:
    settings = get_settings()
    message = EmailMessage()
    message["Subject"] = "验证你的 i2magoGeo 邮箱"
    message["From"] = settings.smtp_from or settings.smtp_user
    message["To"] = email
    message.set_content(
        "打开下面的链接完成邮箱验证。链接 24 小时内有效，只能使用一次。\n\n" + link + "\n"
    )
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as client:
        if settings.smtp_tls:
            client.starttls()
        if settings.smtp_user:
            client.login(settings.smtp_user, settings.smtp_password)
        client.send_message(message)
