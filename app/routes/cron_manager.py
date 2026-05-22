from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import BatchRun, Page, PageProfile
from app.services.settings_service import get_settings_map

router = APIRouter(prefix="/cron-manager", tags=["cron-manager"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _redir(msg: str, level: str = "info"):
    return RedirectResponse(url=f"/cron-manager?msg={quote_plus(msg)}&level={level}", status_code=303)


def _is_hhmm(value: str) -> bool:
    try:
        h, m = [int(x) for x in value.split(":", 1)]
        return 0 <= h <= 23 and 0 <= m <= 59
    except Exception:
        return False


def _clean_times_csv(raw: str) -> list[str]:
    out = []
    seen = set()
    for item in [x.strip() for x in (raw or "").split(",") if x.strip()]:
        if not _is_hhmm(item):
            continue
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _default_publish_slot(idx: int) -> str:
    hour = (9 + (idx * 3)) % 24
    return f"{hour:02d}:00"


def _normalize_publish_slots(slots: list[str], count: int) -> list[str]:
    count = max(1, min(count, 20))
    out = list(slots[:count])
    while len(out) < count:
        out.append(_default_publish_slot(len(out)))
    return out


def _next_runs_local(profile: PageProfile, tz_name: str, limit: int = 3) -> list[str]:
    if not profile.active:
        return []
    times = _clean_times_csv(profile.batch_time or "")
    if not times:
        return []

    tz = ZoneInfo(tz_name)
    now = datetime.now(timezone.utc).astimezone(tz)
    candidates = []
    for t in times:
        h, m = [int(x) for x in t.split(":", 1)]
        dt = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if dt <= now:
            dt = dt + timedelta(days=1)
        candidates.append(dt)

    out = sorted(candidates)
    while len(out) < limit:
        out.append(out[-1] + timedelta(days=1))
    return [x.strftime("%Y-%m-%d %H:%M") for x in out[:limit]]


@router.get("", response_class=HTMLResponse)
def cron_manager_page(request: Request, db: Session = Depends(get_db)):
    cfg = get_settings_map(db)
    tz_name = cfg.get("app_timezone", "UTC")
    pages = db.scalars(select(Page).order_by(Page.name.asc())).all()
    profiles = db.scalars(select(PageProfile).order_by(PageProfile.updated_at.desc())).all()
    profiles_by_page = {p.page_id: p for p in profiles}

    latest_runs = {}
    for p in profiles:
        run = db.scalar(select(BatchRun).where(BatchRun.page_id == p.page_id).order_by(BatchRun.id.desc()))
        latest_runs[p.page_id] = run

    next_runs = {p.page_id: _next_runs_local(p, tz_name) for p in profiles}

    return templates.TemplateResponse(
        request=request,
        name="cron_manager.html",
        context={
            "request": request,
            "pages": pages,
            "profiles_by_page": profiles_by_page,
            "latest_runs": latest_runs,
            "next_runs": next_runs,
            "tz_name": tz_name,
            "msg": request.query_params.get("msg"),
            "level": request.query_params.get("level", "info"),
        },
    )


@router.post("/save")
def save_schedule(
    page_id: int = Form(...),
    videos_per_day: int = Form(1),
    batch_time: str = Form("02:00"),
    publish_slots_csv: str = Form(""),
    auto_schedule: str | None = Form(None),
    active: str | None = Form(None),
    db: Session = Depends(get_db),
):
    page = db.get(Page, page_id)
    if not page:
        return _redir("Page not found", "error")

    count = max(1, min(int(videos_per_day), 20))
    times = _clean_times_csv(batch_time)
    if not times:
        return _redir("Generation execution time is required (HH:MM, comma-separated)", "error")

    slots = _normalize_publish_slots(_clean_times_csv(publish_slots_csv), count)

    prof = db.scalar(select(PageProfile).where(PageProfile.page_id == page_id))
    if not prof:
        prof = PageProfile(page_id=page_id)
        db.add(prof)

    prof.videos_per_day = count
    prof.batch_time = ",".join(times)
    prof.publish_slots = ",".join(slots)
    prof.auto_schedule = bool(auto_schedule)
    prof.active = bool(active)
    db.commit()
    return _redir("Schedule saved", "success")


@router.post("/{page_id}/toggle")
def toggle_schedule(page_id: int, db: Session = Depends(get_db)):
    prof = db.scalar(select(PageProfile).where(PageProfile.page_id == page_id))
    if not prof:
        return _redir("Schedule not found", "error")
    prof.active = not prof.active
    db.commit()
    return _redir(f"Schedule {'enabled' if prof.active else 'disabled'}", "success")


@router.post("/{page_id}/delete")
def delete_schedule(page_id: int, db: Session = Depends(get_db)):
    prof = db.scalar(select(PageProfile).where(PageProfile.page_id == page_id))
    if not prof:
        return _redir("Schedule not found", "error")
    prof.active = False
    prof.auto_schedule = False
    prof.videos_per_day = 1
    prof.batch_time = ""
    prof.publish_slots = ""
    db.commit()
    return _redir("Schedule deleted", "success")
