from __future__ import annotations

import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from app.config import settings

if os.name == "nt":
    import msvcrt
else:
    import fcntl


def ffprobe_duration(path: Path, timeout_sec: int = 20) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True,
        text=True,
        check=True,
        timeout=timeout_sec,
    )
    return float(r.stdout.strip())


def _run(cmd: list[str], timeout_sec: int):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Command timed out after {timeout_sec}s: {' '.join(cmd[:4])}...")
    if r.returncode != 0:
        raise RuntimeError(r.stderr)


def _ffmpeg_filter_path(path: Path) -> str:
    value = path.resolve().as_posix()
    return value.replace(":", r"\:").replace("'", r"\'")


@contextmanager
def _render_lock(lock_path: Path, wait_timeout_sec: int = 1800):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = lock_path.open("a+b")
    if fh.tell() == 0:
        fh.write(b"0")
        fh.flush()
    start = time.time()
    locked = False
    try:
        while True:
            try:
                fh.seek(0)
                if os.name == "nt":
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except (BlockingIOError, OSError):
                if time.time() - start > wait_timeout_sec:
                    raise RuntimeError("Render queue wait timeout")
                time.sleep(0.5)
        yield
    finally:
        if locked:
            try:
                fh.seek(0)
                if os.name == "nt":
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
        fh.close()


def render_final(
    audio: Path,
    ass: Path,
    clips: list[Path],
    out_video: Path,
    ts: str,
    resolution: str = "1080x1920",
    preset: str = "superfast",
    crf: int = 25,
    fps: int = 24,
    max_threads: int = 2,
    timeout_sec: int = 420,
) -> float:
    if not clips:
        raise RuntimeError("No stock clips available")

    w, h = resolution.lower().split("x")
    width, height = int(w), int(h)

    lock_file = settings.TEMP_DIR / "render.lock"
    with _render_lock(lock_file):
        norm_clips: list[Path] = []
        total = 0.0
        for i, clip in enumerate(clips):
            d = ffprobe_duration(clip)
            if d <= 0:
                continue
            n = settings.TEMP_DIR / f"{ts}_norm_{i}.mp4"
            _run([
                "ffmpeg", "-y", "-threads", str(max_threads), "-i", str(clip),
                "-vf", f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},fps={fps},format=yuv420p",
                "-an", "-c:v", "libx264", "-preset", preset, "-crf", str(crf), str(n),
            ], timeout_sec=max(60, timeout_sec))
            norm_clips.append(n)
            total += d

        if not norm_clips:
            raise RuntimeError("All stock clips failed probing")

        audio_dur = ffprobe_duration(audio)
        repeats = max(1, int(audio_dur // max(total, 0.1)) + 1)

        concat_list = settings.TEMP_DIR / f"{ts}_concat.txt"
        with concat_list.open("w", encoding="utf-8") as f:
            for _ in range(repeats):
                for n in norm_clips:
                    f.write(f"file '{n.resolve().as_posix()}'\n")

        visual = settings.TEMP_DIR / f"{ts}_visual.mp4"
        _run(["ffmpeg", "-y", "-threads", str(max_threads), "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(visual)], timeout_sec=max(60, timeout_sec))

        _run([
            "ffmpeg", "-y", "-threads", str(max_threads), "-i", str(visual), "-i", str(audio), "-vf", f"ass='{_ffmpeg_filter_path(ass)}'",
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-shortest", "-t", f"{audio_dur:.3f}", str(out_video),
        ], timeout_sec=max(60, timeout_sec))

        for p in [*norm_clips, concat_list, visual]:
            if p.exists():
                p.unlink()

        return audio_dur
