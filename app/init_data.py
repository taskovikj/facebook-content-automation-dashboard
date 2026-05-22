from __future__ import annotations

from sqlalchemy import text

from app.config import ensure_dirs
from app.db import Base, SessionLocal, engine
from app.services.settings_service import ensure_default_settings


def _column_exists(conn, table: str, col: str) -> bool:
    rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
    return any(r[1] == col for r in rows)


def run_migrations() -> None:
    with engine.begin() as conn:
        if _column_exists(conn, "pages", "token_source_page_id") is False:
            conn.execute(text("ALTER TABLE pages ADD COLUMN token_source_page_id INTEGER"))
        if _column_exists(conn, "jobs", "page_id") is False:
            conn.execute(text("ALTER TABLE jobs ADD COLUMN page_id INTEGER"))
        if _column_exists(conn, "jobs", "processing_started_at") is False:
            conn.execute(text("ALTER TABLE jobs ADD COLUMN processing_started_at DATETIME"))
        if _column_exists(conn, "page_profiles", "openai_api_key") is False:
            conn.execute(text("ALTER TABLE page_profiles ADD COLUMN openai_api_key TEXT"))
        if _column_exists(conn, "page_profiles", "openai_key_source_page_id") is False:
            conn.execute(text("ALTER TABLE page_profiles ADD COLUMN openai_key_source_page_id INTEGER"))


def init_all() -> None:
    ensure_dirs()
    Base.metadata.create_all(bind=engine)
    run_migrations()
    db = SessionLocal()
    try:
        ensure_default_settings(db)
    finally:
        db.close()
