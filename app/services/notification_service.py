from __future__ import annotations

import requests
from sqlalchemy.orm import Session

from app.models import NotificationLog
from app.services.logging_service import log_event
from app.services.settings_service import get_settings_map


def notify(db: Session, message: str) -> None:
    cfg = get_settings_map(db)
    token = cfg.get("telegram_bot_token", "").strip()
    chat_id = cfg.get("telegram_chat_id", "").strip()
    if token and chat_id:
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": message},
                timeout=20,
            )
            status = "sent" if r.ok else f"failed:{r.status_code}"
            db.add(NotificationLog(channel="telegram", message=message, status=status))
            db.commit()
            log_event("INFO", "notification", f"telegram {status}")
            return
        except Exception as e:
            db.add(NotificationLog(channel="telegram", message=message, status=f"error:{e}"))
            db.commit()
    db.add(NotificationLog(channel="log", message=message, status="logged"))
    db.commit()
    log_event("INFO", "notification", message)
