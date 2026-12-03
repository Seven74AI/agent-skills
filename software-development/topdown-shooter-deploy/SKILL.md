---
name: topdown-shooter-deploy
provenance: agent-created
description: "Use when user says 'update'/'deploy' for topdown-shooter."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [topdown-shooter, bmad, deploy, claude-code]
---

## When to Use

User says "update", "update again", "pull update and deploy", or "deploy" for the topdown-shooter game repo.

# topdown-shooter deploy/update loop

Repo `/root/topdown-shooter` (origin `Seven74AI/topdown-shooter`, branch `master`, unprotected). BMAD (gds) zombie co-op shooter. The user codes in Claude Code directly, pushes to a branch (often `claude/adoring-brahmagupta-ns31yx` or `story-N-N`), then says "Update again" / "pull update and deploy".

Hosting: https://hordes.sevend.io/ via Cloudflare Tunnel `sevend-io-stream` → localhost:8080. Docker Compose stack (project `topdown`, `deploy/docker-compose.yml`): `topdown-web-1` (Caddy, `127.0.0.1:8080:8080`) serves the client and reverse-proxies `/api/*` → `topdown-server-1` (Colyseus, `expose: 2567`, internal only). Deploy with `deploy/deploy.sh` (builds both images tagged by sha, `up -d`, waits up to 30s for `/api/health`, prunes to last 5 tags). The old systemd units (`topdown-shooter.service`, `topdown-server.service`) are DISABLED — Docker replaced them. GitHub Pages is GONE (Story 2.2 removed the Pages deploy; the VPS is the only host).

## Before deploying: check go-live state

Story 2.2 go-live is DONE — do not re-run `docs/hermes-go-live.md` steps 1–6. Detect state instead of trusting a doc's premise: `docker ps --filter label=org.topdown.app=topdown` shows `topdown-web-1` + `topdown-server-1` Up AND `systemctl is-active topdown-shooter.service topdown-server.service` = inactive/disabled → stack is live; use `deploy/deploy.sh` (the "every later release" path). cloudflared runs as a bare process (`/usr/local/bin/cloudflared tunnel --no-autoupdate run --token ...`), no systemd unit — `systemctl cat cloudflared` finding nothing is normal, not a missing service. For go-live specifically, Hermes's DEFAULT role is deploy + report ONLY (don't edit tracked files or implement stories; report anomalies), per that doc. A direct designer instruction to "fix" lifts this for DOC-level changes only (deploy runbook, report/handoff files): commit them straight to `master` (no PR; unprotected). Game code and story work still belong to the Claude session. `/etc` and `systemctl` writes stay gated even under a broad "fix anything" — get explicit per-action OK; a timed-out clarify is not consent, so leave the item flagged and move on rather than retrying.

## Loop

1. `git fetch origin && git status -sb`
2. `git log --oneline HEAD..origin/master` (master incoming) and `git log --oneline origin/master..origin/claude/adoring-brahmagupta-ns31yx` (branch-ahead).
3. If work is only on the branch: confirm linearity with `git merge-base --is-ancestor origin/master origin/claude/<branch>` (prints YES/NO), then `git merge --ff-only origin/claude/<branch>` + `git push origin master`. The `claude/<slug>` branch is the integration branch — `story-N-N` branches get merged into it, so fast-forward to the CLAUDE BRANCH TIP, not `origin/master`, or you miss the latest stories. The claude branch NAME rotates per epic (`claude/adoring-brahmagupta-ns31yx`, `claude/epic-2-continue`, ...) — never hardcode one: `git branch -r | grep 'claude/'` and pick the newest tip. Sometimes `origin/master` already IS the newest tip (a claude branch points at the same commit); then a plain `git merge --ff-only origin/master` is correct. No PR (master unprotected). If the merge-base check prints NO (diverged — e.g. a story implemented in parallel), use the reconciliation gotcha at the bottom.
4. Deps: `git diff <prev>..HEAD --stat -- package.json package-lock.json apps/*/package.json packages/*/package.json`. Run `npm ci` only if the lockfile changed.
5. Verify: `npm run typecheck && npm run lint && npm test`, then grep the `Test Files|Tests` summary. PITFALL: `npm test | grep ...` returns GREP's exit code, not npm test's — a failing suite still exits 0 and the `&&` chain keeps going to build/deploy on red. Use `set -o pipefail` or read the test result in its own step before building.
6. Verify + commit + push: `npm run build` (base `/`), `git add -A && git commit && git push origin master`.
7. Deploy: `deploy/deploy.sh`, then confirm: `curl -s https://hordes.sevend.io/ | grep -oE '/assets/index-[^"]*\.js'` AND `curl -s https://hordes.sevend.io/api/health` → `{"ok":true}`.

## Server (Colyseus, Docker since Story 2.2)

- Stack: `deploy/docker-compose.yml` (project `topdown`). `server` = Colyseus, `PORT=2567`, `PUBLIC_ORIGIN=https://hordes.sevend.io`, healthcheck `wget /health`, `expose` only (never published to host, no public interface). `web` = Caddy, `127.0.0.1:8080:8080`, `depends_on server: service_healthy`. HTTPS/WSS terminate at Cloudflare's edge; Caddy is plain HTTP (`auto_https off`).
- Deploy a code change: commit + push to `master`, then `deploy/deploy.sh` (clean-tree gate, `git fetch` + detached checkout of `origin/master`, `docker compose build`, `up -d`, 30s `/api/health` wait, prune to last 5 image tags). Rollback = `deploy/deploy.sh <previous-sha>`. `deploy.sh` leaves the repo in DETACHED HEAD — `git checkout master` after.
- Client connects same-origin at `${location.origin}/api`; Caddy `handle_path /api/*` strips the prefix (mirrors Vite's `rewrite`), and sets `header_up X-Real-IP {http.request.header.Cf-Connecting-Ip}` so Colyseus rate-limits by the real client IP.

## Diagnosing "can't reach server"

`joinErrorText` (apps/client/src/net/joinErrors.ts) maps "Can't reach the server" to: a fetch/WS failure with no HTTP code, or HTTP 404/405/502/503/504. A `MatchMakeError` 520/526 means the server IS reachable and refused the join — it maps to "unknown", never "unreachable".

- Colyseus `client.create()` = HTTP POST `/matchmake/<room>/<method>` then a WS to `<processId>/<roomId>`; both route through Caddy `handle_path /api/*` (prefix stripped).
- `joinOptionsSchema` (packages/shared/src/net/messages.ts) is `.strict()` and REQUIRES `guestToken` (32 hex) on top of intent/name/balanceVersion. A repro that omits it returns 526 "invalid_options" and misleads — copy the client's `options()` (connection.ts) exactly.
- Reproduce, never guess: write a script INSIDE the repo (so node_modules resolves) importing `@colyseus/sdk` + `@topdown/shared`, run `node --import tsx script.ts`, wrap in an async IIFE (top-level await fails under cjs). Success = a `sessionId` comes back.
- `curl -X POST .../matchmake/run/create -d '{}'` returns 520 (no handler) — reachability proof only. Server-health check is `GET /health`; the matchmake endpoint needs a full valid body.
- Origin check (Story 2.2): `beforeUpgrade` refuses a WS whose `Origin` isn't `PUBLIC_ORIGIN`, including a NULL/missing Origin. Node `@colyseus/sdk` clients don't send Origin, so a VPS-side repro of `create()` fails AFTER a successful matchmake with `origin: null` → `socket_origin_refused` in `docker compose logs server`. Fix the repro, not the server: `new Client(url, { headers: { Origin: "https://hordes.sevend.io" } })`. Browsers send Origin automatically, so a real phone works.
- Verifying the WS origin check over the tunnel: add `--http1.1` to the curl. Without it curl negotiates HTTP/2 with Cloudflare, and over h2 the `Upgrade: websocket` header is ignored (h2 does WS via extended CONNECT), so the request arrives as a plain GET and Colyseus returns its own 404 (with CORS headers) — not the expected 403/101. To isolate Cloudflare from Caddy/server, hit `http://127.0.0.1:8080/api/x` directly: 403 (evil origin, `ws_origin_refused` logged) / 101 (good origin) proves the check works and the tunnel 404 was a curl artifact, not a regression.
- "can't reach server" from a real browser is usually a STALE CACHED CLIENT, not the server. Vite empties `dist` each build, so a cached `index.html` referencing a deleted hashed JS 404s. The Caddyfile must serve `index.html` with `Cache-Control: no-cache` and hashed `/assets/*` with `max-age=31536000, immutable` (a missing asset must 404, never fall back to index). Tell the user to hard-refresh once after a deploy.

## Gotchas

- Claude Code harness blocks writing `.npmrc` ("sensitive file") — orchestrator writes it (`save-exact=true`).
- GitHub Pages deploy job gates on `if: github.event_name == 'push'` — `workflow_dispatch` re-trigger skips deploy; push a commit instead.
- Never trust dev-story self-report: run typecheck/lint/test/build yourself.
- Node 22.22.2 on this VPS (satisfies `engines >=22.12`); `.nvmrc`=26 for CI; TS pinned 6.0.3 (not 7.x).
- `stressScenario.test.ts` `StressRun` asserts `avgFps` `toBeCloseTo(60, 3)` over synthetic 60 fps frames — that arithmetic is float-DETERMINISTIC (|diff| ≈ 3e-12 vs 5e-4 tolerance), so a red there is never the FP assertion. The real hazard was the module-level `perf` singleton (perfStats.ts) leaking state between tests; harden it with a `reset()` + `beforeEach(() => perf.reset())`, don't loosen the assertion. On a one-off failure: re-run 5–6× first; if it won't reproduce, fix the shared-state root cause, not the tolerance — and never ship a build whose suite you haven't watched go green yourself.
- If the orchestrator has a local commit (e.g. a fix subagent) and the user pushed to `master` directly meanwhile, `git push` is rejected non-fast-forward. Diff first (`git diff --stat origin/master..HEAD`) to confirm no file overlap, then `git rebase origin/master` and push.
- The user pushes to this repo continuously while Hermes works it. Before dispatching a fix subagent against the tree, `git fetch` and check `origin/master`; if the user pushed to the same files mid-run, stop the subagent and re-dispatch against the new HEAD rather than letting it commit on stale code.
- The user ALSO implements stories in Claude directly, so `gds-dev-story` can collide with a story they are already coding in parallel. Before dispatching a dev-story, `git log --oneline origin/claude/<branch> | grep -iE '<story-id>|<story-keyword>'` to confirm it isn't already done. If both did the same story, master and the branch DIVERGE (same deploy/ files touched twice). Reconcile: `git log --oneline origin/claude/<branch>..origin/master` lists YOUR unique commits; `git reset --hard origin/claude/<branch>`, cherry-pick only the still-valuable ones, `git push --force-with-lease origin master`. The user's branch is authoritative and the redundant story commit is discarded — all destructive, so get explicit OK before reset/force-push.
- The static-site fallback (deploy.md step 2: `/var/lib/topdown/static`, `/etc/topdown/Caddyfile.static`, the `topdown-shooter.service` drop-in) may never have been prepared on the VPS. Before trusting the doc's one-line "revert to static site", check `ls /var/lib/topdown/static` — if absent, that revert serves NOTHING (the old unit's `ExecStart` still points at the container Caddyfile, which proxies to `server:2567` and serves `/srv/client`; neither exists on the host). `deploy/rollback.sh` is the working recovery path (known-good images).
- A handoff or report for Claude must be COMMITTED to the repo (e.g. `docs/hermes-go-live-report-YYYY-MM-DD.md`), never left at a VPS temp path — Claude's cloud session shares only the GitHub repo and cannot reach the VPS. Reference existing docs (deploy.md, hermes-go-live.md, HANDOFF.md) instead of duplicating them; redact the cloudflared `--token` from any process output you paste.
