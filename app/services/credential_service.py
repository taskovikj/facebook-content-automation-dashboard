from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Credential, Page


def list_credentials(db: Session):
    return db.scalars(select(Credential).order_by(Credential.created_at.desc())).all()


def add_credential(db: Session, name: str, ctype: str, value: str, source_page_id: int | None = None):
    db.add(Credential(name=name.strip(), type=ctype.strip(), value=value.strip(), source_page_id=source_page_id))
    db.commit()


def resolve_page_token(db: Session, page: Page) -> str:
    # Page must always use its own token.
    if page.page_access_token and page.page_access_token.strip():
        return page.page_access_token.strip()
    raise RuntimeError(f"No page access token set for page {page.name}")
