"""Redis 队列与计数。"""

from redis import Redis

from app.config import get_settings

QUEUE_KEY = "i2mago:queue"


def redis_client() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=True)


def enqueue(kind: str, item_id: str) -> None:
    redis_client().lpush(QUEUE_KEY, f"{kind}:{item_id}")


def allow_fixed_window(key: str, limit: int, window_seconds: int) -> bool:
    """固定窗口计数。返回 True 表示未超限。"""
    client = redis_client()
    namespaced = f"i2mago:rl:{key}"
    count = client.incr(namespaced)
    if count == 1:
        client.expire(namespaced, window_seconds)
    return int(count) <= limit
