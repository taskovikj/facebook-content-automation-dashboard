from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.models import BatchRun, Job, Page, PageProfile, PublishQueue
from app.services.credential_service import resolve_page_token
from app.services.facebook_service import publish_reel
from app.services.generate_service import run_batch_for_page
from app.services.logging_service import log_event
from app.services.notification_service import notify
from app.services.settings_service import get_settings_map
from app.services.topic_service import pending_count

scheduler: BackgroundScheduler | None = None


def _with_timeout(fn, timeout_sec: int, *args, **kwargs):
    with ThreadPoolExecutor(max_workers=1) as ex:
        fut = ex.submit(fn, *args, **kwargs)
        try:
            return fut.result(timeout=timeout_sec)
        except FuturesTimeoutError:
            raise TimeoutError(f"timeout after {timeout_sec}s")


def recover_stale_jobs() -> None:
    db = SessionLocal()
    try:
        cfg = get_settings_map(db)
        stale_minutes = max(5, int(cfg.get("recover_stale_minutes", "15")))
        cutoff = datetime.utcnow() - timedelta(minutes=stale_minutes)
        stuck_jobs = db.scalars(select(Job).where(Job.status == "running").where(Job.processing_started_at <= cutoff)).all()
        for j in stuck_jobs:
            j.status = "failed"
            j.error_message = "Recovered stale running job"
            j.processing_started_at = None

        stuck_batches = db.scalars(select(BatchRun).where(BatchRun.status == "running").where(BatchRun.started_at <= cutoff)).all()
        for b in stuck_batches:
            b.status = "failed"
            b.finished_at = datetime.utcnow()
            b.log_summary = "Recovered stale running batch"
            p = db.scalar(select(PageProfile).where(PageProfile.page_id == b.page_id))
            if p:
                p.lock_running = False
        db.commit()
    finally:
        db.close()


def enqueue_due_batches() -> None:
    db = SessionLocal()
    try:
        cfg = get_settings_map(db)
        tz_name = cfg.get("app_timezone") or settings.APP_TIMEZONE
        tz = ZoneInfo(tz_name)

        now_utc = datetime.utcnow().replace(tzinfo=timezone.utc)
        now_local = now_utc.astimezone(tz)
        hm_local = now_local.strftime("%H:%M")
        today_local = now_local.strftime("%Y-%m-%d")
        marker = f"{today_local}@{hm_local}"

        profiles = db.scalars(select(PageProfile).where(PageProfile.active == True)).all()
        for p in profiles:
            times = [t.strip() for t in (p.batch_time or "02:00").split(",") if t.strip()]
            if hm_local not in times:
                continue

            # keep compatibility with old single-date storage and new marker list
            marks = [x.strip() for x in (p.last_batch_date or "").split(",") if x.strip()]
            if today_local in marks and marker not in marks:
                marks = [m for m in marks if m != today_local]
            if marker in marks:
                continue

            running = db.scalar(select(BatchRun).where(BatchRun.page_id == p.page_id).where(BatchRun.status == "running"))
            queued = db.scalar(select(BatchRun).where(BatchRun.page_id == p.page_id).where(BatchRun.status == "queued"))
            if running or queued:
                continue

            db.add(BatchRun(page_id=p.page_id, requested_count=p.videos_per_day, status="queued"))
            marks.append(marker)
            p.last_batch_date = ",".join(marks[-60:])
            log_event("INFO", "batch_enqueued", f"page={p.page.name} count={p.videos_per_day} local={marker} tz={tz_name}", str(p.page_id))
        db.commit()
        log_event("INFO", "scheduler_tick_enqueue", f"batch enqueue tick tz={tz_name}")
    finally:
        db.close()


def process_batch_queue() -> None:
    db = SessionLocal()
    try:
        batch = db.scalar(select(BatchRun).where(BatchRun.status == "queued").order_by(BatchRun.started_at.asc()))
        if not batch:
            return
        profile = db.scalar(select(PageProfile).where(PageProfile.page_id == batch.page_id))
        if not profile or profile.lock_running:
            return
        profile.lock_running = True
        batch.status = "running"
        batch.started_at = datetime.utcnow()
        db.commit()

        notify(db, f"Batch started for {profile.page.name}, requested {batch.requested_count}")
        try:
            req, created, failed = run_batch_for_page(db, batch)
            batch.requested_count = req
            batch.created_count = created
            batch.failed_count = failed
            batch.status = "completed" if failed == 0 else "failed"
            batch.log_summary = f"created={created}, failed={failed}"
            batch.finished_at = datetime.utcnow()
        except Exception as e:
            batch.status = "failed"
            batch.log_summary = str(e)
            batch.finished_at = datetime.utcnow()
            notify(db, f"Batch failed for {profile.page.name}: {e}")
        finally:
            profile.lock_running = False
            db.commit()
    finally:
        db.close()


def publish_due_queue() -> None:
    db = SessionLocal()
    try:
        cfg = get_settings_map(db)
        timeout_publish = int(cfg.get("job_timeout_publish_sec", "180"))
        now = datetime.utcnow()
        due = db.scalars(
            select(PublishQueue)
            .where(PublishQueue.status == "queued")
            .where(PublishQueue.publish_at <= now)
            .order_by(PublishQueue.publish_at.asc())
            .limit(20)
        ).all()

        for q in due:
            q.status = "publishing"
            q.attempt_count += 1
            db.commit()
            try:
                token = resolve_page_token(db, q.page)
                res = _with_timeout(
                    publish_reel,
                    timeout_publish,
                    page_id=q.page.page_id,
                    page_token=token,
                    video_path=Path(q.job.video_path),
                    description=q.job.description_text,
                )
                q.status = "published"
                q.meta_post_id = res.get("meta_post_id")
                q.meta_video_id = res.get("meta_video_id")
                q.response_summary = res.get("response_summary")
                q.error_message = None
                notify(db, f"Publish success: {q.page.name}, queue #{q.id}")
                log_event("INFO", "publish_success", f"queue_id={q.id}", str(q.id))
            except Exception as e:
                q.status = "failed"
                q.error_message = str(e)
                notify(db, f"Publish failed: {q.page.name}, queue #{q.id}, {e}")
                log_event("ERROR", "publish_failure", f"queue_id={q.id} err={e}", str(q.id))
            db.commit()

        low = pending_count(db)
        threshold = int(cfg.get("low_topic_threshold", "12"))
        if low < threshold:
            notify(db, f"Low topics warning: remaining pending {low} (threshold {threshold})")
        log_event("INFO", "scheduler_tick_publish", f"checked={len(due)}")
    finally:
        db.close()


def start_scheduler() -> None:
    global scheduler
    if scheduler:
        return
    recover_stale_jobs()
    scheduler = BackgroundScheduler(timezone=settings.APP_TIMEZONE)
    scheduler.add_job(enqueue_due_batches, "interval", minutes=1, id="enqueue_batches")
    scheduler.add_job(process_batch_queue, "interval", seconds=20, id="process_batch_queue")
    scheduler.add_job(publish_due_queue, "interval", seconds=30, id="publish_queue")
    scheduler.add_job(recover_stale_jobs, "interval", minutes=2, id="recover_stale_jobs")
    scheduler.start()
    log_event("INFO", "scheduler_started", "Scheduler started")


def refresh_scheduler() -> None:
    # interval based in v2; keep method for compatibility
    log_event("INFO", "scheduler_refreshed", "Scheduler refreshed")


def stop_scheduler() -> None:
    global scheduler
    if scheduler:
        scheduler.shutdown(wait=False)
        scheduler = None


def next_run_times() -> dict[str, str]:
    if not scheduler:
        return {"generation": "-", "publish": "-"}
    g = scheduler.get_job("enqueue_batches")
    p = scheduler.get_job("publish_queue")
    return {
        "generation": str(g.next_run_time) if g and g.next_run_time else "-",
        "publish": str(p.next_run_time) if p and p.next_run_time else "-",
    }
