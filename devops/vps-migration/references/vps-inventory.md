# VPS Inventory — Oct 2026

Exact state of the live VPS (`vmi3304846`), captured during the Oct 2026 skill refresh. Supersedes the May 2026 snapshot. Re-verify before each migration — sizes and versions drift.

## Systemd units

### hermes-dashboard.service
- Path: `/etc/systemd/system/hermes-dashboard.service`
- Exec: `/usr/local/lib/hermes-agent/venv/bin/python3 /usr/local/lib/hermes-agent/venv/bin/hermes dashboard --host 0.0.0.0 --port 9119 --no-open --skip-build`
- Note: no `--insecure` flag (was present in May). v0.21.6 requires basic_auth for non-loopback access.
- User: root; Environment: HOME, USER, LOGNAME, PATH (venv + node_modules/.bin), VIRTUAL_ENV, HERMES_HOME=/root/.hermes

### hermes-gateway.service
- Path: `/etc/systemd/system/hermes-gateway.service`
- Exec: `/usr/local/lib/hermes-agent/venv/bin/python -m hermes_cli.main gateway run --replace`
- User: root; RestartForceExitStatus=75; TimeoutStopSec=210
- Override: `/etc/systemd/system/hermes-gateway.service.d/env.conf` contains `GITHUB_TOKEN=***`

### minio.service
- Path: `/etc/systemd/system/minio.service`
- Exec: `/usr/local/bin/minio server /data/minio --address ":9000" --console-address ":9001"`
- EnvironmentFile: `/etc/default/minio`; User: root

### kb-agent.service (NEW — did not exist in May 2026)
- Path: `/etc/systemd/system/kb-agent.service`
- Exec: `/usr/local/lib/hermes-agent/venv/bin/python3 /root/kb-agent/run.py`
- WorkingDirectory: `/root/kb-agent`
- EnvironmentFile: `/root/.hermes/.env` (comes from Hermes install)
- Restart: on-failure, RestartSteps=10, RestartMaxDelaySec=60

## Service credentials

### /etc/default/minio
- MINIO_ROOT_USER=kb-admin
- MINIO_ROOT_PASSWORD=<redacted — captured in backup>

## Docker services

- Docker engine: **active**, but **0 running containers** at capture time.
- Firecrawl: repo at `/opt/firecrawl/`, but NOT deployed (no containers, `:3002` health = 000). Config `web.backend=firecrawl` still set. **Decision point before rebuild.**
- Edgee Lab: `/root/edgee-lab/` (optional, not needed for Hermes).

### Firecrawl .env keys (values redacted)
- PORT, HOST, REDIS_URL, PLAYWRIGHT_MICROSERVICE_URL, USE_DB_AUTHENTICATION, BULL_AUTH_KEY

## kb-agent (custom KB agent)

- Path: `/root/kb-agent/` (5.9 MB total)
- Deps (requirements.txt): flask, httpx, pyyaml, python-dotenv — installed into the Hermes venv
- External tools it relies on (documented, not pip): yt-dlp, faster-whisper, pyannote-audio, ffmpeg, megadl, mc
- Data: `/root/kb-agent/data/` — agent.db + logs.db (SQLite)
- Dashboard: `http://vmi3304846.tail5c02a1.ts.net:5000/`

## Network

- Tailscale hostname: vmi3304846
- Tailscale IP: 100.122.244.70 (will change on new node)
- MagicDNS: `vmi3304846.tail5c02a1.ts.net`
- MinIO access: private, Tailscale-only, `:9000`

## Hermes

- Version: v0.21.6 (2026.9.24), upstream caed552d, local fork 818c13be (+35382 carried commits)
- Install path: `/usr/local/lib/hermes-agent/` (git method)
- Venv: `/usr/local/lib/hermes-agent/venv/`
- Home: `/root/.hermes/`
- Fork: `Seven74AI/hermes-agent`
- Profiles: coder, edgee-planner, hermes-devops, planner, researcher, researcher-videos, reviewer, twitter-coder (8)
- 23 cron jobs
- Web backend: firecrawl (search/extract), keyless fallback enabled

## Disk layout

| Mount | Total | Used | Free | What |
|-------|-------|------|------|------|
| / (sda1) | 96 GB | 89 GB | 7.6 GB (93%) | OS + everything |

| Path | Size | Contents |
|------|------|----------|
| /data/minio/ | **15 GB** | All MinIO buckets (was 7 GB in May) |
| /data/images/ | 4.2 MB | |
| /data/youtube-cookies.txt | 4 KB | |

**⚠️ Backup staging constraint**: 7.6 GB free is less than the 15 GB MinIO tarball. Free >17 GB before running `backup-to-macbook.sh`.

## Backup scripts

- `/root/.hermes/scripts/` — 35+ cron/helper scripts (watchdogs, kanban, backup). Captured in `configs.tar.gz` → `hermes-scripts/`.
