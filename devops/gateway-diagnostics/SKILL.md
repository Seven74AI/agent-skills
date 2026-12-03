---
name: gateway-diagnostics
provenance: agent-created
description: Diagnose Hermes gateway issues — unresponsive platforms, message delivery failures, connection drops, and health checks.
platforms: [linux]
---

# Gateway Diagnostics

Use this skill when a messaging platform (Telegram, Discord) seems unresponsive, messages aren't being delivered, or the gateway reports connection errors.

## Quick health check

1. Gateway process status:
   ```bash
   systemctl status hermes-gateway
   hermes gateway status
   ```
2. Dashboard API (platform states):
   ```bash
   curl -s http://localhost:9119/api/status | python3 -m json.tool
   ```
   Key fields: `gateway_platforms.<platform>.state` (should be `connected`),
   `gateway_platforms.<platform>.error_message`, `active_sessions`.

3. Memory/swap pressure:
   ```bash
   systemctl show hermes-gateway | grep -E "Memory(Swap)?(Current|Peak)"
   ```
   High swap usage (>500M) with elevated peak indicates OOM pressure.
   Peak >5GB with current ~800MB is normal for long-running sessions.

## Platform-specific diagnostics

### Telegram "not responding"

The most common cause is **Telegram flood control** — the gateway hits rate limits and messages queue up.

1. Check for flood control in logs:
   ```bash
   journalctl -u hermes-gateway --since "4 hours ago" --no-pager | grep -i telegram
   ```
   Look for: `WARNING gateway.platforms.telegram: [Telegram] Telegram flood control, waiting X.Xs`
   See `references/telegram-flood-control-example.md` for a real-world example.

2. If no Telegram activity in logs for hours but the user sent messages recently,
   messages aren't reaching the gateway. Check webhook health:

   ```bash
   # Get webhook info from Telegram API
   TG_TOKEN=$(grep -oP 'TELEGRAM_BOT_TOKEN=\K\S+' /root/.hermes/.env | head -1)
   curl -s "https://api.telegram.org/bot$TG_TOKEN/getWebhookInfo" | python3 -m json.tool
   ```
   Verify: `pending_update_count`, `last_error_date`, `url` fields.
   If the webhook URL doesn't match the server's current address, it needs updating.

3. If flood control is recent (<2h), messages are likely queued and will deliver
   once the rate limit window clears. No action needed.

4. The gateway does **not** expose queue depth via the dashboard API currently.
   Absence of Telegram log lines after flood control means either (a) no new
   messages arrived or (b) webhook isn't delivering them. Test with a direct
   send to confirm.

### Discord "not responding"

1. Check for connection errors:
   ```bash
   journalctl -u hermes-gateway --since "1 hour ago" --no-pager | grep -i discord
   ```
   Look for: `disconnect`, `reconnect`, `heartbeat`, `session invalid`.

2. Discord reconnects are normally automatic. If `state` shows something other
   than `connected` in the dashboard API, restart the gateway:
   ```bash
   systemctl restart hermes-gateway
   ```

## Restart gateway

The gateway blocks self-restart from inside its own process: running
`systemctl restart hermes-gateway` (or `hermes gateway restart`) through the
agent's terminal returns "Blocked: cannot restart or stop the gateway from
inside the gateway process" — SIGTERM would propagate to the command's own
child and kill it mid-run. To restart, run `hermes gateway restart` from a
separate shell (SSH) outside the running gateway.

Restart clears message queues. Only do this when a platform is confirmed
disconnected (not just flood-controlled), as queued messages will be lost.

## Restart-safe cron worker failures (status -15)

When a cron job reports `failed: Restart-safe cron worker exited with status -15`
(or `restart-safe systemd scope could not be created: the user D-Bus session at
/run/user/<uid>/bus disappeared`), the job's script did **not** fail — the worker
process wrapping it was SIGTERM'd before it could write a durable terminal state.

Root cause: on a systemd **system**-service install, restart-safe cron isolation
wraps each job in `systemd-run --user --scope` (its own cgroup, so an OOM worker
can't take down the gateway, and it survives gateway restarts). That requires a
persistent user D-Bus session at `/run/user/<uid>/bus`, i.e. lingering. Without
it, cron children run as plain subprocesses and get killed whenever the gateway
restarts or the user session vanishes.

Fix (no gateway restart needed):
```bash
sudo loginctl enable-linger <gateway-user>   # e.g. root; sets Linger=yes
sudo systemctl start user@<uid>.service       # auto-started by enable-linger; creates /run/user/<uid>/bus
```

The gateway probes scope availability and caches the verdict for a 60s TTL; it
re-probes and self-heals once linger is enabled (the code explicitly handles
"linger enabled after the gateway started"). So do NOT restart the gateway to
apply this — the warning's "restart the gateway" is generic advice, and the
self-kill guard blocks an in-process restart anyway. Verify with the same probe
the gateway runs:
```bash
export XDG_RUNTIME_DIR=/run/user/$(id -u) DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus
systemd-run --user --scope --quiet --collect --unit hermes-verify-scope --property MemoryAccounting=yes -- /bin/sh -c 'exit 0'; echo "rc=$?"
```
rc=0 means scope isolation works.

## OOM Diagnosis (when gateway restarts unexpectedly)

When the gateway restarts without an explicit command, suspect OOM:

```bash
# 1. Confirm OOM kills in dmesg
dmesg -T | grep -i "oom.*killed" | tail -5

# 2. Check gateway memory at time of crash
journalctl -u hermes-gateway --since "2 hours ago" --no-pager | \
  grep "memory peak\|swap peak" | tail -3

# 3. Count concurrent workers (each spawns vitest + playwright + chrome-headless)
systemctl status hermes-gateway --no-pager | grep "hermes.*kanban.*chat" | wc -l
```

**Common OOM root causes:**

1. **kanban coder workers**: dispatch spawns too many coder workers simultaneously (e.g., 15 coders after a large audit decomposition). Each runs vitest, playwright, chrome-headless, npm, esbuild — 200-800MB each. Quick fix: reduce `delegation.max_concurrent_children` on the coder profile.

2. **marker-pdf OCR (marker_single)**: a single scanned PDF book processed by marker-pdf can consume 10+ GB RSS and OOM-kill the gateway. Diagnosis: `dmesg -T | grep oom-kill` shows `task=marker_single` with `anon-rss:10000000+ kB`. The gateway logs show `Failed with result 'oom-kill'` and `Memory peak: 10.6G`. Mitigation: ensure OCR book tickets are chained with `--parent` so they run solo — see `book-extraction` skill. Real case 2026-06-14: 626-page scanned Fomenko PDF → marker_single 10.5 GB RSS → OOM killed gateway at 14h uptime, then again 7 min after restart on same task.

See `references/oom-diagnosis-example.md` for a real-world case (2026-05-31).

## Unexpected restart NOT caused by OOM — glibc upgrade / needrestart

A gateway can restart "by itself" with no OOM in dmesg and no manual command. A
common cause: Ubuntu's daily `unattended-upgrades` upgrades `libc6` (glibc), and
running processes keep the old copy in memory, so `needrestart` (auto mode)
restarts EVERY service linked against it — ssh, cron, containerd, the gateway,
everything. Signature:

```bash
# gateway got SIGTERM from systemd (not a crash):
journalctl -u hermes-gateway --since "2 hours ago" | grep -E "Shutdown context"
# Shutdown context: signal=SIGTERM under_systemd=yes parent_pid=1 parent_name=systemd

# mass restart cascade, not a reboot:
journalctl --since "2 hours ago" | grep -E "Reexecuting|Stopping hermes-gateway|apt-daily"
# systemd[1]: Reexecuting requested from client ... (unit apt-daily-upgrade.service)

# what actually changed:
grep -E "upgrade libc6" /var/log/dpkg.log
cat /var/run/reboot-required   # kernel/libc installed, reboot pending
```

Key tells: `Reexecuting requested from ... (unit apt-daily-upgrade.service)`
followed by a wall of `Stopping <service>` lines is a mass service restart
cascade — confirm it was NOT a reboot with `uptime -s` (boot time unchanged).
The user-facing "Hermes is shutting down" message is the gateway's graceful
SIGTERM broadcast to active sessions, not a crash.

`Automatic-Reboot` is commented out by default
(`//Unattended-Upgrade::Automatic-Reboot "false"`), so the new kernel only loads
on a MANUAL reboot — no auto-reboot is ever scheduled. The next glibc/kernel
update will restart the gateway again the same way; pin the upgrade to a
maintenance window if that downtime is unwanted.

## Before a manual reboot (pending kernel) — audit what won't auto-start

A pending `linux-image` in `/var/run/reboot-required` only loads on manual reboot.
Before rebooting, audit what is running now but will NOT come back on its own:

```bash
# running-but-not-enabled systemd services (won't auto-start):
for u in $(systemctl list-units --type=service --state=running --no-legend --no-pager | awk '{print $1}'); do
  en=$(systemctl is-enabled "$u" 2>/dev/null); [ "$en" != "enabled" ] && echo "$u -> $en"
done
# ssh.service "disabled" is NORMAL on socket-activated Ubuntu — confirm ssh.socket is enabled instead.

# docker containers that won't survive (restart policy != always/unless-stopped):
docker ps --format '{{.Names}}' | while read c; do
  echo "$c -> $(docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$c")"
done
# restart:no containers need a manual `docker compose up -d` after the box comes back.
```

## Kanban Crash-Loop (repeated_crashes + protocol violation)

When `hermes kanban diagnostics` shows `repeated_crashes` counts in the hundreds
with "protocol violation: worker exited cleanly (rc=0) without calling
kanban_complete or kanban_block", it's a **race condition** between the dispatcher
and the worker:

1. Worker does the work, calls `kanban_complete`
2. Concurrent dispatcher tick resets the task (`running → ready`), changing `current_run_id`
3. `kanban_complete`'s `expected_run_id` guard rejects the completion — rowcount=0
4. Tool returns error in 0.0s, worker exits cleanly without completing
5. Dispatcher sees "protocol violation" → resets to `ready` → spawns new worker
6. Cycle repeats indefinitely

**Diagnosis:**
```bash
hermes kanban --board <board> diagnostics
# Look for: repeated_crashes=N, "pid not alive", "protocol violation"
```

**Fix:**
```bash
# CLI completion bypasses expected_run_id guard
hermes kanban --board <board> complete <task_id>
```

**Prevention:** when adding new books, scan PDFs with pymupdf before creating tickets.
If < 500 chars → scanned → do NOT create a kanban ticket (marker-pdf will OOM-loop).
Upload to MinIO and append to `/root/.hermes/queues/ocr_books.txt` instead.

## Dashboard Crash-Loop

When `hermes-dashboard.service` is in `activating (auto-restart)` with a climbing restart counter, there are two causes:

1. **Port conflict** from a stale manual process. See `references/dashboard-crashloop-playbook.md` (kill stale PID → restart).

2. **Auth gate refusing a non-loopback bind** (post-auth-gate Hermes versions). The journal shows:
   ```
   Refusing to bind dashboard to 0.0.0.0 — the auth gate engages on non-loopback binds, but no auth providers are registered.
   ```
   The unit's `ExecStart` passes `--host 0.0.0.0 --insecure`, but `--insecure` no longer bypasses auth for non-loopback binds. The process exits `status=1/FAILURE` immediately and systemd restarts it every ~5 min indefinitely (restart counter climbs into the thousands). Fix — pick one:
   - **Password auth:** set `dashboard.basic_auth.username` + `password_hash` in `config.yaml` (hash with `python -c "from plugins.dashboard_auth.basic import hash_password; print(hash_password('your-password'))"`), OR
   - **OAuth:** run `hermes dashboard register`, OR
   - **Loopback + tunnel:** change the unit to `--host 127.0.0.1` and reach it over SSH/Tailscale (the natural fix for a "Tailscale-accessible" service).

   Detection: `journalctl -u hermes-dashboard -n 20` shows the "Refusing to bind" line, while `ss -tlnp | grep 9119` shows NOTHING holding the port (rules out the port-conflict cause). `errors.log`/`gui.log` also spam `--insecure no longer bypasses dashboard authentication` every ~5 min. Real case 2026-08-13: restart counter 4277 (~15 days) — dashboard down since the auth-gate update landed ~2026-07-29.

## Kanban Board Recovery

When the dispatcher auto-disables a board due to DB corruption, or when WAL mode causes recurring index corruption, see `references/kanban-board-recovery.md` for recovery procedures (touch-to-re-enable, dump→restore, WAL→DELETE mode migration, 0-byte ghost DB detection).

## Firecrawl / Browser Tool Infrastructure

When Hermes browser tools fail with errors referencing internal URLs (e.g., `127.0.0.1:3002/tabs`), the issue is usually the self-hosted Firecrawl Docker stack. See `references/firecrawl-stack-health.md` for health checks and common failure modes (RabbitMQ queue corruption, browser endpoint 500s).

## Pitfalls

- **Flood control ≠ disconnected**: Telegram rate-limiting is transient.
  Restarting the gateway drops queued messages unnecessarily. Wait it out.
- **Dashboard `updated_at` is from gateway startup, not last platform activity**.
  A stale `updated_at` doesn't mean the platform is down — check logs instead.
- **Don't curl Telegram API without user approval** when the bot token is
  involved. Prefer Hermes-native diagnostics (logs, dashboard) first.
- **Stale profile API keys → silent worker crash-loops.** When an API key (DeepSeek, Anthropic, etc.) is rotated in `~/.hermes/.env`, Hermes profile `.env` files are NOT automatically updated. Workers under stale profiles die in ~4s with HTTP 401, the dispatcher respawns them, and the cycle repeats silently — hundreds of times before detection. Symptoms: a board has a running task that never completes, `last_error` shows auth errors, gateway logs fill with 401s. **Fix:** after any key rotation, run `bash /root/.hermes/skills/devops/token-compromise-response/scripts/sync-profile-keys.sh ALL`. See `token-compromise-response` → `references/profile-key-sync.md` for the full procedure. **Real case (2026-06-16):** 185 crash-loops over 4.5h, 6 of 8 profiles stale.

- **Leaked file descriptors → "database is locked" on cron scripts.** The gateway process holds open FDs to kanban DB files. Over time, these accumulate — `lsof -p <gateway_pid> | grep kanban.db` may show 4+ open FDs to the same DB. When a cron script (pre-spawn-watchdog, health checks) tries to open the same database, SQLite returns `database is locked` because the gateway's write lock is held. **Fix:** restart the gateway (`systemctl restart hermes-gateway`) to release leaked FDs. The watchdog script itself should use `sqlite3.connect(path, timeout=10)` with retry logic (see `pre-spawn-watchdog.py`). **Real case (2026-06-16):** gateway PID 978888 held 4 FDs to `knowledge-base/kanban.db`, causing persistent `database is locked` in the pre-spawn health watchdog and preventing dispatcher ticks since ~16:46.
  but receiving no workers because the dispatcher tick keeps failing. Check
  `/root/.hermes/logs/errors.log` for `kanban dispatcher.*tick failed` when a board
  seems idle despite having todo tasks.
- **Dashboard port conflict with systemd auto-restart**: systemd auto-restart cannot resolve port conflicts. If a manual process (e.g., old `hermes dashboard` invocation) holds the port, systemd cycles forever with `status=1/FAILURE` every 5 minutes — the old process never releases the port. Detection: `ss -tlnp | grep <port>` shows a PID different from the service's PID. Resolution: `kill <old_pid>` then `systemctl restart <service>`. Observed June 2026: dashboard in crash loop for 15 days (~5700 restarts) due to PID 100670 holding port 9119 from a manual run on May 30.
