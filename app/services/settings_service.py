from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import DEFAULT_SETTINGS
from app.models import Setting


def ensure_default_settings(db: Session) -> None:
    existing = {s.key for s in db.scalars(select(Setting)).all()}
    changed = False
    for key, value in DEFAULT_SETTINGS.items():
        if key not in existing:
            db.add(Setting(key=key, value=value))
            changed = True
    if changed:
        db.commit()


def get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.scalar(select(Setting).where(Setting.key == key))
    return row.value if row else default


def get_settings_map(db: Session) -> dict[str, str]:
    ensure_default_settings(db)
    return {s.key: s.value for s in db.scalars(select(Setting)).all()}


def set_settings_bulk(db: Session, items: dict[str, str]) -> None:
    existing = {s.key: s for s in db.scalars(select(Setting)).all()}
    for k, v in items.items():
        if k in existing:
            existing[k].value = v
        else:
            db.add(Setting(key=k, value=v))
    db.commit()
