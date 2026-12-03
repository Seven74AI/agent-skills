---
name: streaming-video-download
provenance: ours
description: Download or extract video from streaming / VOD rental sites (order-gated rentals, HLS/m3u8, Vimeo embeds). Use when the user asks to save, download, or rip a video from a watch link, rental, screening, or streaming page — "can you download this video", "save this and give me a link".
---

# Streaming / VOD video download

Reusable playbook for the "save this video from a rental/watch page" class of task.
The deliverable is a real file on disk plus an honest verdict on whether a download is
even possible — never a fabricated link.

## Golden workflow

1. **Identify what the page actually is before touching media.** Fetch the URL and read
   the HTML title / body. A watch URL often redirects (307) to a gate or a lookup page.
2. **Find the real auth token — it's usually a cookie, not the form.** VOD rental sites
   gate behind an "Order Lookup" form (email + last-4-CC OR access code), but the form's
   server validation is frequently stricter than the UI suggests (e.g. it still demands
   `email` even when you submit only the access code). The actual session token is a
   cookie set after a successful login/access-code entry, named like
   `rental_<rental_id>_auth=<hex>`. Ask the user to export their cookies for the site
   (browser → "Netscape cookie file") — that single cookie bypasses the whole form.
3. **Keep a curl cookie jar.** `curl -s -c jar.txt -b jar.txt <url>` persists the session
   + CSRF across the redirect chain. CSRF pattern: the cookie `csrf_cookie_<domain>` value
   is posted back as form field `csrf_token_<domain>`.
4. **Diagnose geo-blocking with TWO independent sources — they can disagree.** A page may
   render "not available in your country (Country: X)". Find where "X" comes from:
   - Cloudflare's view: `curl https://<host>/cdn-cgi/trace` → `loc=` field (and the
     `cf-ray` tail like `-FRA` for the edge colo).
   - The origin's own server-side geo-IP DB (MaxMind etc.) — this is what actually drives
     app-layer geo-blocking, and it can differ from Cloudflare (datacenter IPs like
     Contabo are often mis-geolocated as the vendor's home country, e.g. Germany).
   - Check both before concluding where a request "is" or whether a VPN would help.
5. **Expect the player/stream URL to exist ONLY for authenticated + geo-allowed viewers.**
   A geo-blocked page is short-circuited server-side to just a loader message — no player
   JS, no m3u8, no video ID. Do NOT waste time grepping a blocked page for the stream.
6. **Look for the delivery mechanism.** If the trailer is a Vimeo embed
   (`player.vimeo.com/video/<id>`), the film is almost certainly Vimeo-hosted too
   (domain-restricted + signed URL) and its own Vimeo ID lives in the non-blocked HTML,
   not on any public page. Otherwise expect HLS (`.m3u8`) or DASH.
7. **Extract → download → verify.** Once you have the real stream URL / Vimeo ID, fetch it
   with `yt-dlp` (HLS/Vimeo, honors signed URLs + referer) or `ffmpeg`. Verify the output
   file is non-empty and plays (`ffprobe`).

## Pitfalls

- **Spoofing geo headers does not work.** Sending `X-Forwarded-For`, `CF-Connecting-IP`,
  or `CF-IPCountry` to a Cloudflare-fronted origin returns 403 — Cloudflare overwrites
  these and rejects tampering. Geo-block bypass needs a real proxy/VPN, not headers.
- **The access code alone may not authenticate.** If a POST of the access code returns a
  validation error ("email required"), stop fighting the form — get the user's auth cookie
  instead.
- **DRM is only knowable at the stream URL.** Widevine/FairPlay-protected streams cannot
  be directly downloaded (screen-record only). You cannot tell plain HLS from DRM until
  you see the actual manifest — state this clearly rather than guessing.
- **Never fabricate a download link.** If you're geo-blocked or can't reach the stream,
  say so and hand the user the exact self-service path (see below) instead of inventing a
  URL you never produced.

## YouTube (yt-dlp)

Public YouTube from a datacenter IP triggers the bot-check ("Sign in to confirm you're not a bot") on EVERY player client (`web`, `android`, `ios`, `tv_embedded`, `mweb`). Player-client flags do not bypass it — only a logged-in cookie session does.

- **A cookie file only helps if it carries first-party auth tokens** — `SID`, `HSID`, `SSID`, `APISID`, `SAPISID`, `LOGIN_INFO`, `__Secure-1PSID`, `__Secure-3PSID`. A Netscape export with only `__Secure-3P*` / `VISITOR_*` / `CONSENT` cookies is anonymous and the bot-check persists. Ask the user to export cookies from a logged-in browser, then `yt-dlp --cookies file.txt`.
- **iPhone can't play AV1.** `av01` formats fail on iOS; download `avc1` (H.264) explicitly: `-f 'bestvideo[ext=mp4][vcodec^=avc1][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4]' --merge-output-format mp4` (720p: `-f "136+140/18"`).
- **Verify codec after merge, not just size** — `ffprobe` must report `codec_name=h264`; the "best" auto-pick is often AV1.
- **iOS plays .mp4 inline — to force a download prompt, serve with `Content-Disposition: attachment`.** `?dl=` query hacks don't work on iOS. A Range-capable origin (206 responses) is also required for streaming/seek.

## Honest handoff when you're blocked

If the box can't reach the stream (geo/DRM/no proxy), give the user the extraction path
so they can pull the URL from their own browser and paste it back for you to finish:

- Open the watch page in Chrome → F12 → Network tab → refresh and hit play.
- Filter for `m3u8` (or look for a `player.vimeo.com/video/XXXXXXXX` iframe).
- Copy that URL / Vimeo ID and send it; you then fetch it with yt-dlp/ffmpeg.

## Verification checklist

- Confirm the page title matches the intended film before doing any download work.
- Confirm the saved file is non-empty and `ffprobe` reports a plausible duration.
- Report the absolute path of the saved file; state format/resolution/DRM status honestly.

See `references/gathr-vod.md` for the Gathr-specific session detail (cookie names,
endpoints, exact geo-block behaviour).
