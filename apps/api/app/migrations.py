"""轻量迁移。没有 alembic：建表靠 create_all，老表补列靠 ALTER。

为什么两件事都要做：create_all 对已存在的表是 no-op，所以给 tasks/samples/users
加字段时它什么都不会做；新表（usage_events / price_rules / provider_ledger）则
只能靠它创建。两条路径缺一不可。

所有语句都带 IF NOT EXISTS，每次启动执行是幂等的，耗时几毫秒。
"""

import logging

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.config import get_settings
from app.models import Base

logger = logging.getLogger("i2mago.migrations")

ALTERS = (
    # 管理员标识
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_admin boolean NOT NULL DEFAULT false",
    # 任务成本快照
    "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS cost_amount numeric(12,6) NOT NULL DEFAULT 0",
    "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS cost_currency varchar(8) NOT NULL DEFAULT 'CNY'",
    "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS cost_method varchar(16) NOT NULL DEFAULT 'unknown'",
    # 样本用量与成本
    "ALTER TABLE samples ADD COLUMN IF NOT EXISTS usage jsonb NOT NULL DEFAULT '{}'::jsonb",
    "ALTER TABLE samples ADD COLUMN IF NOT EXISTS prompt_tokens integer NOT NULL DEFAULT 0",
    "ALTER TABLE samples ADD COLUMN IF NOT EXISTS completion_tokens integer NOT NULL DEFAULT 0",
    "ALTER TABLE samples ADD COLUMN IF NOT EXISTS cached_tokens integer NOT NULL DEFAULT 0",
    "ALTER TABLE samples ADD COLUMN IF NOT EXISTS chat_calls integer NOT NULL DEFAULT 0",
    "ALTER TABLE samples ADD COLUMN IF NOT EXISTS search_calls integer NOT NULL DEFAULT 0",
    "ALTER TABLE samples ADD COLUMN IF NOT EXISTS cost_amount numeric(12,6) NOT NULL DEFAULT 0",
    "ALTER TABLE samples ADD COLUMN IF NOT EXISTS cost_currency varchar(8) NOT NULL DEFAULT 'CNY'",
    "ALTER TABLE samples ADD COLUMN IF NOT EXISTS cost_method varchar(16) NOT NULL DEFAULT 'unknown'",
)

# 后台全是「按时间倒序 + 按状态/用户过滤」的跨用户查询，缺的都是 created_at。
INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_tasks_created_at ON tasks (created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_tasks_status_created ON tasks (status, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_tasks_user_created ON tasks (user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_samples_created_at ON samples (created_at)",
    "CREATE INDEX IF NOT EXISTS ix_samples_task_provider_status ON samples (task_id, provider, status)",
    "CREATE INDEX IF NOT EXISTS ix_samples_provider_created ON samples (provider, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_quota_ledger_created_at ON quota_ledger (created_at)",
    "CREATE INDEX IF NOT EXISTS ix_quota_ledger_user_created ON quota_ledger (user_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_subjects_user_created ON subjects (user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_users_created_at ON users (created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_usage_events_created_at ON usage_events (created_at)",
    "CREATE INDEX IF NOT EXISTS ix_usage_events_provider_created ON usage_events (provider, created_at)",
)


def ensure_schema(engine: Engine) -> None:
    """建新表 → 补老列 → 建索引 → 授予管理员。启动时调用，可重复执行。"""
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        for statement in ALTERS:
            conn.execute(text(statement))
        for statement in INDEXES:
            conn.execute(text(statement))
    promote_admins(engine)


def promote_admins(engine: Engine) -> list[str]:
    """把 ADMIN_EMAILS 里的账号置为管理员。返回实际被提升的邮箱。"""
    raw = getattr(get_settings(), "admin_emails", "") or ""
    emails = [item.strip().lower() for item in raw.split(",") if item.strip()]
    if not emails:
        return []
    with engine.begin() as conn:
        rows = conn.execute(
            text("UPDATE users SET is_admin = true WHERE lower(email) = ANY(:emails) RETURNING email"),
            {"emails": emails},
        ).fetchall()
    promoted = [row[0] for row in rows]
    if promoted:
        logger.info("已授予管理员：%s", ", ".join(promoted))
    return promoted
