"""运营后台接口。所有端点第一行都必须过 read_admin。

这里的查询是跨用户的，和业务接口「只看自己」的隔离口径不同，所以：
- 每个端点都直接调 read_admin，不依赖外层装饰器
- 写操作（补配额、记余额）记一条 RiskEvent 做审计
- 返回体里绝不出现 password_hash / token_hash / 任何 API key
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import desc, func, or_, select, text

from app.config import get_settings
from app.db import SessionLocal
from app.deps import read_admin
from app.errors import ApiError
from app.models import (
    Cognition,
    Mention,
    ProviderLedger,
    QuotaLedger,
    Query,
    Report,
    RiskEvent,
    Sample,
    Subject,
    Task,
    UsageEvent,
    User,
    utcnow,
)
from app.queue import QUEUE_KEY, allow_fixed_window, redis_client
from app.risk import client_ip, log_event
from app.services import apm
from app.services.usage import recent_events
from app.quota import day_start, remaining

router = APIRouter(prefix="/api/admin")

TERMINAL = ("completed", "partial", "failed", "cancelled")
PLATFORMS = ("deepseek", "kimi", "doubao", "yuanbao", "qwen", "internal")
HEARTBEAT_PREFIX = "i2mago:worker:hb"


def _parse(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise ApiError(404, "not_found", "记录不存在") from exc


def _paged(page: int, page_size: int) -> tuple[int, int]:
    page = max(1, page)
    page_size = min(100, max(1, page_size))
    return (page - 1) * page_size, page_size


def _since(hours: int) -> datetime:
    return utcnow() - timedelta(hours=hours)


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def _guard(request: Request, db) -> User:
    """管理员 + 写操作限流。读接口也用，成本很低。"""
    user = read_admin(request, db)
    return user


# ---------------------------------------------------------------- 概览


@router.get("/overview")
def overview(request: Request):
    db = SessionLocal()
    try:
        _guard(request, db)
        start = day_start()

        today_tasks = (
            db.query(Task.status, func.count(Task.id)).filter(Task.created_at >= start).group_by(Task.status).all()
        )
        by_status = {status: count for status, count in today_tasks}
        today_total = sum(by_status.values())

        new_users = db.query(func.count(User.id)).filter(User.created_at >= start).scalar() or 0
        total_users = db.query(func.count(User.id)).scalar() or 0

        sample_rows = (
            db.query(Sample.status, func.count(Sample.id))
            .filter(Sample.created_at >= start)
            .group_by(Sample.status)
            .all()
        )
        sample_ok = sum(count for status, count in sample_rows if status == "succeeded")
        sample_failed = sum(count for status, count in sample_rows if status != "succeeded")

        cost_today = (
            db.query(func.coalesce(func.sum(UsageEvent.amount), 0))
            .filter(UsageEvent.created_at >= start, UsageEvent.method == "measured")
            .scalar()
            or 0
        )
        tokens_today = (
            db.query(
                func.coalesce(func.sum(UsageEvent.prompt_tokens + UsageEvent.completion_tokens), 0)
            )
            .filter(UsageEvent.created_at >= start)
            .scalar()
            or 0
        )
        unpriced_today = (
            db.query(func.count(UsageEvent.id))
            .filter(UsageEvent.created_at >= start, UsageEvent.method == "unpriced")
            .scalar()
            or 0
        )

        queue_len = int(redis_client().llen(QUEUE_KEY) or 0)
        workers = _workers()
        stuck = _stuck_tasks(db)

        alerts = []
        if queue_len and not workers:
            alerts.append({"code": "worker_offline", "level": "danger", "text": f"队列积压 {queue_len} 条，但没有 worker 心跳"})
        if stuck:
            alerts.append({"code": "stuck_tasks", "level": "warn", "text": f"{len(stuck)} 个任务卡在运行中超过 30 分钟"})
        if unpriced_today:
            alerts.append({"code": "unpriced", "level": "warn", "text": f"今日有 {unpriced_today} 条消耗未配置单价，成本未计入"})
        total_samples = sample_ok + sample_failed
        if total_samples >= 20 and sample_ok / total_samples < 0.9:
            alerts.append(
                {"code": "low_success_rate", "level": "danger", "text": f"今日采样成功率 {sample_ok / total_samples:.0%}，低于 90%"}
            )

        recent = (
            db.query(Task, User.email, Subject.input_text)
            .join(User, User.id == Task.user_id)
            .join(Subject, Subject.id == Task.subject_id)
            .order_by(desc(Task.created_at))
            .limit(10)
            .all()
        )

        return {
            "today": {
                "tasks": today_total,
                "by_status": by_status,
                "users_new": new_users,
                "samples": total_samples,
                "sample_ok": sample_ok,
                "sample_ok_rate": round(sample_ok / total_samples * 100, 1) if total_samples else None,
                "tokens": int(tokens_today),
                "cost": round(float(cost_today), 6),
                "unpriced": int(unpriced_today),
            },
            "totals": {"users": total_users},
            "queue": {"length": queue_len, "workers": len(workers)},
            "alerts": alerts,
            "recent_tasks": [
                {
                    "id": str(task.id),
                    "email": email,
                    "input_text": input_text,
                    "kind": task.kind,
                    "status": task.status,
                    "error_code": task.error_code,
                    "created_at": _iso(task.created_at),
                    "cost_amount": float(task.cost_amount or 0),
                    "cost_method": task.cost_method,
                }
                for task, email, input_text in recent
            ],
        }
    finally:
        db.close()


def _workers() -> list[dict]:
    client = redis_client()
    now = datetime.now(timezone.utc).timestamp()
    workers = []
    for key in client.scan_iter(f"{HEARTBEAT_PREFIX}:*"):
        raw = client.get(key)
        if not raw:
            continue
        try:
            item = json.loads(raw)
        except ValueError:
            continue
        item["alive"] = now - float(item.get("beat_at") or 0) < 60
        workers.append(item)
    return workers


def _stuck_tasks(db, minutes: int = 30) -> list[dict]:
    cutoff = utcnow() - timedelta(minutes=minutes)
    rows = (
        db.query(Task)
        .filter(Task.status.like("running\\_%"), Task.created_at < cutoff)
        .order_by(desc(Task.created_at))
        .limit(20)
        .all()
    )
    return [
        {"id": str(task.id), "status": task.status, "created_at": _iso(task.created_at)}
        for task in rows
    ]


# ---------------------------------------------------------------- 用户


@router.get("/users")
def users(request: Request, q: str = "", page: int = 1, page_size: int = 30):
    db = SessionLocal()
    try:
        _guard(request, db)
        query = db.query(User)
        if q.strip():
            needle = f"%{q.strip().lower()}%"
            query = query.filter(func.lower(User.email).like(needle))
        total = query.count()
        offset, limit = _paged(page, page_size)
        rows = query.order_by(desc(User.created_at)).offset(offset).limit(limit).all()
        ids = [row.id for row in rows]

        start = day_start()
        quota_map = {}
        task_map = {}
        cost_map = {}
        last_map = {}
        if ids:
            for user_id, delta in (
                db.query(QuotaLedger.user_id, func.coalesce(func.sum(QuotaLedger.delta), 0))
                .filter(QuotaLedger.user_id.in_(ids), QuotaLedger.created_at >= start)
                .group_by(QuotaLedger.user_id)
                .all()
            ):
                quota_map[user_id] = int(delta or 0)
            for user_id, count, amount, last in (
                db.query(
                    Task.user_id,
                    func.count(Task.id),
                    func.coalesce(func.sum(Task.cost_amount), 0),
                    func.max(Task.created_at),
                )
                .filter(Task.user_id.in_(ids))
                .group_by(Task.user_id)
                .all()
            ):
                task_map[user_id] = int(count or 0)
                cost_map[user_id] = round(float(amount or 0), 6)
                last_map[user_id] = last
            today_map = dict(
                db.query(Task.user_id, func.count(Task.id))
                .filter(Task.user_id.in_(ids), Task.created_at >= start)
                .group_by(Task.user_id)
                .all()
            )
        else:
            today_map = {}

        daily = get_settings().daily_detection_quota
        items = [
            {
                "id": str(row.id),
                "email": row.email,
                "status": row.status,
                "is_admin": bool(row.is_admin),
                "email_verified": row.email_verified_at is not None,
                "created_at": _iso(row.created_at),
                "today_remaining": daily + quota_map.get(row.id, 0),
                "daily_quota": daily,
                "today_tasks": int(today_map.get(row.id, 0)),
                "total_tasks": task_map.get(row.id, 0),
                "total_cost": cost_map.get(row.id, 0),
                "last_active_at": _iso(last_map.get(row.id)),
            }
            for row in rows
        ]
        return {"items": items, "total": total, "page": page, "page_size": limit}
    finally:
        db.close()


class GrantBody(BaseModel):
    target_remaining: int | None = None
    delta: int | None = None
    note: str = ""


@router.post("/users/{user_id}/quota")
def grant_quota(user_id: str, body: GrantBody, request: Request):
    """补配额。

    配额是「每日基数 + 当日流水之和」算出来的，没有 per-user 字段，所以只能补
    一条流水。补的额度**当天有效**，次日零点回到每日基数。
    """
    db = SessionLocal()
    try:
        admin = _guard(request, db)
        if not allow_fixed_window(f"admin:{admin.id}", 60, 60):
            raise ApiError(429, "rate_limited", "操作过于频繁")

        user = db.get(User, _parse(user_id))
        if not user:
            raise ApiError(404, "not_found", "用户不存在")

        before = remaining(db, user.id)
        daily = get_settings().daily_detection_quota
        target = body.target_remaining if body.target_remaining is not None else daily + int(body.delta or 0)
        delta = target - before
        if delta == 0:
            raise ApiError(400, "invalid_input", "调整量为 0，没有变化")
        if target < 0 or target > 500:
            raise ApiError(400, "invalid_input", "调整后剩余次数需在 0–500 之间")

        row = QuotaLedger(
            user_id=user.id,
            task_id=None,
            delta=delta,
            reason="grant" if delta > 0 else "adjust",
            created_at=utcnow(),
        )
        db.add(row)
        log_event(
            db,
            user_id=admin.id,
            ip=client_ip(request),
            signal_hash="",
            action="admin",
            outcome="ok",
            reason_code=f"quota:{delta:+d}",
        )
        db.commit()
        return {
            "remaining_before": before,
            "remaining_after": remaining(db, user.id),
            "delta": delta,
            "ledger_id": str(row.id),
        }
    finally:
        db.close()


# ---------------------------------------------------------------- 任务


@router.get("/tasks")
def tasks(
    request: Request,
    status: str = "",
    kind: str = "",
    q: str = "",
    page: int = 1,
    page_size: int = 30,
):
    db = SessionLocal()
    try:
        _guard(request, db)
        query = (
            db.query(Task, User.email, Subject.input_text, Subject.detected_type)
            .join(User, User.id == Task.user_id)
            .join(Subject, Subject.id == Task.subject_id)
        )
        if status:
            query = query.filter(Task.status == status)
        if kind:
            query = query.filter(Task.kind == kind)
        if q.strip():
            needle = f"%{q.strip().lower()}%"
            query = query.filter(or_(func.lower(User.email).like(needle), func.lower(Subject.input_text).like(needle)))
        total = query.count()
        offset, limit = _paged(page, page_size)
        rows = query.order_by(desc(Task.created_at)).offset(offset).limit(limit).all()

        ids = [task.id for task, *_ in rows]
        stats = {}
        if ids:
            for task_id, ok, failed in (
                db.query(
                    Sample.task_id,
                    func.count(Sample.id).filter(Sample.status == "succeeded"),
                    func.count(Sample.id).filter(Sample.status != "succeeded"),
                )
                .filter(Sample.task_id.in_(ids))
                .group_by(Sample.task_id)
                .all()
            ):
                stats[task_id] = (int(ok or 0), int(failed or 0))

        items = []
        for task, email, input_text, detected in rows:
            ok, failed = stats.get(task.id, (0, 0))
            duration = None
            if task.finished_at and task.created_at:
                duration = int((task.finished_at - task.created_at).total_seconds())
            items.append(
                {
                    "id": str(task.id),
                    "email": email,
                    "input_text": input_text,
                    "detected_type": detected,
                    "kind": task.kind,
                    "status": task.status,
                    "error_code": task.error_code,
                    "created_at": _iso(task.created_at),
                    "finished_at": _iso(task.finished_at),
                    "duration_s": duration,
                    "samples_ok": ok,
                    "samples_failed": failed,
                    "cost_amount": float(task.cost_amount or 0),
                    "cost_method": task.cost_method,
                }
            )
        return {"items": items, "total": total, "page": page, "page_size": limit}
    finally:
        db.close()


@router.get("/tasks/{task_id}")
def task_detail(task_id: str, request: Request):
    db = SessionLocal()
    try:
        _guard(request, db)
        task = db.get(Task, _parse(task_id))
        if not task:
            raise ApiError(404, "not_found", "任务不存在")
        subject = db.get(Subject, task.subject_id)
        user = db.get(User, task.user_id)
        report = db.query(Report).filter(Report.task_id == task.id).first()
        cognition = db.query(Cognition).filter(Cognition.task_id == task.id).first()
        payload = (cognition.payload if cognition else {}) or {}

        by_provider = []
        for provider, ok, failed, tokens, amount in (
            db.query(
                Sample.provider,
                func.count(Sample.id).filter(Sample.status == "succeeded"),
                func.count(Sample.id).filter(Sample.status != "succeeded"),
                func.coalesce(func.sum(Sample.prompt_tokens + Sample.completion_tokens), 0),
                func.coalesce(func.sum(Sample.cost_amount), 0),
            )
            .filter(Sample.task_id == task.id)
            .group_by(Sample.provider)
            .all()
        ):
            by_provider.append(
                {
                    "provider": provider,
                    "ok": int(ok or 0),
                    "failed": int(failed or 0),
                    "tokens": int(tokens or 0),
                    "cost": round(float(amount or 0), 6),
                }
            )

        query_count = (
            db.query(func.count(Query.id)).filter(Query.query_set_id == task.query_set_id).scalar()
            if task.query_set_id
            else 0
        )
        cost = (task.meta or {}).get("cost") or {}
        return {
            "task": {
                "id": str(task.id),
                "status": task.status,
                "kind": task.kind,
                "error_code": task.error_code,
                "error_detail": (task.meta or {}).get("error_detail"),
                "created_at": _iso(task.created_at),
                "finished_at": _iso(task.finished_at),
                "cost_amount": float(task.cost_amount or 0),
                "cost_method": task.cost_method,
            },
            "user": {"id": str(user.id), "email": user.email},
            "subject": {
                "input_text": subject.input_text,
                "display_name": subject.display_name,
                "detected_type": subject.detected_type,
                "official_url": subject.official_url,
            },
            "cognition": {
                "category": payload.get("category"),
                "industry": payload.get("industry"),
                "region": payload.get("region"),
                "main_business": payload.get("main_business"),
                "banned": payload.get("banned") or [],
                "evidence": len(payload.get("evidence") or []),
            },
            "query_count": int(query_count or 0),
            "report_id": str(report.id) if report else None,
            "samples_by_provider": by_provider,
            "cost": cost,
            "usage_events": recent_events(db, task.id, 20),
        }
    finally:
        db.close()


@router.get("/tasks/{task_id}/samples")
def task_samples(task_id: str, request: Request, provider: str = "", status: str = "", page: int = 1, page_size: int = 50):
    db = SessionLocal()
    try:
        _guard(request, db)
        task = db.get(Task, _parse(task_id))
        if not task:
            raise ApiError(404, "not_found", "任务不存在")

        query = db.query(Sample).filter(Sample.task_id == task.id)
        if provider:
            query = query.filter(Sample.provider == provider)
        if status:
            query = query.filter(Sample.status == status)
        total = query.count()
        offset, limit = _paged(page, page_size)
        rows = query.order_by(Sample.provider, Sample.created_at).offset(offset).limit(limit).all()

        ids = [row.id for row in rows]
        mention_counts = {}
        if ids:
            for sample_id, count in (
                db.query(Mention.sample_id, func.count(Mention.id))
                .filter(Mention.sample_id.in_(ids))
                .group_by(Mention.sample_id)
                .all()
            ):
                mention_counts[sample_id] = int(count or 0)

        queries = {}
        if task.query_set_id and ids:
            query_ids = {row.query_id for row in rows}
            for item in db.query(Query).filter(Query.id.in_(query_ids)).all():
                queries[item.id] = item

        items = []
        for row in rows:
            q = queries.get(row.query_id)
            items.append(
                {
                    "id": str(row.id),
                    "question": q.text if q else "",
                    "cluster": q.cluster if q else "",
                    "provider": row.provider,
                    "status": row.status,
                    "error_code": row.error_code,
                    "rounds": row.search_rounds,
                    "search_queries": row.search_queries or [],
                    "chat_calls": row.chat_calls,
                    "search_calls": row.search_calls,
                    "tokens": row.prompt_tokens + row.completion_tokens,
                    "cost_amount": float(row.cost_amount or 0),
                    "cost_method": row.cost_method,
                    "mention_count": mention_counts.get(row.id, 0),
                    "answer_preview": (row.answer_text or "")[:400],
                }
            )
        return {"items": items, "total": total, "page": page, "page_size": limit}
    finally:
        db.close()


@router.get("/samples/{sample_id}")
def sample_detail(sample_id: str, request: Request):
    db = SessionLocal()
    try:
        _guard(request, db)
        row = db.get(Sample, _parse(sample_id))
        if not row:
            raise ApiError(404, "not_found", "样本不存在")
        query = db.get(Query, row.query_id)
        mentions = (
            db.query(Mention)
            .filter(Mention.sample_id == row.id)
            .order_by(Mention.rank.nullslast(), Mention.id)
            .all()
        )
        return {
            "id": str(row.id),
            "provider": row.provider,
            "status": row.status,
            "error_code": row.error_code,
            "question": query.text if query else "",
            "cluster": query.cluster if query else "",
            "search_queries": row.search_queries or [],
            "search_rounds": row.search_rounds,
            "answer_text": row.answer_text or "",
            "citations": row.citations or [],
            "usage": row.usage or {},
            "cost_amount": float(row.cost_amount or 0),
            "cost_method": row.cost_method,
            "mentions": [
                {
                    "brand_name": item.brand_name,
                    "is_target": item.is_target,
                    "rank": item.rank,
                    "category_hit": item.category_hit,
                    "excerpt": item.excerpt,
                }
                for item in mentions
            ],
            "created_at": _iso(row.created_at),
        }
    finally:
        db.close()


@router.get("/reports/{report_id}")
def report_detail(report_id: str, request: Request):
    """任意用户的报告。做 owner 校验的是业务接口，这里是后台。"""
    db = SessionLocal()
    try:
        _guard(request, db)
        report = db.get(Report, _parse(report_id))
        if not report:
            raise ApiError(404, "not_found", "报告不存在")
        task = db.get(Task, report.task_id)
        subject = db.get(Subject, task.subject_id) if task else None
        queries = []
        if task and task.query_set_id:
            queries = [
                {"text": row.text, "cluster": row.cluster}
                for row in db.query(Query).filter(Query.query_set_id == task.query_set_id).order_by(Query.position).all()
            ]
        return {
            "id": str(report.id),
            "task_id": str(report.task_id),
            "template": report.template,
            "detected_type": subject.detected_type if subject else "",
            "display_name": subject.display_name if subject else "",
            "input_text": subject.input_text if subject else "",
            "official_url": subject.official_url if subject else None,
            "finished_at": _iso(task.finished_at) if task else None,
            "summary": report.summary or {},
            "advice": report.advice or [],
            "queries": queries,
        }
    finally:
        db.close()


# ---------------------------------------------------------------- 余额


def _deepseek_balance() -> dict:
    settings = get_settings()
    if not settings.deepseek_api_key:
        return {"source": "api", "ok": False, "message": "未配置 DeepSeek 密钥"}
    try:
        response = httpx.get(
            "https://api.deepseek.com/user/balance",
            headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
            timeout=10,
        )
        payload = response.json()
    except Exception as exc:  # 网络错误不该让整页挂掉
        return {"source": "api", "ok": False, "message": f"查询失败：{type(exc).__name__}"}
    infos = payload.get("balance_infos") or []
    total = sum(float(item.get("total_balance") or 0) for item in infos)
    currency = infos[0].get("currency") if infos else "CNY"
    return {
        "source": "api",
        "ok": bool(payload.get("is_available")),
        "balance": round(total, 4),
        "currency": currency,
        "message": "" if payload.get("is_available") else "账户不可用或余额不足",
    }


def _derived_balance(db, provider: str) -> dict:
    snapshot = (
        db.query(ProviderLedger)
        .filter(ProviderLedger.provider == provider, ProviderLedger.kind == "snapshot")
        .order_by(desc(ProviderLedger.occurred_at))
        .first()
    )
    since = snapshot.occurred_at if snapshot else None
    ledger_query = db.query(func.coalesce(func.sum(ProviderLedger.amount), 0)).filter(
        ProviderLedger.provider == provider,
        ProviderLedger.kind.in_(("topup", "adjust")),
    )
    usage_query = db.query(func.coalesce(func.sum(UsageEvent.amount), 0)).filter(
        UsageEvent.provider == provider, UsageEvent.method == "measured"
    )
    if since:
        ledger_query = ledger_query.filter(ProviderLedger.occurred_at >= since)
        usage_query = usage_query.filter(UsageEvent.created_at >= since)
    topup = float(ledger_query.scalar() or 0)
    consumed = float(usage_query.scalar() or 0)
    base = float(snapshot.amount or 0) if snapshot else 0.0
    return {
        "source": "derived",
        "ok": bool(snapshot),
        "balance": round(base + topup - consumed, 4),
        "currency": snapshot.currency if snapshot else "CNY",
        "snapshot_at": _iso(since),
        "topup_since": round(topup, 4),
        "consumed_since": round(consumed, 4),
        "message": "" if snapshot else "还没有余额快照，先录一条当前余额",
    }


@router.get("/balances")
def balances(request: Request):
    db = SessionLocal()
    try:
        _guard(request, db)
        items = []
        for provider in PLATFORMS:
            if provider == "internal":
                continue
            data = _deepseek_balance() if provider == "deepseek" else _derived_balance(db, provider)
            items.append({"provider": provider, **data})
        records = (
            db.query(ProviderLedger).order_by(desc(ProviderLedger.occurred_at)).limit(30).all()
        )
        return {
            "items": items,
            "records": [
                {
                    "id": str(row.id),
                    "provider": row.provider,
                    "kind": row.kind,
                    "amount": float(row.amount or 0),
                    "currency": row.currency,
                    "occurred_at": _iso(row.occurred_at),
                    "note": row.note,
                }
                for row in records
            ],
        }
    finally:
        db.close()


class LedgerBody(BaseModel):
    kind: str = "snapshot"
    amount: float
    currency: str = "CNY"
    note: str = ""


@router.post("/balances/{provider}/records")
def add_ledger(provider: str, body: LedgerBody, request: Request):
    db = SessionLocal()
    try:
        admin = _guard(request, db)
        if not allow_fixed_window(f"admin:{admin.id}", 60, 60):
            raise ApiError(429, "rate_limited", "操作过于频繁")
        if provider not in PLATFORMS:
            raise ApiError(400, "invalid_input", "未知平台")
        if body.kind not in ("topup", "snapshot", "adjust"):
            raise ApiError(400, "invalid_input", "类型只能是 topup / snapshot / adjust")

        row = ProviderLedger(
            provider=provider,
            kind=body.kind,
            amount=body.amount,
            currency=body.currency or "CNY",
            note=body.note[:200],
            created_by=admin.id,
            occurred_at=utcnow(),
        )
        db.add(row)
        log_event(
            db,
            user_id=admin.id,
            ip=client_ip(request),
            signal_hash="",
            action="admin",
            outcome="ok",
            reason_code=f"balance:{provider}:{body.kind}",
        )
        db.commit()
        return {"id": str(row.id)}
    finally:
        db.close()


# ---------------------------------------------------------------- 监控


@router.get("/monitor")
def monitor(request: Request):
    db = SessionLocal()
    try:
        _guard(request, db)
        queue_len = int(redis_client().llen(QUEUE_KEY) or 0)
        active = dict(
            db.query(Task.status, func.count(Task.id))
            .filter(~Task.status.in_(TERMINAL), Task.status != "awaiting_confirmation")
            .group_by(Task.status)
            .all()
        )

        since = _since(24)
        by_provider = []
        for provider, status, count in (
            db.query(Sample.provider, Sample.status, func.count(Sample.id))
            .filter(Sample.created_at >= since)
            .group_by(Sample.provider, Sample.status)
            .all()
        ):
            by_provider.append({"provider": provider, "status": status, "count": int(count)})

        error_codes = [
            {"code": code or "unknown", "count": int(count)}
            for code, count in (
                db.query(Sample.error_code, func.count(Sample.id))
                .filter(Sample.created_at >= since, Sample.status != "succeeded")
                .group_by(Sample.error_code)
                .order_by(desc(func.count(Sample.id)))
                .limit(8)
                .all()
            )
        ]

        return {
            "queue": {"length": queue_len},
            "workers": _workers(),
            "active_tasks": active,
            "stuck_tasks": _stuck_tasks(db),
            "api": apm.snapshot(5),
            "process": apm.process_metrics(),
            "system": apm.system_metrics(),
            "samples_24h": {
                "by_provider": by_provider,
                "error_codes": error_codes,
                "total": sum(item["count"] for item in by_provider),
                "ok": sum(item["count"] for item in by_provider if item["status"] == "succeeded"),
            },
            "slow_requests": apm.top_paths(5),
        }
    finally:
        db.close()
