from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import Page, PageProfile
from app.routes.generate import save_schedule
from app.routes.pages import add_page
from app.services import generate_service
from app.services.generate_service import _next_day_slots, _resolve_openai_key_for_page

BASE_DIR = Path(__file__).resolve().parents[1]


def _db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    return TestingSessionLocal()


def test_add_page_requires_page_id_and_token():
    db = _db_session()
    try:
        resp1 = add_page(name="A", page_id="", page_access_token="tok", notes="", openai_api_key="", openai_key_source_page_id="", is_active="on", db=db)
        assert "Page+ID+is+required" in resp1.headers["location"]

        resp2 = add_page(name="A", page_id="123", page_access_token="", notes="", openai_api_key="", openai_key_source_page_id="", is_active="on", db=db)
        assert "Page+access+token+is+required" in resp2.headers["location"]
    finally:
        db.close()


def test_openai_key_fallback_logic():
    db = _db_session()
    try:
        page = Page(name="P1", page_id="1", page_access_token="ptok")
        db.add(page)
        db.commit()
        db.refresh(page)

        old = generate_service.settings.OPENAI_API_KEY
        generate_service.settings.OPENAI_API_KEY = "ENV_KEY"
        assert _resolve_openai_key_for_page(db, page.id) == "ENV_KEY"

        prof = PageProfile(page_id=page.id, openai_api_key="PAGE_KEY")
        db.add(prof)
        db.commit()
        assert _resolve_openai_key_for_page(db, page.id) == "PAGE_KEY"
        generate_service.settings.OPENAI_API_KEY = old
    finally:
        db.close()


def test_generate_schedule_persistence_and_slot_normalization():
    db = _db_session()
    try:
        page = Page(name="P1", page_id="1", page_access_token="ptok")
        db.add(page)
        db.commit()
        db.refresh(page)

        resp = save_schedule(
            page_id=page.id,
            daily_reel_count=5,
            generation_times="02:00,14:00",
            publish_slots=["00:10", "03:00", "08:30"],
            publish_slots_csv="",
            auto_schedule="on",
            active="on",
            db=db,
        )
        assert "Daily+schedule+saved" in resp.headers["location"]

        prof = db.query(PageProfile).filter(PageProfile.page_id == page.id).first()
        assert prof is not None
        assert prof.videos_per_day == 5
        assert prof.batch_time == "02:00,14:00"
        assert len([x for x in prof.publish_slots.split(",") if x.strip()]) == 5
    finally:
        db.close()


def test_timezone_next_day_slot_conversion():
    # 22:30 UTC on Jan 1 is 23:30 Europe/Berlin -> next local day should be Jan 2
    slots = _next_day_slots(datetime(2026, 1, 1, 22, 30, 0), "00:10", 1, "Europe/Berlin")
    assert len(slots) == 1
    # 00:10 Europe/Berlin Jan 2 => 23:10 UTC Jan 1 (winter UTC+1)
    assert slots[0] == datetime(2026, 1, 1, 23, 10, 0)


def test_secret_inputs_masked_and_not_prefilled():
    pages_tpl = (BASE_DIR / "app" / "templates" / "pages.html").read_text(encoding="utf-8")
    creds_tpl = (BASE_DIR / "app" / "templates" / "credentials.html").read_text(encoding="utf-8")
    profiles_tpl = (BASE_DIR / "app" / "templates" / "profiles.html").read_text(encoding="utf-8")

    assert 'type="password" name="page_access_token"' in pages_tpl
    assert 'type="password" name="openai_api_key"' in pages_tpl
    assert "p.page_access_token" not in pages_tpl
    assert 'type="password" name="value"' in creds_tpl
    assert 'type="password" name="openai_api_key"' in profiles_tpl
