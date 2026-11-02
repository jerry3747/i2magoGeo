"""任务调度：并发单位是「一个用户的检测」，不是「一个进程」。

原来是一个 worker 进程一次只跑一个任务，想支持 10 个人同时检测就得起 10 个
进程——每个进程 80MB 内存、一套连接池、一套客户端，还要各自 brpop 抢队列。
并发度被绑死在进程数上，这是错的：用户点一次检测就该有自己的执行单元。

现在进程只是容器：消费循环持续拉任务，每个任务丢进线程池，各自跑一个独立的
事件循环。进程数只影响 CPU 并行度，跟能接多少用户无关。

为什么用线程、而不是单 loop 里 create_task：
pipeline 的 DB 访问是同步 SQLAlchemy，放在同一个 loop 里会互相阻塞——一次批量
INSERT 或连接池排队就能让其他所有任务一起卡住。每个任务独占线程和独立 loop，
阻塞只影响自己；顺带真正并行化的还有大块 JSON 解析（答案与信源的体积很大）。
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import Future, ThreadPoolExecutor

logger = logging.getLogger("i2mago.dispatch")

Handler = Callable[[str, str], Awaitable[None]]


class TaskRunner:
    """按任务并发地从队列取活。

    handler(kind, item_id) 是 async 函数，会在独立线程里用 asyncio.run 执行。
    """

    def __init__(self, handler: Handler, concurrency: int = 6, on_beat=None):
        self.handler = handler
        self.concurrency = max(1, int(concurrency))
        self.on_beat = on_beat
        self.pool = ThreadPoolExecutor(max_workers=self.concurrency, thread_name_prefix="task")
        self.running: dict[str, Future] = {}

    # ---------------------------------------------------------------- 线程侧

    def _run(self, kind: str, item_id: str) -> None:
        """在线程里建一个全新事件循环跑任务。"""
        try:
            asyncio.run(self.handler(kind, item_id))
        except Exception:
            # 任务内部的失败已经在 pipeline 里落库，这里只兜住意外崩溃，
            # 绝不能让一个任务的异常把线程池里的线程带走。
            logger.exception("任务 %s 线程内异常退出", item_id[:8])

    # ---------------------------------------------------------------- 主循环侧

    def _reap(self) -> None:
        for item_id in [k for k, fut in self.running.items() if fut.done()]:
            fut = self.running.pop(item_id)
            if fut.exception():
                logger.error("任务 %s 结束但带异常：%s", item_id[:8], fut.exception())

    async def serve(self, client, queue_key: str, poll_timeout: int = 2) -> None:
        """主循环。只有空闲槽位时才去队列取活，避免抢了任务却排不上线程。"""
        while True:
            self._reap()
            if self.on_beat:
                self.on_beat(len(self.running), list(self.running))

            if len(self.running) < self.concurrency:
                # brpop 是同步阻塞的，丢到线程里等，别卡住这个 loop。
                item = await asyncio.to_thread(client.brpop, queue_key, poll_timeout)
                if item:
                    kind, item_id = item[1].split(":", 1)
                    logger.info("受理 %s %s（在跑 %d/%d）", kind, item_id[:8], len(self.running) + 1, self.concurrency)
                    fut = asyncio.get_running_loop().run_in_executor(self.pool, self._run, kind, item_id)
                    self.running[item_id] = fut
                    continue
            await asyncio.sleep(0.3)

    def shutdown(self) -> None:
        self.pool.shutdown(wait=False)


def beat_payload(pid: int, host: str, busy: int, capacity: int, tasks: list[str]) -> dict:
    """心跳内容。current 保留成字符串，后台监控页直接显示。"""
    short = [t[:8] for t in tasks]
    return {
        "pid": pid,
        "host": host,
        "beat_at": time.time(),
        "busy": busy,
        "capacity": capacity,
        "current": ", ".join(short),
    }
