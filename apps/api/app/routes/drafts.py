"""内容草稿的生成、保存和导出。"""

import uuid

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.deps import read_user
from app.errors import ApiError
from app.models import Draft, Report, Task, utcnow
from app.queue import enqueue
from app.risk import client_ip, log_event, rate_ok

router = APIRouter(prefix="/api")


def _parse(value: str, message: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise ApiError(404, "not_found", message) from exc


class DraftBody(BaseModel):
    title: str = ""
    body: str = ""


def _own_draft(db: Session, user_id, draft_id: uuid.UUID) -> Draft:
    draft = db.get(Draft, draft_id)
    if not draft or draft.user_id != user_id:
        raise ApiError(404, "not_found", "草稿不存在")
    return draft


@router.post("/reports/{report_id}/drafts")
def create_drafts(report_id: str, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        report = db.get(Report, _parse(report_id, "报告不存在"))
        if not report:
            raise ApiError(404, "not_found", "报告不存在")
        task = db.get(Task, report.task_id)
        if not task or task.user_id != user.id:
            raise ApiError(404, "not_found", "报告不存在")
        enqueue("draft", str(report.id))
        return {"status": "queued", "report_id": str(report.id)}
    finally:
        db.close()


@router.get("/drafts")
def list_drafts(request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        rows = db.query(Draft).filter(Draft.user_id == user.id).order_by(Draft.updated_at.desc()).all()
        return {
            "items": [
                {
                    "id": str(row.id),
                    "report_id": str(row.report_id),
                    "title": row.title,
                    "draft_type": row.draft_type,
                    "status": row.status,
                    "updated_at": row.updated_at.isoformat(),
                }
                for row in rows
            ]
        }
    finally:
        db.close()


@router.get("/drafts/{draft_id}")
def get_draft(draft_id: str, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        row = _own_draft(db, user.id, _parse(draft_id, "草稿不存在"))
        return {
            "id": str(row.id),
            "report_id": str(row.report_id),
            "title": row.title,
            "body": row.body,
            "draft_type": row.draft_type,
            "cluster": row.cluster,
            "evidence": row.evidence,
            "status": row.status,
        }
    finally:
        db.close()


@router.patch("/drafts/{draft_id}")
def update_draft(draft_id: str, body: DraftBody, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        row = _own_draft(db, user.id, _parse(draft_id, "草稿不存在"))
        if body.title:
            row.title = body.title[:200]
        row.body = body.body
        row.updated_at = utcnow()
        db.commit()
        return {"id": str(row.id), "status": row.status}
    finally:
        db.close()


@router.post("/drafts/{draft_id}/export")
def export_draft(draft_id: str, request: Request):
    db = SessionLocal()
    try:
        user = read_user(request, db)
        settings = get_settings()
        if not rate_ok(f"export:{user.id}", settings.export_hour_limit, 3600):
            raise ApiError(429, "rate_limited", "操作过于频繁")
        row = _own_draft(db, user.id, _parse(draft_id, "草稿不存在"))
        row.status = "exported"
        row.updated_at = utcnow()
        log_event(db, user_id=user.id, ip=client_ip(request), signal_hash="", action="export", outcome="ok", reason_code="")
        db.commit()
        filename = "i2mago-draft.md"
        return Response(
            content=row.body,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    finally:
        db.close()
