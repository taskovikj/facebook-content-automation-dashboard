from __future__ import annotations

from pathlib import Path
from datetime import datetime
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Job, Page, PublishQueue
from app.services.scheduler_service import publish_due_queue

router = APIRouter(prefix="/queue", tags=["queue"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _redir(msg: str, level: str = "info"):
    return RedirectResponse(url=f"/queue?msg={quote_plus(msg)}&level={level}", status_code=303)


@router.get("", response_class=HTMLResponse)
def queue_page(request: Request, db: Session = Depends(get_db)):
    rows = db.scalars(select(PublishQueue).order_by(PublishQueue.publish_at.asc()).limit(300)).all()
    jobs = db.scalars(select(Job).where(Job.status == "generated").order_by(Job.created_at.desc()).limit(60)).all()
    pages = db.scalars(select(Page).where(Page.is_active == True).order_by(Page.name.asc())).all()
    return templates.TemplateResponse(
        request=request,
        name="queue.html",
        context={"request": request, "rows": rows, "jobs": jobs, "pages": pages, "msg": request.query_params.get("msg"), "level": request.query_params.get("level", "info")},
    )


@router.post("/schedule")
def schedule(
    job_id: int = Form(...),
    page_ids: list[int] = Form(...),
    publish_at: str = Form(...),
    db: Session = Depends(get_db),
):
    try:
        dt = datetime.fromisoformat(publish_at)
    except ValueError:
        return _redir("Invalid publish datetime", "error")

    for pid in page_ids:
        db.add(PublishQueue(job_id=job_id, page_id=pid, publish_at=dt, status="queued"))
    db.commit()
    return _redir("Queued successfully", "success")


@router.post("/run-now")
def run_now():
    publish_due_queue()
    return _redir("Publish check executed", "success")


@router.post("/{queue_id}/publish-now")
def publish_one_now(queue_id: int, db: Session = Depends(get_db)):
    q = db.get(PublishQueue, queue_id)
    if q and q.status in {"queued", "failed"}:
        q.publish_at = datetime.utcnow()
        q.status = "queued"
        db.commit()
    publish_due_queue()
    return _redir("Publish now requested", "success")


@router.post("/{queue_id}/cancel")
def cancel(queue_id: int, db: Session = Depends(get_db)):
    q = db.get(PublishQueue, queue_id)
    if q and q.status in {"queued", "failed"}:
        q.status = "cancelled"
        db.commit()
    return _redir("Queue item cancelled", "success")


@router.post("/{queue_id}/retry")
def retry(queue_id: int, db: Session = Depends(get_db)):
    q = db.get(PublishQueue, queue_id)
    if q and q.status == "failed":
        q.status = "queued"
        q.error_message = None
        db.commit()
    return _redir("Retry queued", "success")
