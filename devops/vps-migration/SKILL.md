---
name: vps-migration
provenance: agent-created
description: Full VPS migration playbook — backup to MacBook over Tailscale, destroy, rebuild from scratch. Covers Hermes Agent, kb-agent, MinIO, Firecrawl, Docker, systemd units, cron scripts.
---

Complete VPS migration: backup a running VPS to a MacBook over Tailscale, destroy it,
provision a new one, and rebuild everything from scratch.

## Trigger

Use when upgrading a VPS that will be erased (no overlap window).
Not for in-place upgrades or migrations with both VPSes running simultaneously.

## Current environment (Oct 2026)

Verified against the live VPS before the last refresh:

- Hermes v0.21.6, install `/usr/local/lib/hermes-agent/`, git method, fork `Seven74AI/hermes-agent`
- Tailscale hostname `vmi3304846` → MagicDNS `vmi3304846.tail5c02a1.ts.net`
- MinIO `RELEASE.2025-09-07T16-13-09Z`, data `/data/minio/` = **15 GB** (was 7 GB in May)
- kb-agent (custom Flask agent) at `/root/kb-agent/`, systemd `kb-agent.service`, dashboard `:5000`
- Firecrawl config `web.backend=firecrawl` — **RUNNING** (re-verified Nov 2026: firecrawl-api + rabbitmq + postgres + redis + playwright-service + flaresolverr all Up). Rebuild during migration, do not skip.
- Docker engine active with running containers (Firecrawl deployed)
- 23 cron jobs, 8 profiles (coder, edgee-planner, hermes-devops, planner, researcher, researcher-videos, reviewer, twitter-coder)
- Dashboard: `hermes dashboard --host 0.0.0.0 --port 9119 --no-open --skip-build` (no `--insecure`; v0.21.6 needs basic_auth for non-loopback)
- Root disk 96 GB, 89 GB used (**93% full, 7.6 GB free**) — staging on `/tmp` will NOT fit a 15 GB MinIO tarball. See disk-space caveat.

## Two scripts

| Phase | Where | Script |
|-------|-------|--------|
| Backup | Old VPS | `scripts/backup-to-macbook.sh <macbook-tailscale-ip> <macbook-username>` |
| Restore | New VPS | `scripts/setup-new-vps.sh <macbook-tailscale-ip> <macbook-username> [tailscale-hostname]` |

Username is **required** — use the macOS short name from `/Users/` (e.g. `marvinlamart`). SSH on macOS does not accept `root`.

## What gets backed up

The backup script creates 4 compressed archives locally on `/tmp/`, then scp's them to the MacBook. This is much faster than rsync'ing thousands of individual files (especially MinIO with 500+ video files).

| Archive | Contents | Typical size |
|---------|----------|-------------|
| `minio.tar.gz` | `/data/minio/` (all buckets + `.minio.sys` metadata) | ~15 GB |
| `docker-volumes.tar.gz` | `/var/lib/docker/volumes/` (Firecrawl + Edgee Lab) | ~100 MB |
| `configs.tar.gz` | Systemd units, `/etc/default/minio`, Firecrawl compose+.env, Edgee Lab, cron scripts, root dotfiles, **kb-agent** | ~few MB |
| `hermes-final-backup.zip` | Full `hermes backup` output | ~2 GB |

Total: ~17 GB. MacBook needs >17 GB free space.

## 🔴 Disk-space caveat (Oct 2026)

Root disk is 93% full (7.6 GB free) at migration time. The MinIO tarball alone is ~15 GB and staging happens on `/tmp` (same filesystem). **Backup WILL fail with ENOSPC** unless space is freed first.

Before running the backup:
1. `df -h /` — confirm free space
2. Free space: shrink `state.db` (`hermes sessions optimize` / `prune`), purge `/tmp` backup zips + stale `state-snapshots/` (see `hermes-backup` + `disk-cleanup` skills)
3. Target: **>17 GB free** before starting the MinIO tarball

## What needs REINSTALLING (not copying)

These do NOT survive a file copy — they must be reinstalled:

| Layer | Why not copy |
|-------|-------------|
| Hermes venv | Python paths, compiled extensions are host-specific |
| kb-agent deps | Installed into the Hermes venv, same reason |
| Docker engine | System-level daemon, not portable |
| MinIO binary | Can be copied (static binary), but easier to wget |
| Firecrawl repo | Uses `build:` in compose — needs full clone + rebuild |
| Node.js | System package, not portable |
| Tailscale | System service, needs fresh auth |

## Installation sequence on new VPS

Dependency order: later phases depend on earlier ones being up.

1. **Tailscale** — access first, reuse same hostname (remove old node from admin console first)
2. **Docker** — needed by Firecrawl, Edgee
3. **Firecrawl** — clone repo, restore compose + .env, `docker compose build` + `up -d`. Firecrawl is RUNNING on the old VPS and is the active web backend (`web.backend=firecrawl`) — rebuild it (clone repo + restore compose/.env + `docker compose build`), do not skip.
4. **MinIO** — install binary, restore data, start service
5. **Edgee Lab** — restore config, build (optional, not needed for Hermes)
6. **Hermes** — clone fork `Seven74AI/hermes-agent`, venv, `pip install -e .`, `hermes import` backup zip
7. **kb-agent** — restore `/root/kb-agent/`, install its deps into the Hermes venv (`flask`, `httpx`, `pyyaml`, `python-dotenv`), install `kb-agent.service`, start AFTER Hermes (its `EnvironmentFile=/root/.hermes/.env` comes from the Hermes install)
8. **Systemd** — install unit files, enable, start: gateway FIRST, then dashboard, then kb-agent

Why gateway before dashboard: the dashboard depends on the gateway being up. kb-agent depends on `~/.hermes/.env` (restored by `hermes import`), so it starts last.

## Tailscale hostname

Reuse the same hostname to keep all Obsidian MinIO links working:

1. Tailscale admin console → Machines → find old node → ... → Remove
2. On new VPS: `tailscale up --hostname=vmi3304846`
3. MagicDNS updates — `vmi3304846.tail5c02a1.ts.net` resolves to new VPS

## Troubleshooting

### Backup script fails: "Cannot reach MacBook via Tailscale"

1. **Check your own Tailscale first**: `tailscale status` — if the VPS shows `offline`, the backup script cannot initiate ANY Tailscale connection. Fix: `tailscale up --accept-routes`, wait 30s, retry.

2. **Check MacBook Tailscale**: `tailscale status | grep macbook` — must show `active`. If `offline`, wake the MacBook or re-auth Tailscale on it.

3. **Wrong IP**: the script needs the MacBook's **Tailscale IPv4** address (e.g. `100.112.19.124`). IPv6 addresses require bracket escaping in SSH/rsync and may not work. Find the correct IPv4: `tailscale status | grep macbook | awk '{print $1}'`.

4. **Node already deleted from admin console**: If you removed the VPS from the Tailscale admin console before running the backup, the VPS loses its identity. Run `tailscale up --accept-routes` to re-auth (gets a temp hostname like `vmi3304846-1`). The backup will work. After the backup, you can reclaim `vmi3304846` on the new VPS:

```bash
# On old VPS (after accidentally deleting node)
tailscale up --accept-routes   # gets temp name, backup works again
./backup-to-macbook.sh <macbook-ip>   # succeeds

# Then destroy old VPS
# On new VPS — old node already deleted, hostname is free
tailscale up --hostname=vmi3304846
```

See `references/tailscale-reconnection-recovery.md` for the full diagnosis and recovery trace from the May 2026 migration session.

## CRITICAL: Tailscale node lifecycle

**DO NOT remove the old VPS node from the Tailscale admin console until AFTER the backup is complete.**

Removing the node kills the VPS's Tailscale connection immediately. The backup script needs Tailscale to rsync to the MacBook. The correct sequence:

1. Run `backup-to-macbook.sh` → data is on MacBook
2. THEN remove old node from Tailscale admin console
3. THEN destroy old VPS
4. Then run `setup-new-vps.sh` on the new VPS (reuses hostname)

If you already deleted the node before backup: see Troubleshooting below.

## Pre-flight checklist

Before running `backup-to-macbook.sh`:
- [ ] **Do NOT delete the old Tailscale node yet** — wait until after backup (see CRITICAL below)
- [ ] **Free disk space**: `df -h /` shows >17 GB free (MinIO is 15 GB now — see disk-space caveat)
- [ ] **SSH key exists on VPS**: `ls ~/.ssh/id_*.pub` — if missing, generate one: `ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""`
- [ ] **SSH key on MacBook**: copy the VPS public key to the MacBook user's authorized_keys: on the MacBook, `echo "PASTE_KEY_HERE" >> ~/.ssh/authorized_keys`
- [ ] **MacBook username** — pass it as second argument (required, e.g. `./backup-to-macbook.sh 100.112.19.124 marvinlamart`)
- [ ] Verify own Tailscale is online: `tailscale status` — VPS must show `active`
- [ ] MacBook is online via Tailscale: `tailscale status | grep macbook` shows `active`
- [ ] MacBook has SSH enabled (System Settings → General → Sharing → Remote Login)
- [ ] MacBook has >20 GB free disk space (archives are created on VPS then scp'd, freeing temp space after transfer)
- [ ] `hermes backup -o /root/hermes-final-backup.zip` completed (~2 GB)
- [ ] Use the MacBook's **IPv4** Tailscale IP (e.g. `100.112.19.124`), not IPv6 — `tailscale status` shows it

Before running `setup-new-vps.sh`:
- [ ] Old VPS node removed from Tailscale admin console (only now — after backup is confirmed on MacBook)
- [ ] New VPS is provisioned (same OS, minimum 6c/12GB/100GB — root disk must hold 15 GB MinIO + 2 GB Hermes + Firecrawl images)
- [ ] SSH access to new VPS works (root or sudo user)
- [ ] MacBook is still online and reachable from new VPS via Tailscale
- [ ] **Decision made on Firecrawl** — rebuild it, or skip because web backend no longer needs it

## Post-migration verification

```bash
# Firecrawl (only if rebuilt)
curl http://localhost:3002/health

# MinIO (local + Tailscale)
curl http://localhost:9000/minio/health/live
curl http://vmi3304846.tail5c02a1.ts.net:9000/minio/health/live

# Hermes gateway
systemctl status hermes-gateway
journalctl -u hermes-gateway -n 20

# Dashboard
curl http://localhost:9119/

# kb-agent
systemctl status kb-agent
curl http://vmi3304846.tail5c02a1.ts.net:5000/

# Cron jobs (should show 23 jobs)
hermes cron list

# Obsidian vault
git clone git@github.com:Seven74AI/obsidian-vault.git ~/Documents/Obsidian\ Vault/

# Test scrape
curl -s http://localhost:3002/v1/scrape -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com"}' | head -c 200
```

## What's NOT covered by `hermes backup`

`hermes backup` only covers `~/.hermes/` (config, state.db, .env, auth, sessions, skills, profiles, cron). It does NOT cover:

| File | What it is | Backup method |
|------|-----------|---------------|
| `/root/.xurl` | Twitter/X OAuth token | `configs.tar.gz` → `root-config/` |
| `/root/.gitconfig` | Git credential helpers (gh CLI) | `configs.tar.gz` → `root-config/` |
| `/root/.config/gh/hosts.yml` | GitHub CLI auth token | `configs.tar.gz` → `root-config/` |
| `/root/.ssh/` | SSH keys (generated for MacBook access) | `configs.tar.gz` → `root-config/` |
| `/root/kb-agent/` | Custom KB agent (code + SQLite data) | `configs.tar.gz` → `kb-agent/` |
| `/etc/systemd/system/*.service` | Hermes + MinIO + kb-agent systemd units | `configs.tar.gz` → `system-config/` |
| `/etc/default/minio` | MinIO root credentials | `configs.tar.gz` → `system-config/` |
| `/opt/firecrawl/docker-compose.yaml` + `.env` | Firecrawl config | `configs.tar.gz` → `system-config/` |
| `/data/minio/` | All object storage data | `minio.tar.gz` |
| `/var/lib/docker/volumes/` | Firecrawl + Edgee Lab state | `docker-volumes.tar.gz` |

Root-level dotfiles (`.xurl`, `.gitconfig`, `.config/gh/`, `.ssh/`) are NOT in `~/.hermes/` and are NOT captured by `hermes backup`. They are bundled into `configs.tar.gz` under a `root-config/` subdirectory and restored to `/root/` on the new VPS.

## Pitfalls

- **DO NOT delete old Tailscale node before backup** — removing the node from the admin console kills the VPS's Tailscale connection immediately. Backup needs Tailscale to rsync to MacBook. Sequence: backup → delete node → destroy → provision new.
- **SSH key missing on VPS** — the backup script uses SSH to reach the MacBook. If `~/.ssh/id_*.pub` doesn't exist, generate one: `ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""`. Then copy the public key to the MacBook's `~/.ssh/authorized_keys`.
- **SSH defaults to root, macOS rejects it** — the script uses the current VPS user (`root`) for SSH. macOS does not allow root SSH login. Pass the MacBook username as second argument: `./backup-to-macbook.sh 100.112.19.124 sevenai`. On the MacBook, add the VPS key to that user's `~/.ssh/authorized_keys`.
- **venv is not portable** — don't rsync `/usr/local/lib/hermes-agent/venv/`. Recreate: `python3 -m venv venv && pip install -e .`
- **kb-agent deps go in the Hermes venv** — kb-agent runs via `/usr/local/lib/hermes-agent/venv/bin/python3`. Its `requirements.txt` (flask, httpx, pyyaml, python-dotenv) must be pip-installed into that venv after the Hermes install, not into a separate venv.
- **Firecrawl uses `build:` in compose** — needs the full repo clone, not just docker-compose.yml. `docker compose build` takes 5-10 minutes. Firecrawl is running on the old VPS — restore it; the gateway's web tools depend on it.
- **MinIO `.minio.sys/`** — internal metadata directory inside `/data/minio/`. Must be copied alongside bucket data.
- **Hermes gateway fails if Firecrawl is down** — config references `web.backend=firecrawl`. If you skip the Firecrawl rebuild, update the web backend config or the gateway's web tools will fail.
- **GITHUB_TOKEN in gateway env.conf** — `/etc/systemd/system/hermes-gateway.service.d/env.conf` contains it. If missing, gateway starts but GitHub tools fail.
- **Tailscale IP changes** — even with same hostname, the IP (100.x.y.z) is per-node. Avoid hardcoding IPs — use MagicDNS.
- **Docker volume IDs** — anonymous volumes have random names. After restoring `/var/lib/docker/volumes/`, do `docker compose down && docker compose up -d` to let containers find the restored volumes.
- **Edgee Lab Dockerfile** — uses `build:` and may fail with newer Docker versions. It's optional — skip if it fails.
- **Kanban workers interrupted** — any running or blocked tasks on kanban boards will be abruptly terminated when the VPS is destroyed. The gateway won't be running on the new VPS during the install phase, so workers can't self-heal. Check boards before shutdown: `hermes kanban boards` to see active counts, then `hermes kanban --board <slug> list --status running` for details. Tasks in `running` state will show as crashed on the new VPS — re-dispatch them manually or let the block watchdog handle it after the gateway is back up.

## Reference index

| Topic | File |
|-------|------|
| Server inventory (current) | `references/vps-inventory.md` |
| Tailscale node deletion recovery | `references/tailscale-reconnection-recovery.md` |
