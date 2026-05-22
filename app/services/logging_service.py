from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from app.config import settings
from app.db import SessionLocal
from app.models import AppLog

LOG_PATH = settings.LOG_DIR / "app.log"


def setup_logging() -> logging.Logger:
    logger = logging.getLogger("fb_content_automation")
    if logger.handlers:
        return logger

    settings.LOG_DIR.mkdir(parents=True, exist_ok=True)
    level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    logger.setLevel(level)
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")

    fh = RotatingFileHandler(LOG_PATH, maxBytes=3_000_000, backupCount=5)
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)

    logger.addHandler(fh)
    logger.addHandler(sh)
    logger.propagate = False
    return logger


logger = setup_logging()


def log_event(level: str, event: str, message: str, related_id: str | None = None) -> None:
    level_u = level.upper()
    getattr(logger, level_u.lower(), logger.info)("%s | %s", event, message)
    db = SessionLocal()
    try:
        db.add(AppLog(level=level_u, event=event, message=message, related_id=related_id))
        db.commit()
    except Exception:
        db.rollback()
        logger.debug("database log write skipped", exc_info=True)
    finally:
        db.close()


def tail_file_logs(limit: int = 300) -> str:
    if not LOG_PATH.exists():
        return ""
    lines = LOG_PATH.read_text(encoding="utf-8", errors="ignore").splitlines()
    return "\n".join(lines[-limit:])
