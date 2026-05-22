from __future__ import annotations

from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Page, PageProfile

router = APIRouter(prefix="/profiles", tags=["profiles"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _redir(msg: str, level: str = "info"):
    return RedirectResponse(url=f"/profiles?msg={quote_plus(msg)}&level={level}", status_code=303)


@router.get("", response_class=HTMLResponse)
def list_profiles(request: Request, db: Session = Depends(get_db)):
    pages = db.scalars(select(Page).order_by(Page.name.asc())).all()
    profiles = db.scalars(select(PageProfile).order_by(PageProfile.updated_at.desc())).all()
    return templates.TemplateResponse(request=request, name="profiles.html", context={"request": request, "pages": pages, "profiles": profiles, "all_pages": pages, "msg": request.query_params.get("msg"), "level": request.query_params.get("level", "info")})


@router.post("/save")
def save_profile(
    page_id: int = Form(...),
    videos_per_day: int = Form(1),
    batch_time: str = Form("02:00"),
    publish_slots: str = Form("12:00"),
    script_style: str = Form("engaging"),
    tone: str = Form("neutral"),
    target_duration_sec: int = Form(35),
    cta_enabled: str | None = Form(None),
    auto_schedule: str | None = Form(None),
    active: str | None = Form(None),
    openai_api_key: str = Form(""),
    openai_key_source_page_id: str = Form(""),
    db: Session = Depends(get_db),
):
    p = db.scalar(select(PageProfile).where(PageProfile.page_id == page_id))
    if not p:
        p = PageProfile(page_id=page_id)
        db.add(p)
    p.videos_per_day = max(1, min(videos_per_day, 20))
    p.batch_time = batch_time.strip() or "02:00"
    p.publish_slots = publish_slots.strip() or "12:00"
    p.script_style = script_style
    p.tone = tone
    p.target_duration_sec = max(10, min(target_duration_sec, 70))
    p.cta_enabled = bool(cta_enabled)
    p.auto_schedule = bool(auto_schedule)
    p.active = bool(active)
    if openai_api_key.strip():
        p.openai_api_key = openai_api_key.strip()
    p.openai_key_source_page_id = int(openai_key_source_page_id) if openai_key_source_page_id.strip() else None
    db.commit()
    return _redir("Profile saved", "success")
