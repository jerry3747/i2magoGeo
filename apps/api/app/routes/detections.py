"""创建检测、确认类型、取消、重试和进度。"""

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.captcha import check_captcha
from app.config import get_settings
from app.db import SessionLocal
from app.deps import read_user
from app.errors import ApiError
from app.models import Cognition, QuotaLedger, Query, Report, Sample, Subject, Task, utcnow
from app.quota import freeze, remaining, settle
from app.queue import enqueue
from app.risk import client_ip, log_event, rate_ok
from app.security import fingerprint_hash
from app.services.classify import classify_input, normalize_input
from app.services.eta import remaining_seconds

router = APIRouter(prefix="/api/detections")
RESUME = {"running_intent", "running_cognition", "running_queries", "running_sampling", "running_stats", "running_report"}
DETAIL = {
    "missing_api_key": "平台密钥未配置，检测已停止，次数已退回",
    "not_enough_queries": "有效问题不足，可以重试这一步",
    "no_source_text": "没有读到可用于认知的文本",
    "query_set_mismatch": "再测的问题集和基线不一致",
    "step_failed": "这一步没有完成，可以重试",
    "refusal": "模型拒绝回答",
    "internal_llm_unavailable": "内部推理模型全部不可用，请检查密钥与余额",
    "invalid_json": "内部模型没有返回可解析的结果，可以重试",
    "network": "网络异常，可以重试",
    "no_search": "平台没有返回引用来源，已重试仍失败",
    "cognition_llm_unavailable": "内部推理模型不可用，无法建立认知，请稍后重试",
    "cognition_no_material": "官网没有读到正文，也没检索到公开资料，无法建立认知。检查链接是否可访问后重试",
    "cognition_no_category": "没能判断出行业或品类，无法设计问题。可以补充一句主营业务描述后重试",
}
# 平台返回的 HTTP 错误码 → 给用户看的原因
HTTP_DETAIL = {
    "http_402": "平台账户余额不足，请先充值后重试",
    "http_401": "平台密钥无效或已过期，请检查配置",
    "http_403": "平台拒绝了这次请求，请检查密钥权限",
    "http_429": "平台限流，请稍后重试",
    "http_404": "配置的模型或服务不可用，请检查模型名",
    "http_500": "平台服务异常，可以重试",
}


def _error_message(code: str) -> str:
    if code in DETAIL:
        return DETAIL[code]
    if code in HTTP_DETAIL:
        return HTTP_DETAIL[code]
    if code.startswith("http_"):
        return f"平台返回 {code[5:]}，可以重试"
    return "这一步没有完成，可以重试"


class CreateBody(BaseModel):
    input_text: str
    client_type: str = ""
    captcha_id: str = ""
    captcha_answer: str = ""
    fingerprint: dict | None = None
    company: str = ""


class TypeBody(BaseModel):
    detected_type: str


def _own(db: Session, user_id, task_id) -> Task:
    task = db.get(Task, task_id)
    if not task or task.user_id != user_id:
        raise ApiError(404, "not_found", "检测不存在")
    return task


@router.post("")
def create_detection(body: CreateBody, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        settings = get_settings()
        ip = client_ip(request)
        if body.company.strip() or not check_captcha(body.captcha_id, body.captcha_answer):
            raise ApiError(400, "captcha_required", "请完成人机验证")
        if not rate_ok(f"detect:{user.id}", settings.detect_minute_limit, 60):
            log_event(db, user_id=user.id, ip=ip, signal_hash=fingerprint_hash(body.fingerprint), action="detect", outcome="reject", reason_code="rate")
            db.commit()
            raise ApiError(429, "rate_limited", "操作过于频繁")
        idem = (request.headers.get("idempotency-key") or "").strip()[:80]
        if idem:
            prior = db.query(Task).filter(Task.user_id == user.id, Task.idempotency_key == idem).first()
            if prior:
                subject = db.get(Subject, prior.subject_id)
                return {"id": str(prior.id), "status": prior.status, "detected_type": subject.detected_type if subject else ""}
        try:
            detected, hint = classify_input(body.input_text)
        except ValueError as exc:
            raise ApiError(400, "invalid_input", str(exc)) from exc
        text = normalize_input(body.input_text)
        subject = Subject(
            user_id=user.id,
            input_text=text,
            detected_type=detected,
            display_name=text[:200],
            official_url=text if detected == "brand" else None,
        )
        db.add(subject)
        db.flush()
        task = Task(
            user_id=user.id,
            subject_id=subject.id,
            kind="baseline",
            status="queued",
            idempotency_key=idem or None,
            meta={"hint": hint or "", "client_type": body.client_type},
        )
        db.add(task)
        db.flush()
        try:
            freeze(db, user.id, task.id)
        except ApiError:
            # 冻结失败不能留下孤儿任务。之前 commit 把 queued 任务也写进去了，
            # 用户看到「已达上限」的同时，数据库里却多出一个永远跑不起来的任务。
            task.status = "cancelled"
            task.finished_at = utcnow()
            log_event(db, user_id=user.id, ip=ip, signal_hash="", action="detect", outcome="reject", reason_code="quota")
            db.commit()
            raise
        log_event(db, user_id=user.id, ip=ip, signal_hash=fingerprint_hash(body.fingerprint), action="detect", outcome="ok", reason_code="create")
        db.commit()
        enqueue("task", str(task.id))
        return {"id": str(task.id), "status": task.status, "detected_type": detected, "hint": hint or ""}
    finally:
        db.close()


@router.get("/{task_id}")
def progress(task_id: str, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        if not rate_ok(f"poll:{user.id}", get_settings().poll_minute_limit, 60):
            raise ApiError(429, "rate_limited", "操作过于频繁")
        task = _own(db, user.id, task_id)
        subject = db.get(Subject, task.subject_id)
        # 总条数按每题实际搜索词数累加，历史任务只有 1 个搜索词也正确。
        total = 0
        if task.query_set_id:
            rows = db.query(Query).filter(Query.query_set_id == task.query_set_id).all()
            total = sum(max(1, len(row.search_texts or [])) for row in rows)
        providers = {}
        for name in get_settings().platform_names:
            done = db.query(Sample).filter(Sample.task_id == task.id, Sample.provider == name, Sample.status == "succeeded").count()
            failed = db.query(Sample).filter(Sample.task_id == task.id, Sample.provider == name, Sample.status == "failed").count()
            providers[name] = {"done": done, "failed": failed, "total": total}
        report = db.query(Report).filter(Report.task_id == task.id).first()
        board = _board(db, task)
        return {
            "id": str(task.id),
            "status": task.status,
            "kind": task.kind,
            "detected_type": subject.detected_type if subject else "",
            "display_name": subject.display_name if subject else "",
            "input_text": subject.input_text if subject else "",
            "conflict_reason": (task.meta or {}).get("conflict_reason") or "",
            "error_code": task.error_code or "",
            "error_message": _error_message((task.meta or {}).get("error_detail") or ""),
            "providers": providers,
            "report_id": str(report.id) if report else None,
            "cognition": board["cognition"],
            "queries": board["queries"],
            # 预估剩余时间。进度页左侧一直显示，用户不用猜「还要多久」。
            "eta_seconds": remaining_seconds(db, task),
            "elapsed_seconds": int((utcnow() - task.created_at).total_seconds()),
        }
    finally:
        db.close()


def _board(db: Session, task: Task) -> dict:
    """进度页展示用的认知和问题。不返回采样答案。"""
    source_id = task.baseline_task_id or task.id
    cognition = db.query(Cognition).filter(Cognition.task_id == source_id).first()
    payload = cognition.payload if cognition else {}
    evidence = []
    for item in (payload.get("evidence") or [])[:4]:
        if isinstance(item, dict) and item.get("text"):
            evidence.append({"text": str(item.get("text"))[:80]})
    queries = []
    if task.query_set_id:
        rows = db.query(Query).filter(Query.query_set_id == task.query_set_id).order_by(Query.position).all()
        queries = [
            {
                "cluster": row.cluster,
                "text": row.text,
                "search_terms": list(row.search_texts or [row.search_text]),
            }
            for row in rows
        ]
    return {
        "cognition": {
            "category": payload.get("category") or "",
            "parent_category": payload.get("parent_category") or "",
            "category_aliases": list(payload.get("category_aliases") or [])[:8],
            "banned": list(payload.get("banned") or [])[:6],
            "assumptions": [str(item) for item in (payload.get("assumptions") or [])[:3]],
            "evidence": evidence,
        },
        "queries": queries,
    }


@router.post("/{task_id}/confirm-type")
def confirm_type(task_id: str, body: TypeBody, request: Request):
    if body.detected_type not in {"brand", "category"}:
        raise ApiError(400, "invalid_input", "请选择品牌或品类")
    db = SessionLocal()
    try:
        user = read_user(request, db)
        task = _own(db, user.id, task_id)
        if task.status != "awaiting_confirmation":
            raise ApiError(400, "invalid_state", "当前检测不需要确认类型")
        subject = db.get(Subject, task.subject_id)
        subject.detected_type = body.detected_type
        if body.detected_type == "brand" and subject.input_text.lower().startswith("http"):
            subject.official_url = subject.input_text
        task.status = "running_cognition"
        db.commit()
        enqueue("task", str(task.id))
        return {"id": str(task.id), "status": task.status}
    finally:
        db.close()


@router.post("/{task_id}/cancel")
def cancel(task_id: str, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        task = _own(db, user.id, task_id)
        if task.status != "awaiting_confirmation":
            raise ApiError(400, "invalid_state", "当前检测不能取消")
        task.status = "cancelled"
        task.finished_at = utcnow()
        settle(db, user.id, task.id, "refund")
        log_event(db, user_id=user.id, ip=client_ip(request), signal_hash="", action="detect", outcome="ok", reason_code="cancel")
        db.commit()
        return {"id": str(task.id), "status": task.status}
    finally:
        db.close()


@router.post("/{task_id}/retry")
def retry(task_id: str, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        task = _own(db, user.id, task_id)
        if task.status != "failed" or task.error_code not in RESUME:
            raise ApiError(400, "invalid_state", "当前检测不能从失败步骤重试")
        # 失败时配额已经退回，重试要重新冻结一次，
        # 否则这条任务跑成功后会直接结算，等于白送一次检测。
        already_refunded = (
            db.query(QuotaLedger)
            .filter(
                QuotaLedger.task_id == task.id,
                QuotaLedger.reason == "refund",
            )
            .first()
        )
        if already_refunded:
            if remaining(db, user.id) < 1:
                raise ApiError(429, "quota_exceeded", "今日检测次数已用完")
            db.add(QuotaLedger(user_id=user.id, task_id=task.id, delta=-1, reason="freeze", created_at=utcnow()))
        task.status = task.error_code
        task.error_code = None
        task.finished_at = None
        db.commit()
        enqueue("task", str(task.id))
        return {"id": str(task.id), "status": task.status}
    finally:
        db.close()
