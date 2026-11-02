"""独立工作进程。API 只负责入队。"""

import os

# 必须在 import app.db 之前标记角色：连接池按角色取值，worker 用小的那份。
os.environ.setdefault("I2MAGO_ROLE", "worker")

import asyncio
import logging
import sys
import time

from app.db import engine
from app.migrations import ensure_schema
from app.queue import QUEUE_KEY, redis_client
from app.worker.pipeline import expire_confirmations, run_draft, run_task

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("i2mago.worker")


HEARTBEAT_PREFIX = "i2mago:worker:hb"
HEARTBEAT_TTL = 30


def beat(client, current: str = "") -> None:
    """每轮写一次心跳。后台据此判断 worker 是否还活着、正在跑什么。"""
    import json
    import os
    import socket

    key = f"{HEARTBEAT_PREFIX}:{socket.gethostname()}:{os.getpid()}"
    payload = {
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "beat_at": time.time(),
        "current": current,
    }
    try:
        client.set(key, json.dumps(payload), ex=HEARTBEAT_TTL)
    except Exception:
        logger.warning("心跳写入失败", exc_info=True)


async def loop() -> None:
    client = redis_client()
    while True:
        beat(client)
        expire_confirmations()
        item = client.brpop(QUEUE_KEY, timeout=5)
        if not item:
            await asyncio.sleep(0.1)
            continue
        kind, item_id = item[1].split(":", 1)
        logger.info("开始处理 %s %s", kind, item_id)
        beat(client, f"{kind}:{item_id}")
        if kind == "task":
            await run_task(item_id)
        elif kind == "draft":
            await run_draft(item_id)


def main() -> None:
    # worker 也可能先于 API 启动，自己把表结构补齐，别依赖别人。
    ensure_schema(engine)
    asyncio.run(loop())


if __name__ == "__main__":
    main()
