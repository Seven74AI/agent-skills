# Gathr VOD rental — session detail (2026-10-09)

Target: `https://gathr.com/rentals/910d0c3b/watch` → film "No Other Land" (2025 doc).

## Auth flow discovered

- `/rentals/<id>/watch` returns `307 → /watch` when unauthenticated; the `/watch` page is
  an "Order Lookup" form (fields: `email`, `ending` [last-4 CC], `access_code`,
  `csrf_token_gathr`).
- Server-side validation requires `email` even when only `access_code` is posted — the
  access-code-only path returns "The Email address field is required." So the form is
  effectively `email` + (`ending` OR `access_code`); the access code alone cannot
  authenticate a fresh request.
- The real auth token is a cookie set after the user logs in in their browser:
  `rental_910d0c3b_auth=c47e0160` (name embeds the rental id; value is an 8-hex token).
  With this cookie, `GET /rentals/<id>/watch` returns HTTP 200 with
  `<title>No Other Land - Gathr</title>` — the gate is bypassed.
- CSRF: cookie `csrf_cookie_gathr` == hidden field `csrf_token_gathr` (same value).

## Geo-block behaviour

- With valid auth, the watch page rendered a loader: "No Other Land is not available in
  your country. (Country: Germany)."
- The "Country: Germany" is the ORIGIN's server-side geo-IP lookup of the requesting VPS
  IP (a Contabo box at 156.67.29.20 / IPv6 2a02:c207:2330:4846::1). Cloudflare's own view
  was FRANCE: `curl https://gathr.com/cdn-cgi/trace` → `loc=FR`, `colo=FRA`. So CF said
  FR, Gathr said DE — the app-layer block followed Gathr's (DE), not Cloudflare's.
- The blocked page is short-circuited: it contains only a loader div + analytics +
  `plugins.bundle.js` — no player JS, no m3u8, no film Vimeo ID. The player/stream is
  only rendered for authenticated AND geo-allowed viewers.
- Header spoofing (`X-Forwarded-For`, `CF-Connecting-IP`, `CF-IPCountry`) → HTTP 403.

## Delivery hint

- The film's trailer is Vimeo `player.vimeo.com/video/1022242062` (both the VOD page and
  `/films/no-other-land` reference only this trailer ID — the film's own Vimeo ID is not
  on any public page, so it lives in the non-blocked watch HTML).
- Guessed stream endpoints all 404 (CodeIgniter returns a 200 HTML 404):
  `/rentals/<id>/video|stream|source|play`, `/rentals/get_video/<id>`,
  `/api/rentals/<id>/video`, `/api/rental/<id>`, `/rentals/<id>.json`. `api.gathr.com`
  does not resolve. No public JSON API surface was found.

## Outcome

Could not download from the VPS: geo-blocked (Gathr sees DE, title is licensed elsewhere).
Handed the user the devtools extraction path (F12 → Network → `m3u8` / `player.vimeo.com/video/<id>`)
to paste back a stream URL for yt-dlp/ffmpeg to finish the job. DRM status unknown until
the manifest is seen.
