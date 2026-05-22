from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal, get_db
from app.models import VideoShort
from app.services.video_shorts_service import MAX_UPLOAD_SIZE_BYTES, VideoShortError, process_video_short, save_upload, validate_upload

router = APIRouter(tags=["video_shorts"])
api_router = APIRouter(prefix="/api/video-shorts", tags=["video_shorts_api"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _serialize(short: VideoShort) -> dict:
    return {
        "id": short.id,
        "status": short.status,
        "error_message": short.error_message,
        "source_filename": short.source_filename,
        "original_video_path": short.original_video_path,
        "processed_video_path": short.processed_video_path,
        "transcript_text": short.transcript_text,
        "captions_path": short.captions_path,
        "created_at": short.created_at.isoformat() if short.created_at else None,
        "updated_at": short.updated_at.isoformat() if short.updated_at else None,
        "original_preview_url": f"/file?path={short.original_video_path}" if short.original_video_path else None,
        "preview_url": f"/file?path={short.processed_video_path}" if short.processed_video_path else None,
        "download_url": f"/api/video-shorts/{short.id}/download" if short.processed_video_path else None,
    }


@router.get("/video-shorts", response_class=HTMLResponse)
def video_shorts_page(request: Request, db: Session = Depends(get_db)):
    rows = db.scalars(select(VideoShort).order_by(VideoShort.created_at.desc()).limit(20)).all()
    return templates.TemplateResponse(
        request=request,
        name="video_shorts.html",
        context={"request": request, "rows": rows, "max_upload_mb": MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)},
    )


@api_router.post("/upload")
async def upload_video_short(file: UploadFile = File(...), db: Session = Depends(get_db)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename")
    payload = await file.read()
    size = len(payload)
    try:
        validate_upload(file.filename, size)
    except VideoShortError as e:
        raise HTTPException(status_code=400, detail=str(e))

    from io import BytesIO

    out = save_upload(BytesIO(payload), file.filename)
    row = VideoShort(
        original_video_path=str(out),
        source_filename=file.filename,
        status="uploaded",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialize(row)


def _run_background(short_id: int) -> None:
    db = SessionLocal()
    try:
        process_video_short(db, short_id)
    finally:
        db.close()


@api_router.get("")
def list_video_shorts(db: Session = Depends(get_db)):
    rows = db.scalars(select(VideoShort).order_by(VideoShort.created_at.desc()).limit(200)).all()
    return [_serialize(r) for r in rows]


@api_router.post("/{short_id}/generate")
def generate_video_short(short_id: int, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    row = db.get(VideoShort, short_id)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    if row.status in {"transcribing", "generating captions", "rendering video"}:
        raise HTTPException(status_code=409, detail="Generation already in progress")

    row.status = "uploaded"
    row.error_message = None
    db.commit()

    background_tasks.add_task(_run_background, short_id)
    return {"ok": True, "id": short_id, "status": "uploaded"}


@api_router.get("/{short_id}")
def get_video_short(short_id: int, db: Session = Depends(get_db)):
    row = db.get(VideoShort, short_id)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    return _serialize(row)


@api_router.delete("/{short_id}")
def delete_video_short(short_id: int, db: Session = Depends(get_db)):
    row = db.get(VideoShort, short_id)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")

    for p in [row.original_video_path, row.processed_video_path, row.captions_path]:
        if p:
            fp = Path(p)
            try:
                if fp.exists() and fp.is_file():
                    fp.unlink()
            except Exception:
                pass

    db.delete(row)
    db.commit()
    return {"ok": True, "id": short_id}


@api_router.get("/{short_id}/download")
def download_video_short(short_id: int, db: Session = Depends(get_db)):
    row = db.get(VideoShort, short_id)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    if not row.processed_video_path:
        raise HTTPException(status_code=400, detail="Video not generated yet")

    p = Path(row.processed_video_path)
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail="Generated file missing")
    return FileResponse(p, media_type="video/mp4", filename=f"video_short_{short_id}.mp4")
