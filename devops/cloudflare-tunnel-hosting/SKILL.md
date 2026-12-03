---
name: cloudflare-tunnel-hosting
provenance: agent-created
description: "Expose self-hosted services via Cloudflare Tunnel + Access."
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [cloudflare, tunnel, access, zero-trust, self-hosted, streaming, minio]
    related_skills: [knowledge-base]
---

# Cloudflare Tunnel + Access Hosting

Expose a service on a VPS to a domain with no open inbound ports, auto-HTTPS, and
an identity gate in front. Mechanism: `cloudflared` makes an outbound connection
to Cloudflare; DNS points the hostname at the tunnel; a Zero Trust Access policy
decides who gets through.

## Workflow (order matters)

1. **Install cloudflared**
   ```bash
   curl -sL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared
   ```

2. **Create the tunnel and get its token** (API — no dashboard). The returned
   token is what `cloudflared run --token` uses, so no "Cloudflare Tunnel"
   edit permission is needed on the API token to RUN a tunnel.
   ```bash
   curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     "https://api.cloudflare.com/client/v4/accounts/$ACCT/cfd_tunnel" \
     --data '{"name":"<name>","config_src":"cloudflare"}'
   curl -s -H "Authorization: Bearer $TOKEN" \
     "https://api.cloudflare.com/client/v4/accounts/$ACCT/cfd_tunnel/$TUNNEL_ID/token"
   ```
   Creating a tunnel object is additive and deletable — safe, touches nothing existing.

3. **Set ingress** (remote config; `config_src: cloudflare` means the API/dashboard
   config is authoritative):
   ```bash
   curl -s -X PUT -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     "https://api.cloudflare.com/client/v4/accounts/$ACCT/cfd_tunnel/$TUNNEL_ID/configurations" \
     --data '{"config":{"ingress":[{"hostname":"app.example.com","service":"http://localhost:8000"},{"service":"http_status:404"}]}}'
   ```

4. **Create DNS CNAMEs** (proxied) → `<TUNNEL_ID>.cfargotunnel.com`:
   ```bash
   curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     "https://api.cloudflare.com/client/v4/zones/$ZONE/dns_records" \
     --data '{"type":"CNAME","name":"app.example.com","content":"<TUNNEL_ID>.cfargotunnel.com","proxied":true}'
   ```

5. **Run the connector** (long-lived daemon):
   ```bash
   cloudflared tunnel --no-autoupdate run --token "$(cat token.txt)"
   ```
   Verify: `GET /accounts/$ACCT/cfd_tunnel/$TUNNEL_ID` → `status: healthy` with
   `connections[]` populated.

6. **Create an Access app** covering the hostname(s). One app with
   `self_hosted_domains` listing multiple hostnames shares a single login
   session. NEVER a bare `*.domain` wildcard — it gates every subdomain the user
   already owns (other public services break).
   ```bash
   curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     "https://api.cloudflare.com/client/v4/accounts/$ACCT/access/apps" \
     --data '{"name":"...","type":"self_hosted","self_hosted_domains":["app.example.com","media.example.com"],"session_duration":"24h"}'
   ```

7. **Add an email allowlist policy**:
   ```bash
   curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     "https://api.cloudflare.com/client/v4/accounts/$ACCT/access/apps/$APP_ID/policies" \
     --data '{"name":"Allow <email>","decision":"allow","include":[{"email":{"email":"user@example.com"}}],"precedence":1}'
   ```

8. **Add a login method.** Email OTP needs no external config:
   ```bash
   curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     "https://api.cloudflare.com/client/v4/accounts/$ACCT/access/identity_providers" \
     --data '{"name":"One-time PIN login","type":"onetimepin","config":{}}'
   ```
   Google OAuth instead requires a Google OAuth client_id/secret created in the
   user's Google Cloud Console (dashboard-only, not scriptable).

## Service tokens (programmatic clients — MCP, CI)

Email/OTP is a browser flow. A programmatic client (an MCP server, a CI job)
authenticates by sending `CF-Access-Client-Id` + `CF-Access-Client-Secret`
headers instead. The policy rule is NOT the email shape — the service-token
selector takes the field `token_id` (not `id`) and the decision is `non_identity`
(not `allow`):

    POST /accounts/$ACCT/access/service_tokens   {"name":"..."}   → returns client_id + client_secret
    POST /accounts/$ACCT/access/apps             policy: {"decision":"non_identity","include":[{"service_token":{"token_id":"<id>"}}]}

`{"service_token":{"id":...}}` → "invalid service_token rule"; `decision:"allow"`
silently never matches a service token. Verify end-to-end with the two headers.

## Pitfalls

- **Proxied ≠ gated.** `proxied:true` (orange cloud) only routes traffic through Cloudflare's edge; it does NOT require login. A tunnel hostname not listed in any Access app's `self_hosted_domains` is fully public, and a grey-cloud (`proxied:false`) hostname (e.g. a direct `*.fly.dev` origin) bypasses Cloudflare entirely so Access cannot gate it — flip it to `proxied:true` before Access can apply. When asked which subdomains are public, list DNS records (proxy state) AND access apps (gating), then cross-check: gated = in an app; proxied-but-not-gated = open; grey-cloud = not even through Cloudflare. A tunnel CNAME to `cfargotunnel.com` is always proxied — the orange/grey toggle only exists for records pointing at a real IP.
- **An un-gated app on the same VPS as gated services is a pivot point.** Gated backends trust `localhost` traffic implicitly — Access blocks strangers at the edge, but a compromised open app can hit `localhost:<port>` directly (RCE, path traversal in a static file server, or SSRF). Gate every tunnel hostname, or accept that risk consciously.
- **Account-owned token (`cfat_` prefix) fails `/user/tokens/verify`** with
  "Invalid API Token" even when valid. Verify by calling a real endpoint
  (`GET /zones`). Prefixes: `cfat_` = account token, `cfut_` = user token; only
  user tokens answer `/user/tokens/verify`.
- **"Authentication error" on a write after a successful read = read-but-not-edit
  permission.** Don't chase auth — check the token's scopes. (Tunnel *list*
  works, *create* fails → missing "Cloudflare Tunnel → Edit".)
- **Access returns `access.api.error.not_enabled`** until the account completes
  Zero Trust onboarding once in the dashboard. No API path enables it.
- **A MinIO bucket with anonymous `download` policy becomes fully public the
  moment a tunnel exposes MinIO.** That policy exists so direct Tailnet
  `source_files` URLs work — keep it, and gate the tunnel hostname with Access
  instead. Object paths are predictable slugs, so un-gated = anyone downloads
  everything.
- **MinIO presigned URLs 403 through Access** because the SDK's
  `GetBucketLocation` network call hits the gate. Pass `region="us-east-1"` to
  skip it. See `references/minio-presigned-streaming.md`.
- **Presigned URL host must match what the browser sends** (e.g. `media.example.com`,
  no port). The URL scheme is NOT part of the SigV4 signature, so http↔https is
  safe to rewrite, but a port mismatch breaks validation.
- **FastAPI serves a bare `str` as `text/plain`** — an HTML page shows as raw
  source. Return `HTMLResponse(...)`.
- **Verify rendering, not just status codes.** `curl` 200 proves the route
  answers, not that the page renders or media plays. Check `Content-Type`, then
  exercise the client path (browser render; Range request against the origin
  with the public Host header). "You only got a 200" is the tell that you
  stopped at the status code.
- **Access gating propagates with lag — do not conclude gating failed from an immediate unauthed 200.** After POSTing the DNS record, PUTting tunnel ingress, and PUTting the Access app, an unauthenticated request can still return 200 (page served ungated) for ~20-30s before it flips to a 302 → `cloudflareaccess.com/cdn-cgi/access/login/…`. Re-test after ~30s before chasing a config error that isn't there.
- **A quick tunnel (`cloudflared tunnel --url http://127.0.0.1:PORT`) gives a throwaway `https://<random>.trycloudflare.com` link for one-off file handoffs — but the host's own resolver often can't resolve the fresh subdomain while public resolvers can.** The link works from a phone/browser even when the VPS's `curl` returns "Could not resolve host"; verify externally (`nslookup <host> 1.1.1.1`, or `curl --resolve <host>:443:<ip>`). The link dies when the `cloudflared` process exits — not for permanent services; use the tunnel+Access path above for those.
- **Renaming an exposed hostname = three edits, and the Access-app PUT is
  strict.** Update tunnel ingress (PUT the full ingress list), swap the DNS
  CNAME (create new, delete old), then PUT the Access app. That PUT rejects a
  partial body: include `type: "self_hosted"` (omitting it → "app type is
  missing or invalid"), send `domain` as a bare string (an object
  `{"domain": "..."}` → "invalid_request"), and update BOTH
  `self_hosted_domains` and `destinations` (array of
  `{"type":"public","uri":hostname}`) — changing only `self_hosted_domains`
  leaves the stale `destinations`/`domain` behind.
- **Adding a hostname to an existing tunnel/app = append-only, same PUT-the-full-list mechanics.** POST the DNS CNAME → PUT the tunnel ingress with the WHOLE list (new hostname + keep the `http_status:404` catch-all LAST — any route after it is shadowed) → PUT the Access app updating BOTH `self_hosted_domains` and `destinations`. No delete step.
- **A merged PR claiming Cloudflare work (DNS / tunnel ingress / Access) may have done NONE of it.** The PR only proves code merged, not that external state changed. Re-list the DNS record, the tunnel `configurations` ingress, and the access apps; confirm the hostname appears in all three, then hit it end-to-end with the auth headers before trusting it.
- **"Host A opens Host B" reports: walk the chain top-down, then check the client bundle's baked env.** Re-list (1) DNS for both hostnames (dupes? wildcard?), (2) tunnel `configurations` ingress (A→correct port, no B route, catch-all `404` last), (3) the Access app (`self_hosted_domains` must equal `destinations`), (4) the origin's actual response — then (5) the deployed SPA's baked build-time env, because a wrong `VITE_SERVER_URL` or a leftover `VITE_MOVED_TO` redirects users to another host even when every Cloudflare layer is correct: `docker exec <container> sh -c "grep -oE 'VITE_SERVER_URL[^,]*|VITE_MOVED_TO[^,]*|same-origin' /app/*/dist/assets/*.js"`. All five clean → cause is browser-side (autofill/bookmark/stale tab, or the shared single-login session), not config; ask whether the address bar shows the wrong host (navigation) or the right host with wrong content (client cache).
- **`mc` (and `ffmpeg`) inside a `while read` loop can eat the loop's stdin.**
  On some conditions `mc cp` drops into an interactive "Enter command:" prompt
  that reads the remaining lines of the input file, silently ending the loop
  after a few iterations (later iterations then report bogus "Object does not
  exist"). Redirect stdin on EVERY command inside the loop:
  `mc cp ... </dev/null`, `ffmpeg ... </dev/null`, `ffprobe ... </dev/null`.
- **epub.js 0.3.x ships WITHOUT JSZip, and needs a `.epub` URL + a Range-capable
  origin.** `dist/epub.min.js` calls `window.JSZip` at load, so `jszip.min.js`
  must load FIRST (self-host both under `/static/` — no CDN behind Access).
  `ePub(url)` keys off the URL extension: it must end in `.epub` or the lib takes
  the "unpacked directory" path and 404s on `<url>/META-INF/container.xml`;
  and the origin must answer HTTP Range (`bytes=-N` suffix reads the zip central
  directory) so heavy books lazy-load instead of failing on a full download. See
  `references/client-side-readers.md`.
- **IntersectionObserver on an element you MOVE loops forever.** A PiP player
  that relocates the `<video>` into a fixed mini-box triggers move →
  "intersecting" → move-back → "not intersecting" → move → … Observe a stable
  1px sentinel that stays put instead; it drives enter AND exit with no
  disconnect and no scroll-listener. See `references/client-side-readers.md`.
- **Don't base64-inline binary assets into a JSON/HTML response.** Inlining
  EPUB images as `data:` URIs turns an illustrated book into a ~50 MB payload
  the browser chokes on. Serve resources lazily via a streaming endpoint.
- **Adding an email to an EXISTING allowlist policy = PUT the full policy.** GET
  the policy, append `{"email":{"email":"..."}}` to `include`, then PUT back only
  the editable fields (`name`, `decision`, `include`, `require`, `exclude`,
  `precedence`, `reusable`) — drop read-only `id`/`uid`/`created_at`/`updated_at`.
  One policy holds many emails; no policy-per-user needed.
- **To show ONLY the one-time PIN (hide the default "Cloudflare" sign-in):**
  DELETE the built-in `type=cloudflare` identity provider —
  `DELETE /accounts/{acct}/access/identity_providers/{id}`. It IS deletable via
  the API. Re-list identity_providers to confirm only `onetimepin` remains.

- **The Cloudflare MCP does not fit this self-hosted setup.** The local `cloudflare` catalog MCP OAuth's via a redirect to `127.0.0.1:<port>` (can't be completed from a remote browser), and the hosted `cloudflare_mcp` connector routes through the Nous portal, not this VPS. Use the raw API with `CLOUDFLARE_API_TOKEN` (steps above) instead.

## Media streaming from MinIO

Recipe for a private video player (catalog + `<video>` streaming MinIO objects
via presigned URLs): `references/minio-presigned-streaming.md`.

## Client-side readers (ePub, in-app source viewer, PiP)

Recipe for in-app viewing of source files (epub.js setup, lazy image serving,
IntersectionObserver sentinel for a mini-player): `references/client-side-readers.md`.

## Current deployment (this VPS)

App at `/root/stream/` (app.py + .env + venv/). Tunnel `sevend-io-stream`,
hostnames `kb.sevend.io` (app :8000) + `media.sevend.io` (MinIO :9000) +
`tdah-2026.sevend.io` (tag-filtered :8001) + `kba.sevend.io` (kb-agent dashboard
:5000) + `mcp.sevend.io` (MCP :8002) + `ab.sevend.io` (:8003) + `nsfw.sevend.io`
(:8443) + `hordes.sevend.io` (:8080, topdown-shooter static client) +
`cinecards.sevend.io` (:2567, CineCards Colyseus server, Docker `deploy-server-1`
on host loopback, repo `/root/cinecards`) + `stream.sevend.io` (:8004, video file
server `/root/stream-media/server.py`, stdlib http.server with Range + attachment
headers). Access gating: `kb`, `media`, `tdah-2026`, `kba`, `ab`, `cinecards`, `hordes`, `music-library`, `cheryo-energy`, `chiryo-energie`, `stream` → app 'KB Reader' (11 hostnames, one shared login session); `mcp` → 'KB MCP'; `nsfw` → 'NSFW Chat' (all three apps `session_duration: 720h` = 30-day session). Fly-hosted hostnames (orange-cloud, not on this VPS/tunnel — gated by the same KB Reader app): `music-library.sevend.io`, `cheryo-energy.sevend.io`, `chiryo-energie.sevend.io`. MinIO creds
`kb-admin` in `.env`. Tunnel token at `/root/.hermes/cloudflared-token.txt`. Runs
under systemd: `kb-stream.service` (:8000), `tdah-2026.service` (:8001,
`Environment=TAG_FILTER=sommet-tdah-2026`), `kb-agent.service` (:5000),
`kb-mcp.service` (:8002, FastMCP), `cloudflared-sevend.service` (tunnel), and
`topdown-shooter.service` (:8080, Caddy file-server over
`/root/topdown-shooter/apps/client/dist`), and `stream.service` (:8004, video
file server over `/root/stream-media`). Restart:
`systemctl restart kb-stream tdah-2026 cloudflared-sevend`. Re-discover IDs via
the API rather than trusting hardcoded values.

Stable IDs (re-verify before any write): account
`fe3bc21ebd381f6c0c35620d0b2aee19`, zone sevend.io
`3f41e7a9f98d2dd5ef92ce782adf0b2c`, tunnel `sevend-io-stream` =
`d7845cc0-00f8-49e9-ae7f-c97f48699303`.

UFW on this VPS is DROP-by-default (only 22/tcp + tailscale0 allowed) — 80/443 are
blocked, so a NEW service NEVER takes the A-record + direct-port + Caddy/ACME
route. Publish the container on host loopback (`127.0.0.1:PORT:PORT`, no public
port) and add the hostname to this shared tunnel instead; HTTPS/WSS terminate at
Cloudflare's edge. A handoff that prescribes A-record + bundled Caddy is written
against an assumed open firewall — verify `ufw status` and the existing tunnel
before following it literally.

**Self-hosted box: do Cloudflare ops via the raw API with `CLOUDFLARE_API_TOKEN`**
(in `/root/.hermes/.env`). The hosted `_mcp` connector routes through Nous's cloud
(not appropriate for a self-hosted Hermes), and the LOCAL MCP server's OAuth
callback is `127.0.0.1`, which can't complete from a remote browser — so neither
MCP path is usable here; the curl examples in this skill are the way.

**Pitfall — venv inherits the Hermes base env:** `/root/stream/venv` was created
from the Hermes base venv, so `pip install X` sees X as "already satisfied" in the
base env and does NOT install it into the venv's site-packages. The app then runs
fine from your shell (base site-packages on `sys.path`) but fails under systemd
(`ModuleNotFoundError`) because systemd has a clean env. ALWAYS install new deps
with `pip install --ignore-installed X` and verify with `ls venv/lib/python3.14/site-packages/`.
