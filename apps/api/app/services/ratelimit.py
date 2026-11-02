"""跨进程的平台并发闸门。

原来每个任务各自开一个 asyncio.Semaphore，一个任务是 N 并发，两个任务并行就是
2N——直接撞平台限流。多 worker 之后必须有一个**全局**的并发上限，这里用 Redis
的槽位实现：

- 每个平台有 limit 个槽位，key 是 `i2mago:slot:{platform}:{i}`
- 占用即 SET NX EX，拿到就干活，干完 DEL
- 槽位带 TTL，进程崩溃没来得及释放也会自动过期，不会永久占死

比计数器简单：计数器的 DECR 一旦漏掉就永久漂移，槽位靠 TTL 自愈。
"""

import asyncio
import logging
import os
import time
import uuid

from app.queue import redis_client

logger = logging.getLogger("i2mago.ratelimit")

# 单次调用的最长占用时间。平台调用一般 20–150 秒，给足余量。
SLOT_TTL = 180
_WORKER_ID = f"{os.getpid()}-{uuid.uuid4().hex[:6]}"


def _key(platform: str, index: int) -> str:
    return f"i2mago:slot:{platform}:{index}"


async def acquire(platform: str, limit: int, timeout: float = 180.0) -> str | None:
    """占一个槽位，返回释放用的 key；超时返回 None。

    超时后仍可继续（调用方决定是否放行），但会记一条日志——说明平台的并发上限
    压不住当前的负载，需要调低任务并发或提高限额。
    """
    limit = max(1, int(limit))
    client = redis_client()
    deadline = time.monotonic() + timeout
    while True:
        for index in range(limit):
            key = _key(platform, index)
            if client.set(key, _WORKER_ID, nx=True, ex=SLOT_TTL):
                return key
        if time.monotonic() >= deadline:
            logger.warning("平台 %s 的 %d 个槽位被占满超过 %.0fs，本次放行", platform, limit, timeout)
            return None
        await asyncio.sleep(0.2)


def release(key: str | None) -> None:
    if not key:
        return
    try:
        redis_client().delete(key)
    except Exception:
        logger.warning("释放槽位失败 %s", key, exc_info=True)


def usage(platforms: list[str], limits: dict[str, int]) -> dict[str, dict]:
    """当前槽位占用情况，给后台监控用。"""
    client = redis_client()
    snapshot = {}
    for platform in platforms:
        limit = max(1, int(limits.get(platform) or 1))
        busy = sum(1 for index in range(limit) if client.exists(_key(platform, index)))
        snapshot[platform] = {"used": busy, "limit": limit}
    return snapshot
