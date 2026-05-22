from __future__ import annotations

import json
import random
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Asset, BatchRun, Job, PageProfile, PublishQueue, Topic
from app.services.logging_service import log_event
from app.services.notification_service import notify
from app.services.openai_service import generate_script, tts
from app.services.render_service import render_final
from app.services.settings_service import get_settings_map
from app.services.subtitle_service import chunk_words, write_ass
from app.services.topic_service import mark_topic_failed, mark_topic_used, pick_next_pending_topic
from app.services.transcription_service import transcribe_words

_LAST_ASSET_PAIR: tuple[int, int] | None = None


def _pick_assets(assets: list[Asset]) -> list[Path]:
    global _LAST_ASSET_PAIR
    if len(assets) < 2:
        raise RuntimeError("Need at least 2 active stock clips")

    ids = [a.id for a in assets]
    if len(ids) == 2:
        pair = tuple(sorted((ids[0], ids[1])))
    else:
        pair = None
        for _ in range(12):
            a, b = random.sample(ids, 2)
            cand = tuple(sorted((a, b)))
            if cand != _LAST_ASSET_PAIR:
                pair = cand
                break
        if pair is None:
            a, b = random.sample(ids, 2)
            pair = tuple(sorted((a, b)))

    _LAST_ASSET_PAIR = pair
    by_id = {a.id: Path(a.path) for a in assets}
    return [by_id[pair[0]], by_id[pair[1]]]


def _with_timeout(fn, timeout_sec: int, *args, **kwargs):
    with ThreadPoolExecutor(max_workers=1) as ex:
        fut = ex.submit(fn, *args, **kwargs)
        try:
            return fut.result(timeout=timeout_sec)
        except FuturesTimeoutError:
            raise TimeoutError(f"timeout after {timeout_sec}s")


def _next_day_slots(now_utc: datetime, slots_csv: str, count: int, tz_name: str) -> list[datetime]:
    tz = ZoneInfo(tz_name)
    now_local = now_utc.replace(tzinfo=timezone.utc).astimezone(tz)
    next_local_date = (now_local + timedelta(days=1)).date()

    parsed: list[tuple[int, int]] = []
    for slot in [x.strip() for x in slots_csv.split(",") if x.strip()]:
        try:
            h, m = [int(y) for y in slot.split(":", 1)]
            if 0 <= h <= 23 and 0 <= m <= 59:
                parsed.append((h, m))
        except Exception:
            continue

    parsed = sorted(list(dict.fromkeys(parsed)))
    while len(parsed) < max(1, count):
        idx = len(parsed)
        parsed.append((((9 + (idx * 3)) % 24), 0))

    out: list[datetime] = []
    for h, m in parsed[: max(1, count)]:
        local_dt = datetime(next_local_date.year, next_local_date.month, next_local_date.day, h, m, tzinfo=tz)
        out.append(local_dt.astimezone(timezone.utc).replace(tzinfo=None))
    return sorted(out)


def _resolve_openai_key_for_page(db: Session, page_id: int) -> str | None:
    prof = db.scalar(select(PageProfile).where(PageProfile.page_id == page_id))
    if prof and prof.openai_api_key:
        return prof.openai_api_key
    if prof and prof.openai_key_source_page_id:
        src = db.scalar(select(PageProfile).where(PageProfile.page_id == prof.openai_key_source_page_id))
        if src and src.openai_api_key:
            return src.openai_api_key
    # fallback to .env key if page-specific key is not set
    return settings.OPENAI_API_KEY or None


def create_single_video(
    db: Session,
    page_id: int,
    topic: Topic,
    script_style: str,
    tone: str,
    target_duration_sec: int,
    cta_enabled: bool,
) -> Job:
    cfg = get_settings_map(db)
    api_key = _resolve_openai_key_for_page(db, page_id)

    if not api_key:
        raise RuntimeError("No OpenAI key configured for this page profile. Set page key or key source page.")

    target_duration_sec = max(10, min(int(target_duration_sec), 70))

    script_model = cfg.get("openai_script_model", "gpt-4o-mini")
    script_temp = float(cfg.get("openai_script_temperature", "0.7"))
    tts_model = cfg.get("tts_model", "gpt-4o-mini-tts")
    tts_voice = cfg.get("tts_voice", "alloy")
    tx_model = cfg.get("transcription_model", "whisper-1")
    font_size = int(cfg.get("subtitle_font_size", "72"))
    subtitle_y = int(cfg.get("subtitle_y", "820"))
    resolution = cfg.get("output_resolution", "1080x1920")

    timeout_script = int(cfg.get("job_timeout_script_sec", "45"))
    timeout_tts = int(cfg.get("job_timeout_tts_sec", "90"))
    timeout_tx = int(cfg.get("job_timeout_transcribe_sec", "120"))
    timeout_render = int(cfg.get("job_timeout_render_sec", "420"))
    render_preset = cfg.get("render_preset", "superfast")
    render_crf = int(cfg.get("render_crf", "25"))
    render_fps = int(cfg.get("render_fps", "24"))
    render_max_threads = int(cfg.get("render_max_threads", "2"))

    assets = db.scalars(select(Asset).where(Asset.is_active == True).order_by(Asset.id.asc())).all()
    if len(assets) < 2:
        raise RuntimeError("Need at least 2 active stock clips")

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f")
    job = Job(page_id=page_id, topic_id=topic.id, status="running", processing_started_at=datetime.utcnow())
    db.add(job)
    db.commit()
    db.refresh(job)

    try:
        content = _with_timeout(
            generate_script,
            timeout_script,
            topic.topic_text,
            script_model,
            script_temp,
            script_style,
            tone,
            target_duration_sec,
            cta_enabled,
            api_key,
        )

        manifest_path = settings.MANIFEST_DIR / f"{ts}.json"
        manifest_path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")

        audio_path = settings.AUDIO_DIR / f"{ts}_voice.mp3"
        _with_timeout(tts, timeout_tts, content["script"], audio_path, tts_model, tts_voice, "mp3", api_key)

        words = _with_timeout(transcribe_words, timeout_tx, audio_path, tx_model, api_key)
        chunks = chunk_words(words)
        sub_path = settings.SUBTITLE_DIR / f"{ts}.ass"
        write_ass(chunks, sub_path, font_size=font_size, y_margin=subtitle_y)

        video_path = settings.RENDERED_DIR / f"{ts}_final.mp4"
        duration = render_final(
            audio_path,
            sub_path,
            _pick_assets(assets),
            video_path,
            ts,
            resolution,
            preset=render_preset,
            crf=render_crf,
            fps=render_fps,
            max_threads=render_max_threads,
            timeout_sec=timeout_render,
        )

        if float(duration) > 70.0:
            raise RuntimeError(f"Generated reel exceeds hard limit (70s): {duration:.2f}s")

        job.status = "generated"
        job.script_text = content["script"]
        job.description_text = content["description"]
        job.voice_path = str(audio_path)
        job.subtitle_path = str(sub_path)
        job.video_path = str(video_path)
        job.manifest_path = str(manifest_path)
        job.duration_sec = float(duration)
        job.error_message = None
        job.processing_started_at = None
        db.commit()
        mark_topic_used(db, topic)
        log_event("INFO", "generation_success", f"job={job.id} page={page_id}", str(job.id))
        return job

    except Exception as e:
        job.status = "failed"
        job.error_message = str(e)
        job.processing_started_at = None
        db.commit()
        mark_topic_failed(db, topic)
        log_event("ERROR", "generation_failure", f"page={page_id} topic={topic.id} err={e}", str(topic.id))
        raise


def create_single_video_from_script(
    db: Session,
    page_id: int,
    topic: Topic,
    script_text: str,
    description_text: str,
    target_duration_sec: int,
) -> Job:
    cfg = get_settings_map(db)
    api_key = _resolve_openai_key_for_page(db, page_id)

    if not api_key:
        raise RuntimeError("No OpenAI key configured for this page profile. Set page key or key source page.")

    target_duration_sec = max(10, min(int(target_duration_sec), 70))

    tts_model = cfg.get("tts_model", "gpt-4o-mini-tts")
    tts_voice = cfg.get("tts_voice", "alloy")
    tx_model = cfg.get("transcription_model", "whisper-1")
    font_size = int(cfg.get("subtitle_font_size", "72"))
    subtitle_y = int(cfg.get("subtitle_y", "820"))
    resolution = cfg.get("output_resolution", "1080x1920")

    timeout_tts = int(cfg.get("job_timeout_tts_sec", "90"))
    timeout_tx = int(cfg.get("job_timeout_transcribe_sec", "120"))
    timeout_render = int(cfg.get("job_timeout_render_sec", "420"))
    render_preset = cfg.get("render_preset", "superfast")
    render_crf = int(cfg.get("render_crf", "25"))
    render_fps = int(cfg.get("render_fps", "24"))
    render_max_threads = int(cfg.get("render_max_threads", "2"))

    assets = db.scalars(select(Asset).where(Asset.is_active == True).order_by(Asset.id.asc())).all()
    if len(assets) < 2:
        raise RuntimeError("Need at least 2 active stock clips")

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f")
    job = Job(page_id=page_id, topic_id=topic.id, status="running", processing_started_at=datetime.utcnow())
    db.add(job)
    db.commit()
    db.refresh(job)

    try:
        manifest_path = settings.MANIFEST_DIR / f"{ts}.json"
        manifest_path.write_text(
            json.dumps({"topic": topic.topic_text, "script": script_text, "description": description_text}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        audio_path = settings.AUDIO_DIR / f"{ts}_voice.mp3"
        _with_timeout(tts, timeout_tts, script_text, audio_path, tts_model, tts_voice, "mp3", api_key)

        words = _with_timeout(transcribe_words, timeout_tx, audio_path, tx_model, api_key)
        chunks = chunk_words(words)
        sub_path = settings.SUBTITLE_DIR / f"{ts}.ass"
        write_ass(chunks, sub_path, font_size=font_size, y_margin=subtitle_y)

        video_path = settings.RENDERED_DIR / f"{ts}_final.mp4"
        duration = render_final(
            audio_path,
            sub_path,
            _pick_assets(assets),
            video_path,
            ts,
            resolution,
            preset=render_preset,
            crf=render_crf,
            fps=render_fps,
            max_threads=render_max_threads,
            timeout_sec=timeout_render,
        )

        if float(duration) > 70.0:
            raise RuntimeError(f"Generated reel exceeds hard limit (70s): {duration:.2f}s")

        job.status = "generated"
        job.script_text = script_text
        job.description_text = description_text
        job.voice_path = str(audio_path)
        job.subtitle_path = str(sub_path)
        job.video_path = str(video_path)
        job.manifest_path = str(manifest_path)
        job.duration_sec = float(duration)
        job.error_message = None
        job.processing_started_at = None
        db.commit()
        mark_topic_used(db, topic)
        log_event("INFO", "generation_success", f"job={job.id} page={page_id} custom_script=1", str(job.id))
        return job

    except Exception as e:
        job.status = "failed"
        job.error_message = str(e)
        job.processing_started_at = None
        db.commit()
        mark_topic_failed(db, topic)
        log_event("ERROR", "generation_failure", f"page={page_id} topic={topic.id} custom_script=1 err={e}", str(topic.id))
        raise


def run_batch_for_page(db: Session, batch: BatchRun) -> tuple[int, int, int]:
    profile = db.scalar(select(PageProfile).where(PageProfile.page_id == batch.page_id))
    if not profile:
        raise RuntimeError("Missing page profile")

    created_jobs: list[Job] = []
    failed = 0
    requested = max(1, profile.videos_per_day)

    for _ in range(requested):
        topic = pick_next_pending_topic(db)
        if not topic:
            break
        try:
            job = create_single_video(
                db,
                page_id=batch.page_id,
                topic=topic,
                script_style=profile.script_style,
                tone=profile.tone,
                target_duration_sec=profile.target_duration_sec,
                cta_enabled=profile.cta_enabled,
            )
            created_jobs.append(job)
        except Exception:
            failed += 1

    scheduled = 0
    if profile.auto_schedule and created_jobs:
        cfg = get_settings_map(db)
        tz_name = cfg.get("app_timezone") or settings.APP_TIMEZONE
        slots = _next_day_slots(datetime.utcnow(), profile.publish_slots, len(created_jobs), tz_name)
        for job, slot in zip(created_jobs, slots):
            already = db.scalar(select(PublishQueue).where(PublishQueue.job_id == job.id))
            if already:
                continue
            db.add(PublishQueue(job_id=job.id, page_id=batch.page_id, publish_at=slot, status="queued"))
            scheduled += 1
        db.commit()

    summary = f"Requested:{requested} Created:{len(created_jobs)} Failed:{failed} Scheduled:{scheduled}"
    notify(db, f"Page {profile.page.name} batch completed. {summary}")
    return requested, len(created_jobs), failed


def generate_reels(
    db: Session,
    count: int,
    page_ids: list[int],
    auto_schedule: bool,
    publish_at: datetime | None = None,
) -> int:
    if not page_ids:
        pages = db.scalars(select(PageProfile).where(PageProfile.active == True)).all()
        page_ids = [p.page_id for p in pages]
    if not page_ids:
        return 0

    created = 0
    for i in range(max(1, count)):
        page_id = page_ids[i % len(page_ids)]
        profile = db.scalar(select(PageProfile).where(PageProfile.page_id == page_id))
        topic = pick_next_pending_topic(db)
        if not topic:
            break
        job = create_single_video(
            db,
            page_id=page_id,
            topic=topic,
            script_style=(profile.script_style if profile else "engaging"),
            tone=(profile.tone if profile else "neutral"),
            target_duration_sec=(profile.target_duration_sec if profile else 35),
            cta_enabled=(profile.cta_enabled if profile else False),
        )
        if auto_schedule:
            when = publish_at or (datetime.utcnow() + timedelta(minutes=1))
            db.add(PublishQueue(job_id=job.id, page_id=page_id, publish_at=when, status="queued"))
            db.commit()
        created += 1
    return created


def manual_generate(
    db: Session,
    page_id: int,
    custom_topic_text: str | None,
    custom_script_text: str | None,
    custom_description_text: str | None,
    script_style: str | None,
    tone: str | None,
    duration_override: int | None,
) -> Job:
    profile = db.scalar(select(PageProfile).where(PageProfile.page_id == page_id))
    style = script_style or (profile.script_style if profile else "engaging")
    t = tone or (profile.tone if profile else "neutral")
    duration = duration_override or (profile.target_duration_sec if profile else 35)
    duration = max(10, min(int(duration), 70))

    if custom_script_text and custom_script_text.strip():
        script = custom_script_text.strip()
        if len(script.split()) < 8:
            raise RuntimeError("Custom script is too short. Please provide at least ~8 words.")

        if custom_topic_text and custom_topic_text.strip():
            txt = custom_topic_text.strip()
            topic = db.scalar(select(Topic).where(Topic.topic_text == txt))
            if not topic:
                topic = Topic(topic_text=txt, status="used", used_at=datetime.utcnow())
                db.add(topic)
                db.commit()
                db.refresh(topic)
        else:
            # Do not consume pending topic queue for manual custom-script generation.
            txt = f"manual-script-{datetime.utcnow().strftime('%Y%m%d-%H%M%S-%f')}"
            topic = Topic(topic_text=txt, status="used", used_at=datetime.utcnow())
            db.add(topic)
            db.commit()
            db.refresh(topic)

        desc = (custom_description_text or "").strip() or (custom_topic_text or "Manual custom script").strip()
        return create_single_video_from_script(db, page_id, topic, script, desc, duration)

    if custom_topic_text and custom_topic_text.strip():
        txt = custom_topic_text.strip()
        topic = db.scalar(select(Topic).where(Topic.topic_text == txt))
        if not topic:
            topic = Topic(topic_text=txt, status="pending")
            db.add(topic)
            db.commit()
            db.refresh(topic)
        elif topic.status != "pending":
            topic.status = "pending"
            db.commit()
    else:
        topic = pick_next_pending_topic(db)
        if not topic:
            raise RuntimeError("No pending topics")

    return create_single_video(db, page_id, topic, style, t, duration, profile.cta_enabled if profile else False)
