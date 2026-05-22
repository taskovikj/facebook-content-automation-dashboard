from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Topic


def list_topics(db: Session):
    return db.scalars(select(Topic).order_by(Topic.created_at.desc())).all()


def add_one_topic(db: Session, text: str) -> bool:
    text = text.strip()
    if not text:
        return False
    exists = db.scalar(select(Topic).where(Topic.topic_text == text))
    if exists:
        return False
    db.add(Topic(topic_text=text, status="pending"))
    db.commit()
    return True


def bulk_add_topics(db: Session, raw: str) -> int:
    count = 0
    for line in [x.strip() for x in raw.splitlines() if x.strip()]:
        if add_one_topic(db, line):
            count += 1
    return count


def pick_next_pending_topic(db: Session) -> Topic | None:
    return db.scalar(
        select(Topic)
        .where(Topic.status == "pending")
        .order_by(Topic.created_at.asc())
    )


def mark_topic_used(db: Session, topic: Topic) -> None:
    topic.status = "used"
    topic.used_at = datetime.utcnow()
    db.commit()


def mark_topic_failed(db: Session, topic: Topic) -> None:
    topic.status = "failed"
    db.commit()


def pending_count(db: Session) -> int:
    return db.query(Topic).filter(Topic.status == "pending").count()
