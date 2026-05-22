from __future__ import annotations

from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Job, Page, PublishQueue

router = APIRouter(prefix="/library", tags=["library"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _status(db: Session, job: Job) -> str:
    q = db.scalar(select(PublishQueue).where(PublishQueue.job_id == job.id).order_by(PublishQueue.created_at.desc()))
    if not q:
        return "draft" if job.status != "failed" else "failed"
    if q.status == "published":
        return "published"
    if q.status in {"queued", "publishing"}:
        return "scheduled"
    if q.status == "failed":
        return "failed"
    return "draft"


def _redir(msg: str, level: str = "info"):
    return RedirectResponse(url=f"/library?msg={quote_plus(msg)}&level={level}", status_code=303)


@router.get("", response_class=HTMLResponse)
def page(request: Request, db: Session = Depends(get_db)):
    jobs = db.scalars(select(Job).order_by(Job.created_at.desc()).limit(300)).all()
    rows = [{"job": j, "status": _status(db, j)} for j in jobs]
    pages = db.scalars(select(Page).where(Page.is_active == True).order_by(Page.name.asc())).all()
    return templates.TemplateResponse(request=request, name="library.html", context={"request": request, "rows": rows, "pages": pages, "msg": request.query_params.get("msg"), "level": request.query_params.get("level", "info")})


@router.post("/{job_id}/publish-now")
def publish_now(job_id: int, page_id: int = Form(...), db: Session = Depends(get_db)):
    db.add(PublishQueue(job_id=job_id, page_id=page_id, publish_at=datetime.utcnow(), status="queued"))
    db.commit()
    return _redir("Publish requested", "success")


@router.post("/{job_id}/reschedule")
def reschedule(job_id: int, page_id: int = Form(...), publish_at: str = Form(...), db: Session = Depends(get_db)):
    db.add(PublishQueue(job_id=job_id, page_id=page_id, publish_at=datetime.fromisoformat(publish_at), status="queued"))
    db.commit()
    return _redir("Rescheduled", "success")


@router.post("/{job_id}/duplicate")
def duplicate(job_id: int, page_id: int = Form(...), db: Session = Depends(get_db)):
    src = db.get(Job, job_id)
    if not src:
        return _redir("Job not found", "error")
    clone = Job(
        page_id=page_id,
        topic_id=src.topic_id,
        status="draft",
        script_text=src.script_text,
        description_text=src.description_text,
        voice_path=src.voice_path,
        subtitle_path=src.subtitle_path,
        video_path=src.video_path,
        manifest_path=src.manifest_path,
        duration_sec=src.duration_sec,
        error_message=None,
    )
    db.add(clone)
    db.commit()
    return _redir("Duplicated to page", "success")


@router.post("/{job_id}/delete")
def delete(job_id: int, db: Session = Depends(get_db)):
    j = db.get(Job, job_id)
    if j:
        db.query(PublishQueue).filter(PublishQueue.job_id == job_id).delete()
        db.delete(j)
        db.commit()
    return _redir("Deleted", "success")
