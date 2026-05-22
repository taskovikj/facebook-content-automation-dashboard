from __future__ import annotations

import re
from pathlib import Path

from app.services.transcription_service import WordTiming


def _ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _esc(text: str) -> str:
    # Keep ASS line-break token \N intact (do not double-escape backslashes).
    # Escape only ASS control braces.
    return text.replace("{", r"\{").replace("}", r"\}")


def _format_caption_text(text: str, max_chars_per_line: int = 22, max_lines: int = 2) -> str:
    raw_words = text.split()
    if not raw_words:
        return text

    words: list[str] = []
    for w in raw_words:
        cleaned = w.strip("/|\\")
        cleaned = cleaned.strip("'\"“”‘’`´")
        cleaned = cleaned.replace("/", "").replace("\\", "")
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned in {"", "-"}:
            continue
        words.append(cleaned.upper())

    if not words:
        return ""

    lines: list[str] = []
    current = ""
    for w in words:
        candidate = f"{current} {w}".strip()
        if len(candidate) <= max_chars_per_line:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = w
            if len(lines) >= max_lines - 1:
                break
    if current and len(lines) < max_lines:
        lines.append(current)

    # ASS newline token so long captions stay inside frame safely
    out = "\\N".join(lines)
    # Guard against stray slash/backslash artifacts at the end.
    return out.rstrip("/\\ ")


def chunk_words(words: list[WordTiming]) -> list[tuple[float, float, str]]:
    chunks, buf = [], []

    def flush():
        nonlocal buf
        if not buf:
            return
        raw = " ".join(w.word for w in buf)
        chunks.append((buf[0].start, buf[-1].end, _format_caption_text(raw)))
        buf = []

    for i, w in enumerate(words):
        buf.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = (nxt.start - w.end) if nxt else 0.0
        ends_phrase = w.word.endswith((".", "!", "?", ",", ";", ":"))
        if len(buf) >= 3 or (len(buf) >= 2 and (gap > 0.40 or ends_phrase)):
            flush()
    flush()
    return chunks


def write_ass(chunks: list[tuple[float, float, str]], out_path: Path, font_size: int = 58, y_margin: int = 250) -> None:
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: MidCaption,Arial,{font_size},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,4,0,2,120,120,{y_margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for st, en, text in chunks:
        lines.append(f"Dialogue: 0,{_ass_time(st)},{_ass_time(en)},MidCaption,,0,0,0,,{_esc(text)}\n")
    out_path.write_text("".join(lines), encoding="utf-8")
