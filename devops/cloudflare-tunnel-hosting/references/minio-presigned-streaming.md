# MinIO Presigned Streaming

Serve MinIO objects to a browser through a Cloudflare Tunnel + Access gate. The
app issues short-lived presigned URLs; the `<video>` tag streams them with HTTP
Range requests (206). Files must already be H.264/AAC MP4 (browser-playable).

## Video won't play — two distinct causes

1. **moov atom at end of file.** The browser must fetch up to the index before
   it can start; for a 300 MB+ video it looks like it never loads. Detect by
   probing the head: `mc cat <bucket>/<key> | head -c 3000000 > p.mp4` then
   `ffprobe -show_entries format=duration p.mp4` → `moov atom not found` means
   the index is at the tail. Fix WITHOUT re-encoding:
   `ffmpeg -i in.mp4 -c copy -movflags +faststart out.mp4`. Files downloaded
   with `ffmpeg -c copy` from HLS have the moov at the end.
2. **VP9-in-MP4.** Safari can't decode VP9 in an MP4 container (reels symptom).
   Detect with `ffprobe -show_entries stream=codec_name`. Fix = transcode:
   `ffmpeg -i in.mp4 -c:v libx264 -preset veryfast -crf 23 -c:a aac -b:a 128k
   -movflags +faststart out.mp4`. VP9-in-WebM plays in modern Safari; only
   VP9-in-MP4 is broken. A stream-copy `faststart` on an HLS→MP4 file can also
   surface `contradictionary STSC and STCO` (corrupt sample table) — that file
   needs a full re-encode, not just `-c copy`.

## Object key

`source_files.video` is `http://<host>:9000/<bucket>/<object>`. The key is the
path after `:9000/` MINUS the bucket name:

```python
def _object_key(url):
    path = url.split(":9000/", 1)[1]
    if path.startswith(BUCKET + "/"):
        path = path[len(BUCKET) + 1:]
    return path  # "videos/<slug>.mp4", relative to bucket
```

Leaving the bucket name in the key yields a doubled path
(`knowledge-base/videos/...` inside bucket `knowledge-base`) → empty/404 object.

## Presign with no network round-trip

```python
from minio import Minio
client = Minio("media.example.com", access, secret, secure=True, region="us-east-1")
url = client.presigned_get_object(BUCKET, key, expires=timedelta(hours=2))
```

- `region="us-east-1"` is REQUIRED — without it the SDK calls
  `GetBucketLocation` against the endpoint, which routes through the Access gate
  and 403s (the app process carries no Access cookie). Surfaces as
  `minio.error.InvalidResponseError: non-XML response ... 403`.
- Sign for the PUBLIC host the browser reaches (`media.example.com`, no port).
- TTL ≥ 2h so a 60-min video can pause/resume without the URL expiring mid-watch.

## Verify the signature without a browser

```bash
curl -s -o /dev/null -w "%{http_code}\n" -H "Host: media.example.com" \
  -r 0-1048575 "http://localhost:9000/<path>?<query>"
```

Expect `206`. Proves the signature is valid for the public host and that Range
streaming works, independent of the Access layer.

## FastAPI player (minimal single file)

- `GET /` → HTML page via `HTMLResponse` (NOT a bare `str` — that serves
  `text/plain` and shows raw source).
- `GET /api/catalog` → **hybrid catalog**: `list_objects(BUCKET, prefix=p)` for
  each media prefix (`reels/`, `videos/`, `threads/`), deduped by slug (reels
  preferred over `videos/` on duplicate), merged with EVERY vault note so a note
  without a video is still a readable entry. Listing is server-side → localhost
  client; presigning → public host. A note-only catalog misses videos whose
  notes predate `source_files.video` (deprecated `minio:` field).
- **Notes and transcripts are async — and a note is built piece-by-piece.** The
  analytical body (summary, chapters, quotes) is drafted EARLY from the native
  `.vtt` captions + diarization output, so an entry can show `has_note: true`
  with full content while its `transcript`/`text` link still 404s. Only the
  `## Transcription` appendix (a `<!-- TRANSCRIPT_APPENDIX -->` placeholder) and
  the transcript JSON wait for the whisper pass, written at the END of the
  pipeline (download → diarize → transcribe → note → upload). That is expected,
  not a bug — check `hermes kanban --board knowledge-base list` before chasing a
  "missing note" or "dead link".
- **Native `.vtt` captions are a transcript source in their own right.** Ripped
  from the source player during pre-download, they're accurate full-text with
  timestamps — substitute for, or diff against, the whisper output. They lack
  speaker labels, but diarization is a separate step so the two can be merged
  without waiting for whisper.
- `GET /api/play/<slug>` → `{"url": presigned, "title": ...}`; page JS sets
  `video.src = url` and calls `.play()`.

Run with `python -m uvicorn app:app --host 127.0.0.1 --port 8000`.

Playback through a second hostname works: with both hostnames in one
`self_hosted_domains` app, the Access session cookie carries to the media
hostname and presigned `<video>` requests stream fine — no app-side proxy
needed.

## PiP / mini-player (frontend)

Move the video into a fixed mini-player when it scrolls out of view, restore on
scroll-back. Detection is the trap:

- **Observing the video itself loops.** `enterMini` relocates `<video>` into the
  fixed mini-box (always in-view), so the observer immediately reports
  "intersecting" → `exitMini` moves it back → "not intersecting" → loop.
  Disconnecting during mini mode stops it but forces a separate scroll listener
  for scroll-back.
- **Observe a stable sentinel instead** — a 1px marker left in the scroll
  container at the video's original spot. It never moves, so ONE observer drives
  both directions with no disconnect and no listener: sentinel leaves view →
  enter mini; sentinel re-enters (scroll back to top) → exit.
- **Account for the fixed header with `rootMargin`.** A default-root observer
  counts the top 50px under the header as still intersecting, so "out of view"
  fires ~header-height late. `rootMargin: '-50px 0 0 0'` shrinks the viewport by
  the header height.
- **Playback speed** sets `video.playbackRate` (cycle 1→1.25→1.5→2→2.5→3→4×).
  It survives DOM moves and src swaps, but re-apply it after `video.src = url` —
  some browsers reset the rate when a new source loads.

## Fixed bottom control bar (mobile)

A bar of controls (prev/next/speed/copy) should stay pinned, not scroll away
with the detail column. Pin it in the mobile media query only:

- `position:fixed; left:0; right:0; bottom:0; z-index:90` on the bar. On desktop
the bar is already always-visible — the note is its own `overflow-y:auto` scroll
container and the bar sits below it — so a full-width `position:fixed` there
would wrongly span the sidebar too.
- Add `env(safe-area-inset-bottom, 0px)` to the bar's bottom padding, and give
the scroll container matching `padding-bottom` so the last content clears the
bar: `padding:12px 12px calc(60px + env(safe-area-inset-bottom, 0px))`.
- **Raise any fixed floating player above the bar.** A PiP at `bottom:16px`
lands behind a fixed nav; set it to
`bottom: calc(<nav height + gap> + env(safe-area-inset-bottom, 0px))` and bump
the mini-mode scroll padding to match (`30dvh + nav + gap`).
- **`margin-left:auto` on a flex child pins it to the far right** — use it to
place a list/drawer toggle at the end of the bar.
- **Guard `select(i)` against re-selecting the current entry** — `if (i === cur)
  return;` right after the bounds check. Clicking the active list item, a
  same-hash link, or prev/next at a boundary otherwise re-fetches the note and
  restarts playback for no reason.

## In-app source viewer (no `target="_blank"`)

Expose non-video `source_files` (books, articles, transcripts) inside the app
instead of links that open a new tab:

- **Proxy files through the app.** Add `GET /api/raw/{slug}/{subkey}` that
  `get_object`s the MinIO key server-side (localhost client) and returns it with
  a content-type keyed off the extension. Required because the browser cannot
  `fetch` a presigned `media.*` URL from the app's `kb.*` origin (cross-origin,
  no CORS) — but same-origin fetch through the app sidesteps CORS. Embeds
  (`<img>/<audio>/<video>/<iframe>`) are exempt, only `fetch()` is gated.
- **Render by extension.** `txt/md/json/vtt` → return `text/plain` and show in a
  `<pre>`; `pdf` → return `application/pdf` and load in an `<iframe>` (native
  browser viewer); `mobi` has no in-browser renderer — show a fallback
  "open in new tab" link. `epub` → epub.js (see below).
- **Add `ext` to the `/api/files` payload** so the frontend picks the render
  mode from the object extension without re-parsing the presigned URL.
- **Close the response** — `resp.close(); resp.release_conn()` in a `finally`.
  A per-request `get_object` that never closes leaks the MinIO client's
  connection pool.

## EPUB in the browser

Prefer a mature library over a hand-rolled parser — the user is fine adding a
package when it gives the better result. Use **epub.js** (client-side), not
server-side container.xml → OPF → spine extraction:

- Fetch the raw `.epub` through `/api/raw/{slug}/{subkey}` as an `arrayBuffer`,
  then `ePub(buf).renderTo(container, {width:'100%', height:'100%',
  flow:'scrolled-doc', spread:'none'})`. epub.js handles ZIP parsing, CSS,
  pagination, images, and navigation internally.
- **Never inline EPUB images as base64 data URIs server-side.** A map-heavy book
  (300+ images) became a ~50 MB JSON response the browser would not load, when
  the raw EPUB was ~13 MB. Serving the raw bytes and letting epub.js resolve
  resources from its in-memory ZIP is the correct path.
- Load it in `<head>`:
  `<script src="https://cdn.jsdelivr.net/npm/epubjs@0.3.93/dist/epub.min.js"></script>`.
  The CDN fetch works through Access (the browser hits jsdelivr directly). To
  drop the external dependency, download the file and serve it same-origin.
- Prev/next = `rendition.prev()` / `rendition.next()`; progress via
  `rendition.on('relocated', cb)` + `rendition.currentLocation().start.percentage`.
- Give the render container a real height (`flex:1; min-height:0` inside a flex
  column whose parent has a definite height) or epub.js renders nothing.
