from __future__ import annotations

from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.db import get_db
from app.services.scheduler_service import refresh_scheduler
from app.services.settings_service import get_settings_map, set_settings_bulk

router = APIRouter(prefix="/settings", tags=["settings"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))

SETTING_KEYS = [
    "app_host",
    "app_port",
    "app_timezone",
    "openai_script_model",
    "openai_script_temperature",
    "tts_model",
    "tts_voice",
    "transcription_model",
    "subtitle_font_size",
    "subtitle_y",
    "output_resolution",
    "low_topic_threshold",
    "generation_cron",
    "publish_poll_interval_seconds",
    "default_generate_count",
    "default_publish_times",
    "default_script_style",
    "default_tone",
    "telegram_bot_token",
    "telegram_chat_id",
    "job_timeout_script_sec",
    "job_timeout_tts_sec",
    "job_timeout_transcribe_sec",
    "job_timeout_render_sec",
    "job_timeout_publish_sec",
    "recover_stale_minutes",
    "render_preset",
    "render_crf",
    "render_fps",
    "render_max_threads",
]


def _redir(msg: str, level: str = "info"):
    return RedirectResponse(url=f"/settings?msg={quote_plus(msg)}&level={level}", status_code=303)


@router.get("", response_class=HTMLResponse)
def settings_page(request: Request, db: Session = Depends(get_db)):
    vals = get_settings_map(db)
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={"request": request, "vals": vals, "msg": request.query_params.get("msg"), "level": request.query_params.get("level", "info")},
    )


SECRET_SETTING_KEYS = {"telegram_bot_token", "telegram_chat_id"}


@router.post("/save")
async def save(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    current = get_settings_map(db)
    payload: dict[str, str] = {}
    for k in SETTING_KEYS:
        v = str(form.get(k, "")).strip()
        if k in SECRET_SETTING_KEYS and not v:
            payload[k] = current.get(k, "")
        else:
            payload[k] = v
    set_settings_bulk(db, payload)
    refresh_scheduler()
    return _redir("Settings saved", "success")
