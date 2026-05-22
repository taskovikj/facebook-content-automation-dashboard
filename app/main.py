from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import BASE_DIR, ensure_dirs, settings
from app.db import SessionLocal
from app.init_data import init_all
from app.routes import assets, credentials, cron_manager, dashboard, generate, health, library, logs, manual, pages, profiles, queue, settings as settings_route, topics, video_shorts
from app.services.asset_service import sync_assets_from_disk
from app.services.logging_service import log_event
from app.services.scheduler_service import start_scheduler, stop_scheduler

app = FastAPI(title=settings.APP_NAME)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")

app.include_router(dashboard.router)
app.include_router(pages.router)
app.include_router(topics.router)
app.include_router(assets.router)
app.include_router(generate.router)
app.include_router(queue.router)
app.include_router(profiles.router)
app.include_router(cron_manager.router)
app.include_router(credentials.router)
app.include_router(manual.router)
app.include_router(library.router)
app.include_router(settings_route.router)
app.include_router(logs.router)
app.include_router(video_shorts.router)
app.include_router(video_shorts.api_router)
app.include_router(health.router)


@app.on_event("startup")
def startup() -> None:
    ensure_dirs()
    init_all()
    db = SessionLocal()
    try:
        sync_assets_from_disk(db)
    finally:
        db.close()
    start_scheduler()
    log_event("INFO", "startup", f"{settings.APP_NAME} started")


@app.on_event("shutdown")
def shutdown() -> None:
    stop_scheduler()


@app.get("/file")
def get_file(path: str):
    p = Path(path).resolve()
    allowed = settings.DATA_DIR.resolve()
    try:
        p.relative_to(allowed)
    except ValueError:
        raise HTTPException(status_code=403, detail="Path not allowed")
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(p)
