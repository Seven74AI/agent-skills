# Firecrawl Stack Health Check

Self-hosted Firecrawl Docker stack diagnosis. The browser tool (`browser_navigate`, etc.) uses Firecrawl for cloud browser sessions via the `/tabs` and `/v2/browser` endpoints.

## Health check commands

```bash
# 1. Is the stack running?
docker ps --format '{{.Names}} {{.Status}}' | grep firecrawl

# Expected: firecrawl-api-1, firecrawl-playwright-service-1, firecrawl-redis-1, firecrawl-rabbitmq-1, firecrawl-nuq-postgres-1

# 2. API root responds?
curl -s http://127.0.0.1:3002/
# Expected: {"message":"Firecrawl API","documentation_url":"https://docs.firecrawl.dev"}

# 3. Browser endpoint functional?
curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:3002/v2/browser
# Expected: anything other than 500 or 404

# 4. RabbitMQ healthy? (most common failure mode)
docker logs firecrawl-api-1 --tail 50 2>&1 | grep -i "rabbitmq\|noproc\|connection error"
# Healthy: no output. Unhealthy: "INTERNAL_ERROR - noproc", "Channel ended, no reply"

# 5. Playwright service reachable?
docker logs firecrawl-playwright-service-1 --tail 10 2>&1
```

## Common failure: RabbitMQ queue corruption

**Symptom:** `/v2/browser` returns 500, scrape endpoints return errors, logs show `INTERNAL_ERROR - Cannot get a message from queue 'queue 'nuq.queue_*' in vhost '/': noproc`

**Root cause:** on-disk quorum segment corruption. RabbitMQ 4.x logs `segment_writer: missing header in segment file ... deleting file and retrying recovery` plus `Mnesia->Khepri data copy: failed to setup Khepri projection ... {error,noproc}` — the metadata-store migration is stuck and queue operations fail. The authoritative NuQ job state lives in Postgres (`nuq.queue_*` tables), so RabbitMQ is only the fast delivery broker; resetting it does not lose jobs.

**Fix:** restart the stack (`cd /opt/firecrawl && docker compose restart`). But `restart` only forces RECOVERY — it does not remove the corrupted on-disk segments, and a cold boot takes **~2 minutes** (`Time to start RabbitMQ: 128196 ms`). Do NOT treat `docker compose restart` as instant or as guaranteed to leave the API up: verify afterward (next section), don't assume.

## API won't bind 3002 (60s harness timeout) — the real fix

The `firecrawl-api` container runs `node dist/src/harness.js` with `HARNESS_STARTUP_TIMEOUT_MS=60000`. The harness spawns 10 node processes (api + worker + extract + 5 nuq-workers + prefetch + reconciler) inside a container capped at `cpus: 2.0`, so the api's startup under contention takes ~90s and blows past the 60s window. The api process (`node dist/src/index.js`) never binds 3002 in time → container exits `Fatal error: Port 3002 did not become available within 60000ms`.

**Fix:** raise the budget in `/opt/firecrawl/.env`: `HARNESS_STARTUP_TIMEOUT_MS=300000` (compose already passes it through), then `docker compose up -d api` (NOT `restart` — `restart` reuses the old container config and ignores `.env`/compose changes). Watch for `Worker … listening on port 3002` (~90s) as the success signal.

**Gotcha — don't mistake the `***` password for a bug.** Inspecting `dist/src/harness.js`, the postgres URL line shows `postgresql://user:***@host:5432/db`. That `***` is the TERMINAL's secret-masking rewriting the password, NOT a literal bug in the image. Confirm the password is fine via `docker logs firecrawl-nuq-postgres-1 | grep -c "password authentication failed"` — 0 means auth works and the URL is correct. (Real case 2026-11-14: this redaction misled a diagnosis toward a wrong NUQ_DATABASE_URL override; the real cause was the startup timeout.)

## RabbitMQ healthcheck — fixed by relaxing the check

The healthcheck was `rabbitmq-diagnostics -q check_running` at `interval: 5s / timeout: 5s / start_period: 5s`, which intermittently timed out during the slow Mnesia→Khepri migration, so the Docker label read `unhealthy` while RabbitMQ was functionally up. Fixed in compose: `interval: 30s`, `timeout: 30s`, `start_period: 180s`. Still trust the direct check over the label: `docker exec firecrawl-rabbitmq-1 rabbitmq-diagnostics -q ping` ("Ping succeeded") / `... -q check_running` ("fully booted and running"). Note: recreating rabbitmq under a running API triggers a fatal rabbitmq error in the harness and auto-restarts the api (via `restart: unless-stopped`) — expect a ~90s api rebind afterward.

## Reboot survival

All five services are pinned `restart: unless-stopped` in `docker-compose.yaml` (add it to any NEW service too), so a HOST reboot (e.g. a pending `linux-image` from `unattended-upgrades`) brings them back automatically. Stack lives at `/opt/firecrawl/docker-compose.yaml`. Note `restart` is baked at container creation — after editing compose, run `docker compose up -d` (recreate) or the policy won't apply to already-running containers.

## Common failure: browser tool 404 on /tabs

**Symptom:** `browser_navigate` fails with "404 Client Error: Not Found for url: http://127.0.0.1:3002/tabs"

**This is NOT a wrong endpoint.** `/tabs` is the Firecrawl browser session management endpoint. The 404 means the Firecrawl API doesn't have browser support enabled or the stack is unhealthy.

**Diagnosis:**
1. Check RabbitMQ health (see above)
2. Check if `FIRECRAWL_API_URL` is set correctly in `~/.hermes/.env`
3. Check if the Firecrawl API key is valid
4. Try the cloud API instead: set `FIRECRAWL_API_URL=https://api.firecrawl.dev`
