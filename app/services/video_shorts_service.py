from __future__ import annotations

import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import BASE_DIR, settings
from app.models import VideoShort
from app.services.subtitle_service import chunk_words, write_ass
from app.services.transcription_service import transcribe_words

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".webm"}
MAX_UPLOAD_SIZE_BYTES = 300 * 1024 * 1024
LOGO_CANDIDATES = [
    settings.DATA_DIR / "logo.png",
    settings.UPLOADS_DIR / "logo.png",
    BASE_DIR / "assets" / "logo.png",
]


class VideoShortError(RuntimeError):
    pass


def _run(cmd: list[str], timeout_sec: int = 600) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    if r.returncode != 0:
        raise VideoShortError(r.stderr.strip() or "ffmpeg command failed")


def _ffprobe_json(video_path: Path) -> dict:
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-print_format",
            "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if r.returncode != 0:
        raise VideoShortError("Unable to read uploaded video metadata")
    import json

    return json.loads(r.stdout or "{}")


def validate_upload(filename: str, size_bytes: int) -> None:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise VideoShortError("Unsupported file type. Allowed: mp4, mov, webm")
    if size_bytes <= 0:
        raise VideoShortError("Empty file")
    if size_bytes > MAX_UPLOAD_SIZE_BYTES:
        raise VideoShortError("File too large (max 300MB)")


def save_upload(file_obj, filename: str) -> Path:
    ext = Path(filename).suffix.lower()
    ts = datetime.utcnow().strftime('%Y%m%d_%H%M%S_%f')
    out = settings.SHORTS_UPLOADS_DIR / f"{ts}{ext}"
    with out.open("wb") as f:
        shutil.copyfileobj(file_obj, f)
    return out


def _extract_audio_for_transcription(video_path: Path, out_audio: Path) -> bool:
    meta = _ffprobe_json(video_path)
    streams = meta.get("streams", [])
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    if not has_audio:
        return False
    _run([
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "mp3",
        str(out_audio),
    ], timeout_sec=180)
    return True


def _safe_text(s: str) -> str:
    s = s.replace("\\n", " ").replace("\n", " ").replace("/n", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _build_transcript(words) -> str:
    return _safe_text(" ".join(w.word for w in words))


def _resolve_logo_path() -> Path | None:
    for p in LOGO_CANDIDATES:
        if p.exists() and p.is_file():
            return p
    return None


def _ffmpeg_filter_path(path: Path) -> str:
    value = path.resolve().as_posix()
    return value.replace(":", r"\:").replace("'", r"\'")


def process_video_short(db: Session, short_id: int) -> None:
    short = db.get(VideoShort, short_id)
    if not short:
        return

    src = Path(short.original_video_path)
    if not src.exists():
        short.status = "failed"
        short.error_message = "Uploaded source file not found"
        db.commit()
        return

    logo_path = _resolve_logo_path()

    ts = datetime.utcnow().strftime('%Y%m%d_%H%M%S_%f')
    audio_path = settings.SHORTS_AUDIO_DIR / f"{ts}_transcribe.mp3"
    captions_path = settings.SHORTS_CAPTIONS_DIR / f"{ts}.ass"
    output_path = settings.SHORTS_OUTPUTS_DIR / f"{ts}_short.mp4"

    try:
        short.status = "transcribing"
        short.error_message = None
        db.commit()

        has_audio = _extract_audio_for_transcription(src, audio_path)
        if not has_audio:
            raise VideoShortError("Uploaded video has no audio track, cannot auto-generate captions")

        words = transcribe_words(audio_path)
        transcript_text = _build_transcript(words)

        short.status = "generating captions"
        short.transcript_text = transcript_text
        db.commit()

        chunks = chunk_words(words)
        write_ass(chunks, captions_path, font_size=74, y_margin=760)

        short.status = "rendering video"
        short.captions_path = str(captions_path)
        db.commit()

        vf = (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,"
            "hue=s=0,"
            f"subtitles='{_ffmpeg_filter_path(captions_path)}',"
            "format=yuv420p"
        )
        # Place logo just under caption block (caption baseline is around lower-middle).
        overlay = "overlay=x=(main_w-overlay_w)/2:y=1180"
        # keep logo modest for 1080x1920 outputs
        logo_scale = "scale='min(220,iw)':-1"

        if logo_path is not None:
            _run([
                "ffmpeg",
                "-y",
                "-threads",
                "1",
                "-i",
                str(src),
                "-i",
                str(logo_path),
                "-filter_complex",
                f"[0:v]{vf}[v0];[1:v]{logo_scale}[lg];[v0][lg]{overlay}[vout]",
                "-map",
                "[vout]",
                "-map",
                "0:a?",
                "-c:v",
                "libx264",
                "-preset",
                "superfast",
                "-crf",
                "25",
                "-r",
                "24",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-movflags",
                "+faststart",
                str(output_path),
            ], timeout_sec=1200)
        else:
            _run([
                "ffmpeg",
                "-y",
                "-threads",
                "1",
                "-i",
                str(src),
                "-vf",
                vf,
                "-map",
                "0:v:0",
                "-map",
                "0:a?",
                "-c:v",
                "libx264",
                "-preset",
                "superfast",
                "-crf",
                "25",
                "-r",
                "24",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-movflags",
                "+faststart",
                str(output_path),
            ], timeout_sec=1200)

        short.processed_video_path = str(output_path)
        short.status = "completed"
        short.error_message = None
        db.commit()

    except Exception as e:
        short.status = "failed"
        short.error_message = str(e)
        db.commit()
        raise
    finally:
        if audio_path.exists():
            audio_path.unlink()
