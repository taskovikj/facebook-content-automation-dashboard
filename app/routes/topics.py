from __future__ import annotations

from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Topic
from app.services.logging_service import log_event
from app.services.topic_service import add_one_topic, bulk_add_topics, list_topics

router = APIRouter(prefix="/topics", tags=["topics"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _redir(msg: str, level: str = "info"):
    return RedirectResponse(url=f"/topics?msg={quote_plus(msg)}&level={level}", status_code=303)


@router.get("", response_class=HTMLResponse)
def topics_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(
        request=request,
        name="topics.html",
        context={"request": request, "rows": list_topics(db), "msg": request.query_params.get("msg"), "level": request.query_params.get("level", "info")},
    )


@router.post("/add-one")
def add_one(topic_text: str = Form(...), db: Session = Depends(get_db)):
    ok = add_one_topic(db, topic_text)
    if ok:
        log_event("INFO", "topic_created", topic_text)
    return _redir("Topic added" if ok else "Topic exists or empty", "success" if ok else "error")


@router.post("/add-many")
def add_many(raw_topics: str = Form(...), db: Session = Depends(get_db)):
    n = bulk_add_topics(db, raw_topics)
    log_event("INFO", "topic_created", f"bulk_added={n}")
    return _redir(f"Added {n} topics", "success")


@router.post("/{topic_id}/set-status")
def set_status(topic_id: int, status: str = Form(...), db: Session = Depends(get_db)):
    t = db.get(Topic, topic_id)
    if not t:
        return _redir("Topic not found", "error")
    if status not in {"pending", "used", "failed", "archived"}:
        return _redir("Invalid status", "error")
    t.status = status
    db.commit()
    return _redir("Topic updated", "success")


@router.post("/{topic_id}/delete")
def delete(topic_id: int, db: Session = Depends(get_db)):
    t = db.get(Topic, topic_id)
    if t:
        db.delete(t)
        db.commit()
    return _redir("Topic deleted", "success")
