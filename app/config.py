from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=False)


class Settings:
    APP_NAME = os.getenv("APP_NAME", "Facebook Content Automation Dashboard")
    APP_ENV = os.getenv("APP_ENV", "development")
    APP_HOST = os.getenv("APP_HOST", "127.0.0.1")
    APP_PORT = int(os.getenv("APP_PORT", "8080"))
    APP_TIMEZONE = os.getenv("APP_TIMEZONE", "UTC")
    SECRET_KEY = os.getenv("SECRET_KEY", "change-this-local-secret")
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

    DATA_DIR = BASE_DIR / "data"
    DB_PATH = DATA_DIR / "app.db"
    DB_URL = f"sqlite:///{DB_PATH}"

    STOCK_DIR = DATA_DIR / "stock_videos"
    RENDERED_DIR = DATA_DIR / "rendered"
    AUDIO_DIR = DATA_DIR / "audio"
    SUBTITLE_DIR = DATA_DIR / "subtitles"
    MANIFEST_DIR = DATA_DIR / "manifests"
    UPLOADS_DIR = DATA_DIR / "uploads"
    SHORTS_UPLOADS_DIR = DATA_DIR / "shorts_uploads"
    SHORTS_OUTPUTS_DIR = DATA_DIR / "shorts_outputs"
    SHORTS_CAPTIONS_DIR = DATA_DIR / "shorts_captions"
    SHORTS_AUDIO_DIR = DATA_DIR / "shorts_audio"
    LOG_DIR = DATA_DIR / "logs"
    TEMP_DIR = BASE_DIR / "temp"

    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")


settings = Settings()


DEFAULT_SETTINGS: dict[str, str] = {
    "app_host": settings.APP_HOST,
    "app_port": str(settings.APP_PORT),
    "app_timezone": settings.APP_TIMEZONE,
    "openai_script_model": "gpt-4o-mini",
    "openai_script_temperature": "0.7",
    "tts_model": "gpt-4o-mini-tts",
    "tts_voice": "alloy",
    "transcription_model": "whisper-1",
    "subtitle_font_size": "72",
    "subtitle_y": "820",
    "output_resolution": "1080x1920",
    "low_topic_threshold": "12",
    "generation_cron": "0 */6 * * *",
    "publish_poll_interval_seconds": "60",
    "default_generate_count": "1",
    "default_publish_times": "09:00,14:00,19:00",
    "default_script_style": "engaging",
    "default_tone": "neutral",
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "job_timeout_script_sec": "45",
    "job_timeout_tts_sec": "90",
    "job_timeout_transcribe_sec": "120",
    "job_timeout_render_sec": "420",
    "job_timeout_publish_sec": "180",
    "recover_stale_minutes": "15",
    "render_preset": "superfast",
    "render_crf": "25",
    "render_fps": "24",
    "render_max_threads": "2",
}


def ensure_dirs() -> None:
    for p in [
        settings.DATA_DIR,
        settings.STOCK_DIR,
        settings.RENDERED_DIR,
        settings.AUDIO_DIR,
        settings.SUBTITLE_DIR,
        settings.MANIFEST_DIR,
        settings.UPLOADS_DIR,
        settings.SHORTS_UPLOADS_DIR,
        settings.SHORTS_OUTPUTS_DIR,
        settings.SHORTS_CAPTIONS_DIR,
        settings.SHORTS_AUDIO_DIR,
        settings.LOG_DIR,
        settings.TEMP_DIR,
    ]:
        p.mkdir(parents=True, exist_ok=True)
