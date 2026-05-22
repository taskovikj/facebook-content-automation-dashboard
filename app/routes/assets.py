from __future__ import annotations

from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import Asset
from app.services.asset_service import VIDEO_EXTS, list_assets, save_asset_upload
from app.services.logging_service import log_event

router = APIRouter(prefix="/assets", tags=["assets"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _redir(msg: str, level: str = "info"):
    return RedirectResponse(url=f"/assets?msg={quote_plus(msg)}&level={level}", status_code=303)


@router.get("", response_class=HTMLResponse)
def assets_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(
        request=request,
        name="assets.html",
        context={"request": request, "rows": list_assets(db), "msg": request.query_params.get("msg"), "level": request.query_params.get("level", "info")},
    )


@router.post("/upload")
async def upload_asset(file: UploadFile = File(...), db: Session = Depends(get_db)):
    safe_name = Path(file.filename or "").name
    if not safe_name:
        return _redir("Missing filename", "error")
    if Path(safe_name).suffix.lower() not in VIDEO_EXTS:
        return _redir("Unsupported video type", "error")
    tmp = settings.UPLOADS_DIR / safe_name
    tmp.write_bytes(await file.read())
    row = save_asset_upload(db, tmp, safe_name)
    log_event("INFO", "stock_uploaded", f"asset={row.filename}", str(row.id))
    return _redir("Upload complete", "success")


@router.post("/{asset_id}/toggle")
def toggle_asset(asset_id: int, db: Session = Depends(get_db)):
    a = db.get(Asset, asset_id)
    if a:
        a.is_active = not a.is_active
        db.commit()
    return _redir("Asset toggled", "success")


@router.post("/{asset_id}/delete")
def delete_asset(asset_id: int, db: Session = Depends(get_db)):
    a = db.get(Asset, asset_id)
    if a:
        p = Path(a.path)
        if p.exists():
            p.unlink()
        db.delete(a)
        db.commit()
    return _redir("Asset deleted", "success")
