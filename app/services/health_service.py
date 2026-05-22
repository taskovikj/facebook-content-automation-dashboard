from __future__ import annotations

import platform
import shutil
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Asset, Page, PageProfile, Topic


def _check(name: str, ok: bool, detail: str, required: bool = True) -> dict[str, str | bool]:
    status = "ok" if ok else "error" if required else "warning"
    return {"name": name, "status": status, "detail": detail, "required": required}


def _dir_writable(path: Path) -> bool:
    path.mkdir(parents=True, exist_ok=True)
    probe = path / ".write_test"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def collect_readiness(db: Session) -> dict:
    checks: list[dict[str, str | bool]] = []

    try:
        db.execute(text("select 1"))
        checks.append(_check("Database", True, f"SQLite at {settings.DB_PATH}"))
    except Exception as exc:
        checks.append(_check("Database", False, f"Database check failed: {exc}"))

    checks.append(_check("Data directory", _dir_writable(settings.DATA_DIR), str(settings.DATA_DIR)))
    checks.append(_check("Stock clips directory", _dir_writable(settings.STOCK_DIR), str(settings.STOCK_DIR)))
    checks.append(_check("Rendered output directory", _dir_writable(settings.RENDERED_DIR), str(settings.RENDERED_DIR)))

    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    checks.append(_check("ffmpeg", bool(ffmpeg), ffmpeg or "Install ffmpeg and add it to PATH"))
    checks.append(_check("ffprobe", bool(ffprobe), ffprobe or "Install ffmpeg/ffprobe and add it to PATH"))

    page_key_count = db.query(PageProfile).filter(PageProfile.openai_api_key.is_not(None)).count()
    has_openai_key = bool(settings.OPENAI_API_KEY) or page_key_count > 0
    checks.append(
        _check(
            "OpenAI key",
            has_openai_key,
            "Configured via .env or page profile" if has_openai_key else "Add OPENAI_API_KEY or a page-level key",
            required=False,
        )
    )

    active_pages = db.query(Page).filter(Page.is_active == True).count()
    checks.append(_check("Active Facebook pages", active_pages > 0, f"{active_pages} active page(s)", required=False))

    stock_clips = db.query(Asset).filter(Asset.is_active == True).count()
    checks.append(_check("Active stock clips", stock_clips >= 2, f"{stock_clips} active clip(s); generation needs at least 2", required=False))

    pending_topics = db.query(Topic).filter(Topic.status == "pending").count()
    checks.append(_check("Pending topics", pending_topics > 0, f"{pending_topics} pending topic(s)", required=False))

    has_error = any(c["status"] == "error" for c in checks)
    has_warning = any(c["status"] == "warning" for c in checks)
    status = "error" if has_error else "warning" if has_warning else "ok"

    return {
        "status": status,
        "checks": checks,
        "app": settings.APP_NAME,
        "environment": settings.APP_ENV,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
    }
