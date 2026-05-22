from __future__ import annotations

from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Credential, Page
from app.services.credential_service import add_credential, list_credentials

router = APIRouter(prefix="/credentials", tags=["credentials"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _redir(msg: str, level: str = "info"):
    return RedirectResponse(url=f"/credentials?msg={quote_plus(msg)}&level={level}", status_code=303)


@router.get("", response_class=HTMLResponse)
def page(request: Request, db: Session = Depends(get_db)):
    creds = list_credentials(db)
    pages = db.scalars(select(Page).order_by(Page.name.asc())).all()
    return templates.TemplateResponse(request=request, name="credentials.html", context={"request": request, "rows": creds, "pages": pages, "msg": request.query_params.get("msg"), "level": request.query_params.get("level", "info")})


@router.post("/add")
def add(
    name: str = Form(...),
    type: str = Form(...),
    value: str = Form(...),
    source_page_id: str = Form(""),
    db: Session = Depends(get_db),
):
    sid = int(source_page_id) if source_page_id.strip() else None
    add_credential(db, name, type, value, sid)
    return _redir("Credential saved", "success")


@router.post("/{cred_id}/delete")
def delete(cred_id: int, db: Session = Depends(get_db)):
    c = db.get(Credential, cred_id)
    if c:
        db.delete(c)
        db.commit()
    return _redir("Credential deleted", "success")
