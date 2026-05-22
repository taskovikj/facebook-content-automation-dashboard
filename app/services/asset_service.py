from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Asset


VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}


def ffprobe_duration(path: Path) -> float:
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return 0.0
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def save_asset_upload(db: Session, src: Path, original_name: str) -> Asset:
    safe_name = Path(original_name).name
    target = settings.STOCK_DIR / safe_name
    i = 1
    while target.exists():
        stem, suf = Path(safe_name).stem, Path(safe_name).suffix
        target = settings.STOCK_DIR / f"{stem}_{i}{suf}"
        i += 1

    shutil.move(str(src), str(target))
    obj = Asset(filename=target.name, path=str(target), duration_sec=ffprobe_duration(target), is_active=True)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


def sync_assets_from_disk(db: Session) -> None:
    for f in settings.STOCK_DIR.glob("*"):
        if not f.is_file() or f.suffix.lower() not in VIDEO_EXTS:
            continue
        existing = db.scalar(select(Asset).where(Asset.path == str(f)))
        if not existing:
            db.add(Asset(filename=f.name, path=str(f), duration_sec=ffprobe_duration(f), is_active=True))
    db.commit()


def list_assets(db: Session):
    return db.scalars(select(Asset).order_by(Asset.created_at.desc())).all()
