---
name: production-outage-diagnosis
provenance: agent-created
description: Use when a prod deploy fails or app is down. Diagnose + fix.
platforms: [linux]
---

# Production Outage / Deploy Failure Diagnosis

Golden rule: find root cause, don't patch symptoms. "Down in prod" → STOP, verify the
deploy actually ran, read its logs, trace the full boot path before touching code.

## 1. Locate the app and prod URL
- `fly.toml` → `app = "..."` → prod URL is `https://<app>.fly.dev`. Never guess a domain.
- Deploy is a GitHub Actions workflow (`.github/workflows/*.yml`) that runs `flyctl deploy`.
  Read its `if:` — it often deploys only on upstream `main` push (`github.repository == 'owner/repo'`),
  so a fix PR does not deploy until it is merged to that branch.

## 2. Read the deploy logs (GitHub Actions + flyctl output)
```bash
gh run list --repo <owner>/<repo> --workflow deploy.yml --event push --branch main --limit 20
gh run view <run-id> --repo <owner>/<repo> --json jobs   # find the deploy job id
gh run view --log --job=<job-id> --repo <owner>/<repo> | grep -iE "machine|health|timeout|error"
```
The `🚀 Deploy Production` step log is the flyctl deploy transcript — the actual error is there,
not in the job title.

## 3. Interpret the failure signature
- `Machine <id> reached started state` then `timeout reached waiting for health checks to pass` =
  the process is RUNNING but the HTTP healthcheck never returns 200 (it 500s or hangs). NOT a
  boot crash. The app boots; something makes the healthcheck fail.
- Trailing `Unrecoverable error ... net/http: request canceled` is flyctl giving up after N
  minutes — generic, never the root cause.
- A passing `smoke check` (TCP) but failing `health` (HTTP) narrows it to the app/route layer,
  not the process or port.

## 4. Reproduce the boot locally
```bash
npm run build
# migrate a scratch DB first, then boot the production server against it:
DATABASE_URL="file:/tmp/boot.db" npx prisma migrate deploy
# boot with the FULL production env, curl the healthcheck:
DATABASE_URL="file:/tmp/boot.db" NODE_ENV=production PORT=8081 \
  <every required secret> node --import=./other/sentry/instrument.server.mjs . &
curl -sS -w "%{http_code}" http://localhost:8081/resources/healthcheck
```
- Set EVERY env var the app validates — read its env schema (e.g. `app/utils/env.server.ts`) for
  the `isProduction ? z.string() : ...` fields. Missing one → healthcheck 500s and the local
  error names the EXACT missing var, but only if the rest are set. A half-set env misleads you.
- 200 with full env vs 500 with a missing var = env-validation-at-boot is the failure mode.
- Kill stray test servers first (`pkill -9 -f instrument.server.mjs`) or the next boot prints
  `Port 8081 is not available` and exits, and your curl hits the STALE process — a false result.

## 5. Blank page after a SUCCESSFUL deploy (server up, users see nothing)
A different signature from a failed deploy: healthcheck 200, SSR returns full HTML, JS/CSS assets 200 — the server is fine, so the blank is client-side. Confirm by rendering the page and reading the browser console, not curl:
- Load the page in a real browser. If the browser tool is unavailable, use the repo's own Playwright (`node` script: `page.on('console'|'pageerror'|'requestfailed')`, `goto`, `waitForTimeout`, screenshot). `pageerror` carries what curl cannot see.
- `Minified React error #418` = hydration mismatch: server HTML ≠ client's first render, so React discards the SSR tree and re-renders. It has TWO variants — identify which before chasing anything. (1) ATTRIBUTE mismatch (`"A tree hydrated but some attributes … won't be patched up"`) is benign: React keeps the server attribute and the page renders. The CSP `nonce`-on-`<link>` case (nonce-hiding returns `""` on the client; browsers strip nonces from `<script>`/`<style>` but NOT `<link>`) is this benign class. (2) STRUCTURAL mismatch (`"server rendered HTML didn't match the client … tree will be regenerated"`, minified URL `errors/418?args[]=HTML&args[]=` with an empty diff) is the one that blanks a page. Pin it by diffing `document.documentElement.outerHTML` against the raw SSR HTML (normalize per-request nonces first) or by a non-minified build (`build: { minify: false }`) to get React's element-level mismatch. Beware: the DEV server (`npm run dev`) shows the dev-only critical-CSS `<link nonce>` mismatch, NOT the prod structural one — a dev repro misleads.
- Dev/e2e does NOT exercise prod CSP. `MOCKS=true` makes `entry.server.tsx` send `Content-Security-Policy-Report-Only` instead of the enforced header, and `.env` with `MOCKS=true` is loaded by dotenv even under `npm run start` — a 'prod' boot can silently stay report-only. A CSP-blocked blank therefore won't reproduce in dev/e2e (CI stays green). To repro prod CSP locally, set `MOCKS=false` explicitly and confirm the `content-security-policy:` response header is present.
- A blank that only hits authenticated users on real data won't reproduce on an empty scratch DB. Seed tracks/playlists/a connection before concluding 'not reproducible'. If it still only appears for real prod users, ask for the user's browser console (or the prod Sentry client trace) — the console on the actual blank page is the fastest source of truth, and beats looping on empty-data repros.
- Fresh headless browser renders fine but real returning users see blank → stale service worker (PWA). After a deploy the SW (Serwist/workbox precache) serves an old `index.html` referencing old hashed chunks that were purged. Returning users hit the old SW; fresh sessions don't. Check `sw.js` precache manifest vs the live HTML's `modulepreload` hashes.
- Recent code changes to check when the mismatch is deploy-introduced: `git log <prev>..<now> -- <root/entry/marketing/csp files>`. If none changed and the framework/deps didn't bump, the mismatch is in a shared component/refactor, not the route itself.

## Pitfalls (general rules + why)
- **A healthcheck/readiness probe must self-probe loopback, never the public URL.** Fetching
  `SITE_URL` (public) deadlocks a single-machine in-place deploy: the public edge returns 502
  until this check passes, so the check never passes. Probe `http://127.0.0.1:${PORT}`. Pinning
  internal API proxying to SITE_URL is correct for SSRF; it is WRONG for a self-probe.
- **A boot-path script must ship in the image.** Changing `migrate:deploy`/`start` to run a new
  script while `.dockerignore` still excludes `/scripts/*` → script absent → litefs `exec` fails
  → app never boots. When a boot command changes, verify the new file AND its imports are not
  dockerignored (and that `tsx`/CLI deps are in `dependencies`, not `devDependencies`).
- **Env validation at module top level = 500 on every request, not a boot crash.** `init()` run
  from the entry-server module scope fails lazily on the first request (via the build-import
  path); the process stays up and every route — including the healthcheck — returns 500. In the
  deploy log this is indistinguishable from a dead app.
- **A large release can carry MULTIPLE independent deploy blockers.** Fix one, redeploy, and the
  SAME "started → healthcheck timeout" signature can return from a second, unrelated bug. Re-run
  the diagnosis loop; don't declare done after one fix. `auto_rollback=true` on a single machine
  does not restore service once the old machine was stopped.
- **Rolling back the image does not roll back a migration the broken image already applied.**
  If a failed deploy's boot reached the healthcheck, its `migrate:deploy` likely ran. Check prod
  `_prisma_migrations` (`finished_at`, `rolled_back_at`) before redeploying: all `finished_at`
  set = next migrate is a no-op; a NULL row = `migrate deploy` will refuse (P3009) until
  `migrate resolve`. Idempotent backfills/migrations make the redeploy safe either way.
- **A release can break prod with a performance regression, not just a 500.** Diagnose a
  post-deploy slowdown by diffing the query shape against an equivalent fast path: a
  `while(true)` keyset loop with `take: <small N>` issues N/page-size sequential round-trips,
  while the sibling single `findMany` does it in one — instant vs ~10s on a LiteFS-backed
  SQLite. Such a regression ships green because its tests were rewritten to assert the new
  shape: when a test pinning an invariant (single-query spine, loopback self-probe) fails
  because the code changed, question the change — don't edit the test to bless it.
