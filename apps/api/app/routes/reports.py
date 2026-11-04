"""历史报告、详情和再测。"""

import uuid
from urllib.parse import quote

from fastapi import APIRouter, Request, Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.deps import COOKIE, read_user
from app.errors import ApiError
from app.models import Cognition, Draft, Mention, Query, QuerySet, Report, Sample, Subject, Task
from app.queue import enqueue
from app.quota import freeze, settle
from app.risk import client_ip, log_event, rate_ok
from app.services.eta import remaining_range
from app.services.report_export import safe_name, to_markdown, to_pdf

router = APIRouter(prefix="/api/reports")

# 任务到这些状态才算结束，只有结束的才能删。进行中的还在写样本，删了会报错。
TERMINAL = {"completed", "partial", "failed", "cancelled"}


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
                    # 进行中的任务给个时间区间，列表里不用点进去猜。
                    # 只对没结束的算，终态是 None，省掉每行的额外查询。
                    "eta_range": None if task.status in TERMINAL else remaining_range(db, task),
                    "can_retest": bool(
                        task.kind == "baseline" and task.status in {"completed", "partial"} and report and task.query_set_id
                    ),
                }
            )
        return {"items": items}
    finally:
        db.close()


@router.delete("/{task_id}")
def remove(task_id: str, request: Request):
    """删除一次检测，连同它的报告一起删。

    列表是按任务列的，报告不能单独留在一个不存在的任务上，所以整条删：
    提及 → 样本 → 内容规划 → 报告 → 认知 → 任务，再看问题集与主体是否还有
    别的任务在用，没有就一并删掉。配额流水保留，对账要用。
    """
    db = SessionLocal()
    try:
        user = read_user(request, db)
        task = db.get(Task, _parse(task_id))
        if not task or task.user_id != user.id:
            raise ApiError(404, "not_found", "报告不存在")
        if task.status not in TERMINAL:
            raise ApiError(409, "running", "检测还在进行中，结束后再删除")
        subject_id, query_set_id = task.subject_id, task.query_set_id
        # 删除前先结清配额：失败/取消的任务冻结了 1 次却没有结算，
        # 任务一删就再也对不上账，用户今天会平白少一次机会。
        settle(db, user.id, task.id, "consume" if task.status in {"completed", "partial"} else "refund")

        sample_ids = [row[0] for row in db.query(Sample.id).filter(Sample.task_id == task.id).all()]
        if sample_ids:
            db.query(Mention).filter(Mention.sample_id.in_(sample_ids)).delete(synchronize_session=False)
        db.query(Sample).filter(Sample.task_id == task.id).delete(synchronize_session=False)
        report_ids = [row[0] for row in db.query(Report.id).filter(Report.task_id == task.id).all()]
        if report_ids:
            db.query(Draft).filter(Draft.report_id.in_(report_ids)).delete(synchronize_session=False)
        db.query(Report).filter(Report.task_id == task.id).delete(synchronize_session=False)
        db.query(Cognition).filter(Cognition.task_id == task.id).delete(synchronize_session=False)
        # 再测任务可能指向被删的基线：先置空，否则对比报告点进去会找不到基线。
        db.query(Task).filter(Task.baseline_task_id == task.id).update(
            {Task.baseline_task_id: None}, synchronize_session=False
        )
        db.query(Task).filter(Task.id == task.id).delete(synchronize_session=False)

        if query_set_id and not db.query(Task).filter(Task.query_set_id == query_set_id).count():
            db.query(Query).filter(Query.query_set_id == query_set_id).delete(synchronize_session=False)
            db.query(QuerySet).filter(QuerySet.id == query_set_id).delete(synchronize_session=False)
        # 同一主体可能被多次检测共用（比如再测），还有人用就留着。
        if subject_id and not db.query(Task).filter(Task.subject_id == subject_id).count():
            db.query(Subject).filter(Subject.id == subject_id).delete(synchronize_session=False)

        db.commit()
        return {"ok": True}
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


@router.get("/{report_id}/export.md")
def export_markdown(report_id: str, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        report = db.get(Report, _parse(report_id))
        if not report:
            raise ApiError(404, "not_found", "报告不存在")
        task = _task(db, user.id, report.task_id)
        payload = _export_payload(db, report, task)
        body = to_markdown(payload)
        name = safe_name(payload)
        return Response(
            content=body.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": _disposition(f"{name}-GEO诊断报告.md")},
        )
    finally:
        db.close()


@router.get("/{report_id}/export.pdf")
def export_pdf(report_id: str, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        report = db.get(Report, _parse(report_id))
        if not report:
            raise ApiError(404, "not_found", "报告不存在")
        task = _task(db, user.id, report.task_id)
        cookie = request.cookies.get(COOKIE)
        if not cookie:
            raise ApiError(401, "unauthorized", "请先登录")
        try:
            content = to_pdf(str(report.id), cookie)
        except RuntimeError as exc:
            raise ApiError(503, "no_browser", "服务端没有可用的浏览器，无法生成 PDF") from exc
        except Exception as exc:  # 渲染超时、页面 500 之类，别让整页挂掉
            raise ApiError(500, "pdf_failed", f"PDF 生成失败：{type(exc).__name__}") from exc
        name = safe_name(_export_payload(db, report, task))
        return Response(
            content=content,
            media_type="application/pdf",
            headers={"Content-Disposition": _disposition(f"{name}-GEO诊断报告.pdf")},
        )
    finally:
        db.close()


def _export_payload(db: Session, report: Report, task: Task) -> dict:
    subject = db.get(Subject, task.subject_id)
    queries = []
    if task.query_set_id:
        rows = (
            db.query(Query)
            .filter(Query.query_set_id == task.query_set_id)
            .order_by(Query.position)
            .all()
        )
        queries = [{"text": row.text, "cluster": row.cluster} for row in rows]
    return {
        "id": str(report.id),
        "display_name": subject.display_name if subject else "",
        "detected_type": subject.detected_type if subject else "",
        "finished_at": task.finished_at.isoformat() if task.finished_at else None,
        "summary": report.summary,
        "queries": queries,
    }


def _disposition(filename: str) -> str:
    """中文文件名要用 RFC 5987 的 filename*，直接塞 filename 会乱码。"""
    return f"attachment; filename=\"report\"; filename*=UTF-8''{quote(filename)}"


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
