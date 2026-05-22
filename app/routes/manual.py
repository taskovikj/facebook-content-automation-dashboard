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
from app.services.generate_service import manual_generate
from app.services.logging_service import log_event
from app.services.notification_service import notify

router = APIRouter(prefix="/manual", tags=["manual"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _redir(msg: str, level: str = "info"):
    return RedirectResponse(url=f"/manual?msg={quote_plus(msg)}&level={level}", status_code=303)


@router.get("", response_class=HTMLResponse)
def page(request: Request, db: Session = Depends(get_db)):
    pages = db.scalars(select(Page).where(Page.is_active == True).order_by(Page.name.asc())).all()
    jobs = db.scalars(select(Job).order_by(Job.created_at.desc()).limit(10)).all()
    return templates.TemplateResponse(request=request, name="manual.html", context={"request": request, "pages": pages, "jobs": jobs, "msg": request.query_params.get("msg"), "level": request.query_params.get("level", "info")})


@router.post("/generate")
def generate(
    page_id: int = Form(...),
    custom_topic: str = Form(""),
    custom_script: str = Form(""),
    custom_description: str = Form(""),
    script_style: str = Form(""),
    tone: str = Form(""),
    duration_sec: int = Form(0),
    action: str = Form("draft"),
    schedule_at: str = Form(""),
    db: Session = Depends(get_db),
):
    try:
        job = manual_generate(
            db,
            page_id=page_id,
            custom_topic_text=custom_topic.strip() or None,
            custom_script_text=custom_script.strip() or None,
            custom_description_text=custom_description.strip() or None,
            script_style=script_style.strip() or None,
            tone=tone.strip() or None,
            duration_override=duration_sec if duration_sec > 0 else None,
        )
        if action == "publish_now":
            db.add(PublishQueue(job_id=job.id, page_id=page_id, publish_at=datetime.utcnow(), status="queued"))
            db.commit()
        elif action == "schedule" and schedule_at.strip():
            db.add(PublishQueue(job_id=job.id, page_id=page_id, publish_at=datetime.fromisoformat(schedule_at.strip()), status="queued"))
            db.commit()
        else:
            job.status = "draft"
            db.commit()
        notify(db, f"Manual generation success on page_id={page_id}, job={job.id}")
        return _redir(f"Manual generation completed: job {job.id}", "success")
    except Exception as e:
        log_event("ERROR", "manual_generation_failure", str(e))
        notify(db, f"Manual generation failed for page_id={page_id}: {e}")
        return _redir(f"Manual generation failed: {e}", "error")


@router.post("/{job_id}/queue")
def queue_existing_job(
    job_id: int,
    action: str = Form("publish_now"),
    schedule_at: str = Form(""),
    db: Session = Depends(get_db),
):
    job = db.get(Job, job_id)
    if not job or not job.page_id or not job.video_path:
        return _redir("Job not found or not publishable", "error")

    if action == "schedule" and schedule_at.strip():
        when = datetime.fromisoformat(schedule_at.strip())
    else:
        when = datetime.utcnow()

    exists = db.scalar(
        select(PublishQueue)
        .where(PublishQueue.job_id == job.id)
        .where(PublishQueue.status.in_(["queued", "publishing", "published"]))
    )
    if exists:
        return _redir("Job already queued/published", "error")

    db.add(PublishQueue(job_id=job.id, page_id=job.page_id, publish_at=when, status="queued"))
    if job.status == "draft":
        job.status = "generated"
    db.commit()
    return _redir(f"Job {job.id} queued", "success")
