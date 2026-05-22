from __future__ import annotations

import json
from pathlib import Path

from openai import OpenAI

from app.config import settings


def _client(api_key: str | None = None) -> OpenAI:
    key = api_key or settings.OPENAI_API_KEY
    if not key:
        raise RuntimeError("OPENAI_API_KEY missing (.env or settings)")
    return OpenAI(api_key=key)


def generate_script(
    topic: str,
    model: str,
    temperature: float,
    script_style: str = "engaging",
    tone: str = "neutral",
    target_duration_sec: int = 35,
    cta_enabled: bool = False,
    api_key: str | None = None,
) -> dict:
    c = _client(api_key)
    prompt = (
        "Create a short-form reel voiceover script and caption. Return strict JSON with exactly: "
        "topic, script, description.\n"
        f"Style: {script_style}. Tone: {tone}. Target spoken duration: about {target_duration_sec} seconds.\n"
        "Creative goals: emotionally resonant, human, curiosity-driven, high retention.\n"
        "Script rules: 75-95 words, first sentence must be a sharp hook, keep momentum with short vivid lines, "
        "build tension then clear payoff/value, avoid robotic or generic phrasing, no emojis. "
        "Hard limit: script must be short enough for max 70 seconds narration.\n"
        "Description rules: 1-3 short lines, compelling but natural, optimized for shareability."
    )
    if cta_enabled:
        prompt += " Include a short CTA at the end."

    resp = c.chat.completions.create(
        model=model,
        temperature=temperature,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": "You are an expert short-form storyteller. You write emotionally engaging, high-retention scripts with strong hooks and clear payoff."},
            {"role": "user", "content": f"{prompt}\nTopic: {topic}"},
        ],
    )
    raw = resp.choices[0].message.content or "{}"
    data = json.loads(raw)
    return {
        "topic": data.get("topic", topic),
        "script": data.get("script", "").strip(),
        "description": data.get("description", "").strip(),
    }


def tts(script: str, out_path: Path, model: str, voice: str, fmt: str = "mp3", api_key: str | None = None) -> None:
    c = _client(api_key)
    with c.audio.speech.with_streaming_response.create(
        model=model,
        voice=voice,
        input=script,
        response_format=fmt,
    ) as response:
        response.stream_to_file(out_path)
