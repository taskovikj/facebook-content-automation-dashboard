from __future__ import annotations

from pathlib import Path
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Asset, Job, Page, PublishQueue, Topic
from app.services.health_service import collect_readiness
from app.services.scheduler_service import next_run_times
from app.services.settings_service import get_settings_map

router = APIRouter()
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    cfg = get_settings_map(db)
    low_threshold = int(cfg.get("low_topic_threshold", "12"))
    pending_topics = db.query(Topic).filter(Topic.status == "pending").count()
    low_warning = pending_topics < low_threshold

    stats = {
        "active_pages": db.query(Page).filter(Page.is_active == True).count(),
        "pending_topics": pending_topics,
        "stock_clips": db.query(Asset).filter(Asset.is_active == True).count(),
        "generated_videos": db.query(Job).filter(Job.status == "generated").count(),
        "queued_posts": db.query(PublishQueue).filter(PublishQueue.status == "queued").count(),
        "published_posts": db.query(PublishQueue).filter(PublishQueue.status == "published").count(),
        "failed_jobs": db.query(Job).filter(Job.status == "failed").count() + db.query(PublishQueue).filter(PublishQueue.status == "failed").count(),
    }
    next_runs = next_run_times()
    readiness = collect_readiness(db)
    latest_jobs = db.query(Job).order_by(Job.created_at.desc()).limit(10).all()

    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "request": request,
            "stats": stats,
            "low_warning": low_warning,
            "low_threshold": low_threshold,
            "next_runs": next_runs,
            "readiness": readiness,
            "latest_jobs": latest_jobs,
            "msg": request.query_params.get("msg"),
            "level": request.query_params.get("level", "info"),
        },
    )
