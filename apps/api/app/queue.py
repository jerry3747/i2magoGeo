"""Redis 队列与计数。"""

from functools import lru_cache

from redis import Redis

from app.config import get_settings

QUEUE_KEY = "i2mago:queue"
# 单进程内共享的连接池。并发任务数 + API 请求数决定的，64 足够，
# 超出时 redis-py 会抛 MaxConnectionsError 而不是无限开连接。
POOL_SIZE = 64


@lru_cache(maxsize=4)
def _client(url: str) -> Redis:
    return Redis.from_url(url, decode_responses=True, max_connections=POOL_SIZE)


def redis_client() -> Redis:
    """进程内单例。

    原来每次调用都新建一个客户端，等于每次新建一个连接池——低并发时看不出来，
    但 8 个任务一起轮询平台槽位时（每个在等的协程每 0.2 秒查一次），会变成每秒
    几百次「开连接、用完丢弃」，fd 和内存都在无谓地翻。redis-py 的同步客户端是
    线程安全的，共享一个即可。
    """
    return _client(get_settings().redis_url)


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
