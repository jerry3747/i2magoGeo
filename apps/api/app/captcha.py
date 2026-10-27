"""自建图片人机验证。不调用按条收费的短信或验证服务。"""

import io
import os
import random
import uuid

from PIL import Image, ImageDraw, ImageFont

from app.queue import redis_client
from app.security import sha256_text

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\consola.ttf",
)


def issue_captcha() -> dict:
    answer = "".join(random.choice(ALPHABET) for _ in range(4))
    captcha_id = uuid.uuid4().hex
    redis_client().setex(f"i2mago:captcha:{captcha_id}", 300, sha256_text(answer.lower()))
    return {"captcha_id": captcha_id, "image": _png_data_url(answer)}


def check_captcha(captcha_id: str, answer: str) -> bool:
    """答对才作废。答错保留原图，避免用户改一个字符后验证码已经失效。"""
    if not captcha_id or not answer:
        return False
    key = f"i2mago:captcha:{captcha_id}"
    client = redis_client()
    stored = client.get(key)
    if not stored:
        return False
    if stored != sha256_text(answer.strip().lower()):
        return False
    client.delete(key)
    return True


def _font(size: int) -> ImageFont.ImageFont:
    for path in _FONT_CANDIDATES:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _png_data_url(answer: str) -> str:
    import base64

    width, height = 196, 68
    image = Image.new("RGB", (width, height), (247, 243, 234))
    draw = ImageDraw.Draw(image)
    font = _font(36)
    cursor = 16
    for char in answer:
        bbox = draw.textbbox((0, 0), char, font=font)
        glyph_width = bbox[2] - bbox[0]
        glyph_height = bbox[3] - bbox[1]
        top = (height - glyph_height) // 2 - bbox[1] + random.randint(-2, 2)
        draw.text((cursor, top), char, font=font, fill=(27, 25, 20))
        cursor += glyph_width + 12
    for offset in (10, height - 12):
        draw.line((8, offset, width - 8, offset + random.randint(-2, 2)), fill=(196, 122, 74))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"
