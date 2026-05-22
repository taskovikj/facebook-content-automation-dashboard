# Facebook Content Automation Dashboard

A local-first FastAPI dashboard for creating, scheduling, and publishing short-form Facebook content. It combines topic management, page profiles, OpenAI-assisted script/audio/caption generation, ffmpeg rendering, queue-based publishing, and a video-shorts helper into one self-hosted tool.

## Features

- Dashboard with content stats, scheduler state, recent jobs, and setup readiness checks.
- Facebook page manager with per-page tokens and optional per-page OpenAI keys.
- Topic queue for single or bulk topic entry, status changes, and reuse control.
- Stock video library with validated uploads and ffprobe duration detection.
- Automated reel generation from topics using OpenAI script, TTS, transcription, subtitles, and ffmpeg rendering.
- Daily automation profiles per page: videos per day, generation times, publish slots, tone, style, duration, CTA, and active state.
- Manual generation mode for custom topics, custom scripts, draft creation, publish-now, or scheduled publishing.
- Created videos library with preview, duplicate, delete, publish-now, and reschedule actions.
- Publish queue with retry, cancel, publish-now, and background polling.
- Credentials, settings, logs, and Telegram notification fallback.
- Video Shorts Generator for uploaded videos: auto captions, portrait render, optional logo overlay, preview, and download.
- JSON health endpoint at `/health` for deployment checks.

## Stack

- FastAPI, Uvicorn, Jinja2, plain CSS
- SQLite and SQLAlchemy
- APScheduler background jobs
- OpenAI API for script, TTS, and transcription
- Meta Graph API video publishing
- ffmpeg and ffprobe for video/audio processing

## Prerequisites

- Python 3.11 or newer
- Git
- ffmpeg and ffprobe available on `PATH`
- An OpenAI API key for generation and transcription
- A Facebook page access token with the permissions required by your Meta app and publishing flow

Check ffmpeg:

```powershell
ffmpeg -version
ffprobe -version
```

## Install on Windows

Use PowerShell from the folder where you want the project:

```powershell
git clone https://github.com/taskovikj/facebook-content-automation-dashboard.git
cd facebook-content-automation-dashboard

python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt

Copy-Item .env.example .env
notepad .env
python run.py
```

Open the UI:

```text
http://127.0.0.1:8080
```

For local-only use, keep `APP_HOST=127.0.0.1`. To test from another device on your LAN, set `APP_HOST=0.0.0.0` and allow the port in Windows Firewall.

## Install on a Remote Linux Host

Example layout using `/opt/fb-content-automation`:

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git ffmpeg

sudo mkdir -p /opt/fb-content-automation
sudo chown "$USER":"$USER" /opt/fb-content-automation
git clone https://github.com/taskovikj/facebook-content-automation-dashboard.git /opt/fb-content-automation
cd /opt/fb-content-automation

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt

cp .env.example .env
nano .env
python run.py
```

For remote access, set:

```dotenv
APP_ENV=production
APP_HOST=127.0.0.1
APP_PORT=8080
APP_TIMEZONE=UTC
```

Keep the app bound to `127.0.0.1` when using Nginx, Caddy, Cloudflare Tunnel, Tailscale, or another secure proxy in front of it.

### Optional systemd Service

Create `/etc/systemd/system/fb-content-automation.service`:

```ini
[Unit]
Description=Facebook Content Automation Dashboard
After=network.target

[Service]
WorkingDirectory=/opt/fb-content-automation
EnvironmentFile=/opt/fb-content-automation/.env
ExecStart=/opt/fb-content-automation/.venv/bin/python run.py
Restart=always
RestartSec=5
User=www-data
Group=www-data

[Install]
WantedBy=multi-user.target
```

Then run:

```bash
sudo chown -R www-data:www-data /opt/fb-content-automation
sudo systemctl daemon-reload
sudo systemctl enable --now fb-content-automation
sudo systemctl status fb-content-automation
```

## First-Run Checklist

1. Open `/health` and confirm required checks are `ok`.
2. Add at least one Facebook page in `Facebook Pages`.
3. Add an OpenAI key in `.env`, a page profile, or the page form.
4. Upload at least two stock clips in `Stock Videos`.
5. Add topics in `Topics`.
6. Configure each page in `Page Profiles` or `Generate`.
7. Run one draft from `Manual Generate` before enabling automation.
8. Preview the generated video in `Created Videos`.
9. Publish now or schedule through `Created Videos` or `Queue`.

## How Automation Works

1. APScheduler runs inside the app process.
2. Every minute, it checks active page profiles for configured generation times.
3. When a profile is due, it creates a batch run and locks that page so duplicate batches are not started.
4. Each batch consumes pending topics, generates scripts, creates voice audio, transcribes word timings, writes subtitles, renders videos, and stores a manifest.
5. If auto-schedule is enabled, generated videos are queued into the next-day publish slots.
6. The publish worker checks due queue items and posts them through the Meta Graph API.
7. Stale running jobs and batches are recovered automatically.

## Data Paths

- Database: `data/app.db`
- Stock clips: `data/stock_videos/`
- Rendered videos: `data/rendered/`
- Audio: `data/audio/`
- Subtitles: `data/subtitles/`
- Manifests: `data/manifests/`
- Uploads: `data/uploads/`
- Video Shorts uploads/outputs: `data/shorts_uploads/`, `data/shorts_outputs/`
- Logs: `data/logs/app.log`
- Temporary render files: `temp/`

## Development and Validation

Install development dependencies:

```powershell
pip install -r requirements-dev.txt
```

Run tests:

```powershell
python -m pytest -q
```

Run the app:

```powershell
python run.py
```

Useful checks before committing changes:

```powershell
python -m pytest -q
git status --short
git diff --stat
```

## Troubleshooting

- `ffmpeg` or `ffprobe` missing: install ffmpeg and confirm both commands work from the same terminal that runs the app.
- `OpenAI API key missing`: set `OPENAI_API_KEY` in `.env` or add a page-level key in the UI.
- `Need at least 2 active stock clips`: upload and activate at least two background clips.
- Facebook publish fails: test the page connection, confirm the token is a page token, and verify Meta app permissions.
- Remote page does not load: check the host binding, firewall, reverse proxy, and service logs.

## License

No license file is included. Add one only if you own the code and want to define reuse terms for the public repository.
