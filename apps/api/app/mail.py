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
    link = f"{settings.public_origin}/verify-email?token={raw_token}"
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


def _plain_body(link: str) -> str:
    return (
        "点击下面的链接完成邮箱验证（24 小时内有效，只能使用一次）：\n\n"
        + link
        + "\n\n如果不是你本人操作，忽略这封邮件即可。\n"
    )


def _html_body(link: str) -> str:
    """正文里直接渲染一个可点的按钮。

    邮件客户端不认外部样式表，也不认大部分现代 CSS，所以全部走 inline、
    表格布局、纯色，不依赖图片（图片默认被拦截，按钮就没了）。
    配色跟站点一致：品牌绿 #2fbe6a，深色文字 #12140f。
    """
    button = (
        f'<a href="{link}" target="_blank" '
        'style="display:inline-block;padding:13px 34px;background:#2fbe6a;color:#ffffff;'
        "font-size:15px;font-weight:600;line-height:20px;text-decoration:none;"
        'border-radius:8px;">验证邮箱</a>'
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>验证你的 i2magoGeo 邮箱</title>
</head>
<body style="margin:0;padding:0;background:#f4f5f3;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#f4f5f3;">
  <tr>
    <td align="center" style="padding:36px 14px;">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
             style="max-width:560px;background:#ffffff;border:1px solid #e4e6e2;border-radius:14px;">
        <tr>
          <td style="padding:30px 34px 0 34px;font-family:-apple-system,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;">
            <div style="font-size:15px;font-weight:600;color:#12140f;letter-spacing:.3px;">i2magoGeo</div>
          </td>
        </tr>
        <tr>
          <td style="padding:22px 34px 0 34px;font-family:-apple-system,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;">
            <h1 style="margin:0;font-size:21px;line-height:1.45;font-weight:600;color:#12140f;">确认你的邮箱</h1>
            <p style="margin:12px 0 0 0;font-size:14px;line-height:1.75;color:#5c6157;">
              你正在注册 i2magoGeo。点击下面的按钮完成验证，之后就可以开始检测了。
            </p>
          </td>
        </tr>
        <tr>
          <td style="padding:26px 34px 0 34px;font-family:-apple-system,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;">
            {button}
          </td>
        </tr>
        <tr>
          <td style="padding:26px 34px 0 34px;font-family:-apple-system,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;">
            <p style="margin:0;font-size:12.5px;line-height:1.7;color:#8a8f84;">按钮打不开时，复制这个链接到浏览器打开：</p>
            <p style="margin:6px 0 0 0;font-size:12px;line-height:1.65;color:#2fbe6a;word-break:break-all;">{link}</p>
          </td>
        </tr>
        <tr>
          <td style="padding:24px 34px 0 34px;"><div style="height:1px;background:#eceee9;"></div></td>
        </tr>
        <tr>
          <td style="padding:16px 34px 30px 34px;font-family:-apple-system,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;">
            <p style="margin:0;font-size:12px;line-height:1.75;color:#8a8f84;">
              链接 24 小时内有效，只能使用一次。<br>
              如果不是你本人操作，忽略这封邮件即可，账号不会被激活。
            </p>
          </td>
        </tr>
      </table>
      <div style="max-width:560px;margin:16px auto 0 auto;font-family:-apple-system,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;font-size:11.5px;color:#a8ada2;text-align:center;">
        这封邮件由系统自动发出，请勿直接回复。
      </div>
    </td>
  </tr>
</table>
</body>
</html>"""


def _send_smtp(email: str, link: str) -> None:
    settings = get_settings()
    message = EmailMessage()
    message["Subject"] = "验证你的 i2magoGeo 邮箱"
    message["From"] = settings.smtp_from or settings.smtp_user
    message["To"] = email
    # 纯文本兜底 + HTML 正文。邮件客户端优先渲染 HTML，不支持的退回收到的纯文本。
    message.set_content(_plain_body(link))
    message.add_alternative(_html_body(link), subtype="html")
    # 465 是隐式 SSL（连上就是加密的），587/25 是明文连接再 STARTTLS。
    # 国内邮箱（QQ 企业邮、腾讯企业邮、阿里云）基本都只给 465，用错方式连不上。
    try:
        if settings.smtp_port == 465:
            client = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=20)
        else:
            client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20)
        with client:
            if settings.smtp_port != 465 and settings.smtp_tls:
                client.starttls()
            if settings.smtp_user:
                client.login(settings.smtp_user, settings.smtp_password)
            client.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        # 账号密码错、端口选错、发件域没备案，都会走到这里。日志留全，别只回 500。
        logger.error(
            "SMTP 发送失败 host=%s port=%s from=%s err=%s",
            settings.smtp_host,
            settings.smtp_port,
            message["From"],
            exc,
        )
        raise RuntimeError("smtp_failed") from exc


if __name__ == "__main__":
    # 自检：python -m app.mail you@example.com
    # 按当前 .env 发一封真实验证信，用来确认 SMTP 配通了没有。
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else ""
    if not target:
        raise SystemExit("用法：python -m app.mail 收件人邮箱")
    send_verification(target, "self-check-token")
    print(f"已尝试发送到 {target}，配置为 host={get_settings().smtp_host or '(空，走本地文件)'}")

