from __future__ import annotations

from pathlib import Path

import requests

GRAPH_BASE = "https://graph.facebook.com/v23.0"


def test_page_connection(page_id: str, token: str) -> tuple[bool, str]:
    r = requests.get(f"{GRAPH_BASE}/{page_id}", params={"access_token": token, "fields": "id,name"}, timeout=60)
    if r.ok:
        data = r.json()
        return True, f"OK page={data.get('name')} ({data.get('id')})"
    return False, f"{r.status_code} {r.text[:500]}"


def publish_reel(page_id: str, page_token: str, video_path: Path, description: str) -> dict:
    # Switched to the same proven flow used in shortform-lab:
    # POST /{page_id}/videos with multipart source upload.
    with video_path.open("rb") as f:
        r = requests.post(
            f"{GRAPH_BASE}/{page_id}/videos",
            files={"source": f},
            data={
                "description": description or ".",
                "published": "true",
                "access_token": page_token,
            },
            timeout=300,
        )
    r.raise_for_status()
    payload = r.json()
    vid = str(payload.get("id", ""))
    return {
        "meta_post_id": vid or None,
        "meta_video_id": vid or None,
        "response_summary": str({"id": payload.get("id")}),
    }
