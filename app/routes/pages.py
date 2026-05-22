from __future__ import annotations

from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Page, PageProfile
from app.services.credential_service import resolve_page_token
from app.services.facebook_service import test_page_connection
from app.services.logging_service import log_event

router = APIRouter(prefix="/pages", tags=["pages"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _redir(msg: str, level: str = "info"):
    return RedirectResponse(url=f"/pages?msg={quote_plus(msg)}&level={level}", status_code=303)


def _upsert_profile_openai(db: Session, page_id: int, openai_api_key: str, openai_key_source_page_id: str):
    prof = db.scalar(select(PageProfile).where(PageProfile.page_id == page_id))
    if not prof:
        prof = PageProfile(page_id=page_id)
        db.add(prof)
    if openai_api_key.strip():
        prof.openai_api_key = openai_api_key.strip()
    # keep existing key if left blank
    prof.openai_key_source_page_id = int(openai_key_source_page_id) if openai_key_source_page_id.strip() else None


@router.get("", response_class=HTMLResponse)
def list_pages(request: Request, db: Session = Depends(get_db)):
    rows = db.query(Page).order_by(Page.created_at.desc()).all()
    profiles = {p.page_id: p for p in db.scalars(select(PageProfile)).all()}
    return templates.TemplateResponse(
        request=request,
        name="pages.html",
        context={
            "request": request,
            "rows": rows,
            "profiles": profiles,
            "all_pages": rows,
            "msg": request.query_params.get("msg"),
            "level": request.query_params.get("level", "info"),
        },
    )


@router.post("/add")
def add_page(
    name: str = Form(...),
    page_id: str = Form(...),
    page_access_token: str = Form(...),
    notes: str = Form(""),
    openai_api_key: str = Form(""),
    openai_key_source_page_id: str = Form(""),
    is_active: str | None = Form(None),
    db: Session = Depends(get_db),
):
    if not page_id.strip():
        return _redir("Page ID is required", "error")
    if not page_access_token.strip():
        return _redir("Page access token is required", "error")

    row = Page(
        name=name.strip(),
        page_id=page_id.strip(),
        page_access_token=page_access_token.strip(),
        token_source_page_id=None,
        notes=notes.strip() or None,
        is_active=bool(is_active),
    )
    db.add(row)
    db.commit()
    _upsert_profile_openai(db, row.id, openai_api_key, openai_key_source_page_id)
    db.commit()
    log_event("INFO", "page_saved", f"page={name.strip()}")
    return _redir("Page added", "success")


@router.post("/{row_id}/edit")
def edit_page(
    row_id: int,
    name: str = Form(...),
    page_id: str = Form(...),
    page_access_token: str = Form(""),
    notes: str = Form(""),
    openai_api_key: str = Form(""),
    openai_key_source_page_id: str = Form(""),
    is_active: str | None = Form(None),
    db: Session = Depends(get_db),
):
    row = db.get(Page, row_id)
    if not row:
        return _redir("Page not found", "error")
    if not page_id.strip():
        return _redir("Page ID is required", "error")

    row.name = name.strip()
    row.page_id = page_id.strip()
    if page_access_token.strip():
        row.page_access_token = page_access_token.strip()
    if not row.page_access_token:
        return _redir("Page access token is required", "error")

    row.token_source_page_id = None
    row.notes = notes.strip() or None
    row.is_active = bool(is_active)
    _upsert_profile_openai(db, row.id, openai_api_key, openai_key_source_page_id)
    db.commit()
    log_event("INFO", "page_saved", f"page={row.name}", str(row.id))
    return _redir("Page updated", "success")


@router.post("/{row_id}/toggle")
def toggle_page(row_id: int, db: Session = Depends(get_db)):
    row = db.get(Page, row_id)
    if row:
        row.is_active = not row.is_active
        db.commit()
        log_event("INFO", "page_saved", f"page={row.name} active={row.is_active}", str(row.id))
    return _redir("Page toggled", "success")


@router.post("/{row_id}/delete")
def delete_page(row_id: int, db: Session = Depends(get_db)):
    row = db.get(Page, row_id)
    if row:
        name = row.name
        db.delete(row)
        db.commit()
        log_event("INFO", "page_deleted", f"page={name}", str(row_id))
    return _redir("Page deleted", "success")


@router.post("/{row_id}/test")
def test_conn(row_id: int, db: Session = Depends(get_db)):
    row = db.get(Page, row_id)
    if not row:
        return _redir("Page not found", "error")
    try:
        token = resolve_page_token(db, row)
    except Exception as e:
        return _redir(f"Connection failed: {e}", "error")
    ok, detail = test_page_connection(row.page_id, token)
    if ok:
        log_event("INFO", "token_test_success", detail, str(row.id))
        return _redir(f"Connection OK: {detail}", "success")
    log_event("ERROR", "token_test_failure", detail, str(row.id))
    return _redir(f"Connection failed: {detail}", "error")
