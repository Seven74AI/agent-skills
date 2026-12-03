---
name: hermes-backup
provenance: agent-created
description: "Use when backing up or restoring Hermes. Tigris S3, not git."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [backup, tigris, s3, mc, cron, restore]
    related_skills: [vps-migration, disk-cleanup]
---

# Hermes Backup (Tigris)

## When to Use

- "Back up / restore / check the Hermes backup", backup failure, or a VPS migration/rebuild that needs the backup location.

## Current system (Nov 2026)

Backups are stored on **Tigris** (S3-compatible) via the `mc` CLI — NOT in a git repo. The former git-backed repo (`Seven74AI/hermes-backup`) bloated to 16 GB of tarball history and burned the GitHub LFS quota monthly; both git backup repos (`hermes-backup`, `hermes-backups`) were deleted Nov 2026.

- **Script:** `~/.hermes/scripts/sanitized-backup-tigris.sh` — full `hermes backup` zip → strip `.env` + `auth.json` → repack tar.gz → `mc cp` to Tigris → rotate keep-2 (remote + local).
- **Cron:** job `8e700506d179` "Hermes Backup to Tigris", `no_agent=true`, daily `0 5 * * *`, `deliver=local`.
- **Remote location:** `tigris/hermes-seven-ai-storage/backups/` (bucket `hermes-seven-ai-storage` is dedicated; `kb-knowledge-base` is the KB media bucket — do not mix).
- **Tigris access:** `mc` alias `tigris` → `https://fly.storage.tigris.dev`, accessKey `tid_...` in `/root/.mc/config.json`.

## Secrets policy

Remote tarballs are SANITIZED — `.env` and `auth.json` are stripped before upload. Secrets never leave the host; the full local zip (`/tmp/hermes-backup-<date>.zip`, mode 600) keeps them for local restore only. A Tigris restore requires re-entering all tokens.

## Verify backups are running

```bash
# 1. Cron job exists and last_status is success (job 8e700506d179, no_agent, daily 05:00)
# 2. Remote objects present + fresh
mc ls tigris/hermes-seven-ai-storage/backups/
# 3. Local zips fresh
ls -lht /tmp/hermes-backup-*.zip
```

## Restore

```bash
mc cp tigris/hermes-seven-ai-storage/backups/<name>.tar.gz /tmp/
tar xzf /tmp/<name>.tar.gz -C /tmp/restore/
# config/, state.db/, cron/, sessions/ are inside — copy back into ~/.hermes/,
# then re-add .env + auth.json from the local full zip (NOT in the remote tarball).
```

## Pitfalls

- `hermes backup -o <zip>` can exit non-zero (files deleted mid-scan) yet still write the zip — gate on the artifact (`[ -s "$ZIP" ]`), not the exit code.
- Full backups are multi-GB (~3 GB: state.db ≈ 2.6 GB). The script's disk pre-flight refuses below 5% free.
- `mc ls` object format: `[date] SIZE CLASS NAME` — object name is the last whitespace field (`awk '{print $NF}'`).
- The GitHub LFS "100% storage" emails were from the old git backup + historical LFS objects; they stop once git is untouched. Purging stale LFS objects needs GitHub Support (no self-service).
- Do NOT wire an LLM agent to run the backup — it skips secret-stripping. Use `no_agent=true` + the script.
