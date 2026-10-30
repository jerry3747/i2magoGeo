"""独立工作进程。API 只负责入队。"""

import asyncio
import logging
import sys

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


async def loop() -> None:
    client = redis_client()
    while True:
        expire_confirmations()
        item = client.brpop(QUEUE_KEY, timeout=5)
        if not item:
            await asyncio.sleep(0.1)
            continue
        kind, item_id = item[1].split(":", 1)
        logger.info("开始处理 %s %s", kind, item_id)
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
