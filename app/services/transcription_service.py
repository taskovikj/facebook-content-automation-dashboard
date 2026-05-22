from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from openai import OpenAI

from app.config import settings


@dataclass
class WordTiming:
    word: str
    start: float
    end: float


def transcribe_words(audio_path: Path, model: str = "whisper-1", api_key: str | None = None) -> list[WordTiming]:
    key = api_key or settings.OPENAI_API_KEY
    if not key:
        raise RuntimeError("OpenAI API key missing for transcription")
    c = OpenAI(api_key=key)
    with audio_path.open("rb") as f:
        tx = c.audio.transcriptions.create(
            model=model,
            file=f,
            response_format="verbose_json",
            timestamp_granularities=["word"],
        )

    words_raw = getattr(tx, "words", None)
    if words_raw is None and isinstance(tx, dict):
        words_raw = tx.get("words", [])

    out: list[WordTiming] = []
    for w in words_raw or []:
        word = (getattr(w, "word", None) if not isinstance(w, dict) else w.get("word")) or ""
        start = (getattr(w, "start", None) if not isinstance(w, dict) else w.get("start"))
        end = (getattr(w, "end", None) if not isinstance(w, dict) else w.get("end"))
        if word and start is not None and end is not None:
            out.append(WordTiming(word=word.strip(), start=float(start), end=float(end)))

    if not out:
        raise RuntimeError("No word timestamps returned from transcription")
    return out
