"""历史报告、详情和再测。"""

import uuid

from fastapi import APIRouter, Request
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.deps import read_user
from app.errors import ApiError
from app.models import Query, Report, Subject, Task
from app.queue import enqueue
from app.quota import freeze
from app.risk import client_ip, log_event, rate_ok

router = APIRouter(prefix="/api/reports")


def _parse(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise ApiError(404, "not_found", "报告不存在") from exc


def _task(db: Session, user_id, task_id: uuid.UUID) -> Task:
    task = db.get(Task, task_id)
    if not task or task.user_id != user_id:
        raise ApiError(404, "not_found", "报告不存在")
    return task


def _core(report: Report | None, detected: str):
    if not report:
        return None
    summary = report.summary or {}
    if report.template == "compare":
        key = "brand_mention" if detected == "brand" else "category_mention"
        box = ((summary.get("compare") or {}).get("metrics") or {}).get(key) or {}
        return box.get("delta")
    metrics = summary.get("metrics") or {}
    key = "brand_mention" if detected == "brand" else "category_mention"
    box = metrics.get(key)
    if not box or not box.get("den"):
        return None
    return box["num"] / box["den"]


@router.get("")
def list_reports(request: Request, detected_type: str = "", status: str = ""):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        query = db.query(Task, Subject, Report).join(Subject, Subject.id == Task.subject_id).outerjoin(Report, Report.task_id == Task.id)
        query = query.filter(Task.user_id == user.id)
        if detected_type in {"brand", "category"}:
            query = query.filter(Subject.detected_type == detected_type)
        if status:
            query = query.filter(Task.status == status)
        rows = query.order_by(Task.created_at.desc()).limit(100).all()
        items = []
        for task, subject, report in rows:
            items.append(
                {
                    "task_id": str(task.id),
                    "report_id": str(report.id) if report else None,
                    "created_at": task.created_at.isoformat(),
                    # 列表按用户输入区分：同为「剃须刀」，飞科和博朗要能分清。
                    "input_text": subject.input_text,
                    "display_name": subject.display_name,
                    "detected_type": subject.detected_type,
                    "template": report.template if report else task.kind,
                    "status": task.status,
                    "core_metric": _core(report, subject.detected_type),
                    "can_retest": bool(
                        task.kind == "baseline" and task.status in {"completed", "partial"} and report and task.query_set_id
                    ),
                }
            )
        return {"items": items}
    finally:
        db.close()


@router.get("/{report_id}")
def detail(report_id: str, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        report = db.get(Report, _parse(report_id))
        if not report:
            raise ApiError(404, "not_found", "报告不存在")
        task = _task(db, user.id, report.task_id)
        subject = db.get(Subject, task.subject_id)
        queries = []
        if task.query_set_id:
            for row in db.query(Query).filter(Query.query_set_id == task.query_set_id).order_by(Query.position).all():
                queries.append({"text": row.text, "cluster": row.cluster})
        from app.models import QuerySet

        query_set = db.get(QuerySet, task.query_set_id) if task.query_set_id else None
        return {
            "id": str(report.id),
            "task_id": str(task.id),
            "template": report.template,
            "detected_type": subject.detected_type,
            "display_name": subject.display_name,
            "input_text": subject.input_text,
            "official_url": subject.official_url,
            "query_set_version": query_set.version if query_set else 0,
            "finished_at": task.finished_at.isoformat() if task.finished_at else None,
            "baseline_report_id": str(report.baseline_report_id) if report.baseline_report_id else None,
            "summary": report.summary,
            "advice": report.advice,
            "queries": queries,
            "can_retest": task.kind == "baseline" and task.status in {"completed", "partial"},
        }
    finally:
        db.close()


@router.post("/{report_id}/retests")
def retest(report_id: str, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        settings = get_settings()
        if not rate_ok(f"detect:{user.id}", settings.detect_minute_limit, 60):
            raise ApiError(429, "rate_limited", "操作过于频繁")
        report = db.get(Report, _parse(report_id))
        if not report:
            raise ApiError(404, "not_found", "报告不存在")
        task = _task(db, user.id, report.task_id)
        if task.kind != "baseline" or task.status not in {"completed", "partial"} or not task.query_set_id:
            raise ApiError(400, "invalid_state", "这份报告不能作为再测基线")
        created = Task(
            user_id=user.id,
            subject_id=task.subject_id,
            kind="retest",
            status="running_sampling",
            baseline_task_id=task.id,
            query_set_id=task.query_set_id,
            meta={"baseline_report_id": str(report.id)},
        )
        db.add(created)
        db.flush()
        try:
            freeze(db, user.id, created.id)
        except Exception:
            log_event(db, user_id=user.id, ip=client_ip(request), signal_hash="", action="detect", outcome="reject", reason_code="quota")
            db.commit()
            raise
        log_event(db, user_id=user.id, ip=client_ip(request), signal_hash="", action="detect", outcome="ok", reason_code="retest")
        db.commit()
        enqueue("task", str(created.id))
        return {"id": str(created.id), "status": created.status}
    finally:
        db.close()
