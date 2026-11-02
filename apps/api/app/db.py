"""数据库会话。"""

import os
from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

settings = get_settings()

# 连接池按进程角色分开配。Postgres 的 max_connections 默认只有 100，而
# 「每个进程都开 20 个」在 5 个 worker 时就会撞顶，所以不能一刀切：
#   - API：要同时接很多 HTTP 请求，给足 20；
#   - worker：一次跑 MAX_CONCURRENT_TASKS 个任务，每个任务同一时刻占一条连接，
#     按并发数自动取值即可。
# 总量 = (API 20) + worker 进程数 × (并发任务数 + 2)。
_ROLE = os.environ.get("I2MAGO_ROLE", "api")
if _ROLE == "worker":
    _pool_size = settings.worker_db_pool_size or (settings.max_concurrent_tasks + 2)
    _max_overflow = settings.worker_db_max_overflow
else:
    _pool_size, _max_overflow = settings.db_pool_size, settings.db_max_overflow

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=_pool_size,
    max_overflow=_max_overflow,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
