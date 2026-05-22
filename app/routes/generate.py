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
from app.models import Job, Page, PageProfile
from app.services.generate_service import generate_reels
from app.services.settings_service import get_settings_map

router = APIRouter(prefix="/generate", tags=["generate"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _redir(msg: str, level: str = "info"):
    return RedirectResponse(url=f"/generate?msg={quote_plus(msg)}&level={level}", status_code=303)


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
    # spread through the day in roughly 3h steps
    hour = (9 + (idx * 3)) % 24
    return f"{hour:02d}:00"


def _normalize_publish_slots(slots: list[str], count: int) -> list[str]:
    count = max(1, min(count, 20))
    out = list(slots[:count])
    while len(out) < count:
        candidate = _default_publish_slot(len(out))
        if candidate not in out:
            out.append(candidate)
        else:
            out.append(f"{(len(out) % 24):02d}:30")
    return out


@router.get("", response_class=HTMLResponse)
def generate_page(request: Request, db: Session = Depends(get_db)):
    cfg = get_settings_map(db)
    pages = db.scalars(select(Page).where(Page.is_active == True).order_by(Page.name.asc())).all()
    jobs = db.scalars(select(Job).order_by(Job.created_at.desc()).limit(30)).all()
    profiles = {p.page_id: p for p in db.scalars(select(PageProfile)).all()}
    return templates.TemplateResponse(
        request=request,
        name="generate.html",
        context={
            "request": request,
            "pages": pages,
            "jobs": jobs,
            "defaults": cfg,
            "profiles": profiles,
            "msg": request.query_params.get("msg"),
            "level": request.query_params.get("level", "info"),
        },
    )


@router.post("/schedule/save")
def save_schedule(
    page_id: int = Form(...),
    daily_reel_count: int = Form(1),
    generation_times: str = Form("02:00"),
    publish_slots: list[str] = Form(default=[]),
    publish_slots_csv: str = Form(""),
    auto_schedule: str | None = Form(None),
    active: str | None = Form(None),
    db: Session = Depends(get_db),
):
    page = db.get(Page, page_id)
    if not page:
        return _redir("Page not found", "error")

    reel_count = max(1, min(int(daily_reel_count), 20))
    gen_times = _clean_times_csv(generation_times)
    if not gen_times:
        return _redir("Generation time is required (HH:MM, comma-separated for multiple)", "error")

    ui_slots = [x.strip() for x in publish_slots if x and x.strip()]
    csv_slots = _clean_times_csv(publish_slots_csv)
    cleaned_slots = _clean_times_csv(",".join(ui_slots if ui_slots else csv_slots))
    normalized_slots = _normalize_publish_slots(cleaned_slots, reel_count)

    prof = db.scalar(select(PageProfile).where(PageProfile.page_id == page_id))
    if not prof:
        prof = PageProfile(page_id=page_id)
        db.add(prof)

    prof.videos_per_day = reel_count
    prof.batch_time = ",".join(gen_times)
    prof.publish_slots = ",".join(normalized_slots)
    prof.auto_schedule = bool(auto_schedule)
    prof.active = bool(active)
    db.commit()
    return _redir("Daily schedule saved", "success")


@router.post("/run")
def run_generate(
    count: int = Form(1),
    page_ids: list[int] = Form(default=[]),
    auto_schedule: str | None = Form(None),
    publish_at: str = Form(""),
    db: Session = Depends(get_db),
):
    schedule_dt = None
    if publish_at.strip():
        try:
            schedule_dt = datetime.fromisoformat(publish_at.strip())
        except ValueError:
            schedule_dt = None

    try:
        n = generate_reels(
            db,
            count=max(1, min(int(count), 20)),
            page_ids=page_ids,
            auto_schedule=bool(auto_schedule),
            publish_at=schedule_dt,
        )
        return _redir(f"Generation finished. Created {n} reel(s)", "success")
    except Exception as e:
        return _redir(f"Generation failed: {e}", "error")
