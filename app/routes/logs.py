from __future__ import annotations

from pathlib import Path
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AppLog, NotificationLog
from app.services.logging_service import tail_file_logs

router = APIRouter(prefix="/logs", tags=["logs"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


@router.get("", response_class=HTMLResponse)
def logs_page(request: Request, db: Session = Depends(get_db)):
    recent = db.scalars(select(AppLog).order_by(AppLog.created_at.desc()).limit(200)).all()
    gen = [x for x in recent if x.event.startswith("generation")][:80]
    pub = [x for x in recent if x.event.startswith("publish")][:80]
    err = [x for x in recent if x.level in {"ERROR", "CRITICAL"}][:80]
    notifications = db.scalars(select(NotificationLog).order_by(NotificationLog.created_at.desc()).limit(120)).all()
    return templates.TemplateResponse(
        request=request,
        name="logs.html",
        context={
            "request": request,
            "recent": recent,
            "generation": gen,
            "publish": pub,
            "errors": err,
            "notifications": notifications,
            "file_tail": tail_file_logs(400),
        },
    )
