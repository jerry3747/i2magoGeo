"""独立工作进程。API 只负责入队。

进程不是并发单位：一个进程内同时跑 MAX_CONCURRENT_TASKS 个任务，各自独立事件
循环（见 dispatch.py）。WORKER_COUNT 只决定 CPU 并行度，通常 1–2 个就够。
"""

import os

# 必须在 import app.db 之前标记角色：连接池按角色取值，worker 用小的那份。
os.environ.setdefault("I2MAGO_ROLE", "worker")

import asyncio
import json
import logging
import socket
import sys

from app.config import get_settings
from app.db import engine
from app.migrations import ensure_schema
from app.queue import QUEUE_KEY, redis_client
from app.worker.dispatch import TaskRunner, beat_payload
from app.worker.pipeline import expire_confirmations, run_draft, run_task

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("i2mago.worker")

settings = get_settings()
HEARTBEAT_PREFIX = "i2mago:worker:hb"
HEARTBEAT_TTL = 30
HOST = socket.gethostname()
PID = os.getpid()


async def handle(kind: str, item_id: str) -> None:
    if kind == "task":
        await run_task(item_id)
    elif kind == "draft":
        await run_draft(item_id)
    else:
        logger.warning("未知的队列消息类型 %s", kind)


def make_beat(client, capacity: int):
    def beat(busy: int, tasks: list[str]) -> None:
        key = f"{HEARTBEAT_PREFIX}:{HOST}:{PID}"
        try:
            client.set(key, json.dumps(beat_payload(PID, HOST, busy, capacity, tasks)), ex=HEARTBEAT_TTL)
        except Exception:
            logger.warning("心跳写入失败", exc_info=True)

    return beat


async def housekeeping() -> None:
    """确认超时清理，跟任务调度分开跑，别占着任务槽位。"""
    while True:
        try:
            await asyncio.to_thread(expire_confirmations)
        except Exception:
            logger.warning("确认超时清理失败", exc_info=True)
        await asyncio.sleep(60)


async def loop() -> None:
    capacity = settings.max_concurrent_tasks
    client = redis_client()
    runner = TaskRunner(handle, concurrency=capacity, on_beat=make_beat(client, capacity))
    logger.info("worker %s 就绪，最多同时处理 %d 个任务", PID, capacity)
    await asyncio.gather(
        runner.serve(client, QUEUE_KEY),
        housekeeping(),
    )


def main() -> None:
    # worker 也可能先于 API 启动，自己把表结构补齐，别依赖别人。
    ensure_schema(engine)
    asyncio.run(loop())


if __name__ == "__main__":
    main()
