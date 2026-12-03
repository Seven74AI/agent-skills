---
name: kb-agent
provenance: agent-created
description: "Use when working on the kb-agent ingestion pipeline."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [kb-agent, ingestion, knowledge-base, pipeline, storage]
    related_skills: [llm-client-integration]
---

# KB Agent (ingestion pipeline)

`/root/kb-agent` — the Python KB ingestion pipeline (replaces the retired Hermes
`knowledge-base` skill + kanban board). Deployed as `kb-agent.service` (async
consumer polling `data/agent.db`) + `kb-mcp.service` (MCP server, port 8002).

## When to Use

Any change to the kb-agent codebase: add a content type or pipeline, extend
frontmatter, wire the ingest/batch flow, or migrate a legacy ingestion path.

## Deploy: merged code needs a service restart

`bulk_import`/`submit_url`/`run_batch` run IN-PROCESS in `kb-mcp.service`, and the
consumer runs in `kb-agent.service` — both import `agent.*` once at startup. A
merged detection/pipeline fix does NOT apply to live bulk imports until
`systemctl restart kb-mcp kb-agent` (only `run_batch`'s detached `batch_ingest.py`
subprocess sees the fresh working tree, because it spawns a new process). After
merging a routing/detection/pipeline change, restart both services, then re-queue
the affected URLs.

## Routing — one registry

A URL resolves content type → step list via a SINGLE registry. Adding a content
type means registering a pipeline plus any new step fns:

- `agent/pipelines/<module>.py` → `register_pipeline(...)`: content_type →
  `Step(name, fn, on_error)` (consumer resolves the name to a function).

Enqueue step names derive from the SAME registry via
`agent.pipelines.get_pipeline_names(content_type, platform)` (subtype→platform→
web fallback). There is no parallel string list — do not hand-maintain one. A type not
registered fails LOUD (`get_pipeline` returns `None`; the consumer raises
`No pipeline registered for content_type=...`) — no silent web fallback (that
used to run Firecrawl on a mis-routed video/book task). `get_pipeline_names`
still falls back to the platform.

The registry is populated by MODULE-IMPORT side effects: `register_pipeline`
runs when each `agent/pipelines/<module>.py` is imported (the consumer imports
all at startup). `get_pipeline` / `get_pipeline_names` auto-import via
`import_all_pipelines()` guarded by a dedicated `_all_imported` flag — never
`if not PIPELINES:`, since a direct submodule import (a test importing
`agent.pipelines.instagram`) partially populates the registry and the empty-check
then skips the rest, returning empty step lists.

Templates are per-content-type (web = deep-treatment, bunny_stream = French
TDAH, books = book prompt, …). A synthesize-only path reuses the content-type's
synthesize step, skipping download/transcribe.

URL normalization: Instagram/Threads put the post id in the path, so their query
strings are mostly tracking noise. `detection.normalize_url` strips ONLY tracking
params (`igsh`/`igsi`/`rpxt`/`xmt`/`slof`/`si`/`utm_*`) and keeps semantic params.
`comment_id` is semantic — a comment deep-link means the user wants the comment
AND its parent, so it must survive rather than collapse to the parent post.
YouTube keeps `?v=` (the identity). Apply `normalize_url` where the URL is STORED
(`submit_ingest`/`submit_routed`), not only in detection.

`detect_platform` regex is `threads\.(net|com)/(@|share/)` — both `@handle/post`
and `/share/` short links resolve to `threads`. Detection curls must pass `-L`
(share links redirect; without it the fetch returns an empty body and
`video_versions` is missed, so a video share link classifies as text).

Subtype routing: threads resolves deterministically — a NON-NULL `video_versions`
array IS the whole answer (video vs text), so threads never calls Jev (an
LLM misread this exact binary signal once when fed a truncated page). Only the
genuinely fuzzy tail (substack/mega/web) goes to Jev (`route_jev`, OpenRouter
decisions API), and it sends the FULL fetched content. Never reintroduce a
`content[:1500]` truncation there — that truncation was the bug that hid
`video_versions` deep in a ~1MB Threads payload and misclassified video as text.
Full-page Jev is cheap (~$0.01 per ~900KB; `typesafe/jev-router` has a 1M-token
context) and the httpx timeout is 90s.

Deterministic-first is the rule: binary signals (`video_versions`, `comment_id`,
URL path, file extensions) → grep, free + exact. Fuzzy judgment (is this substack
page primarily text/video/image; what's inside a `.zip`) → Jev with full content.
Don't send Jev to a binary-signal fight — it is worse there, not better.

The video signal is NULL-AWARE: test for the key followed by an array bracket
(`re.search(r'"video_versions"\s*:\s*\[', html)`), never the bare substring
`'video_versions' in html`. A Threads payload repeats the key as
`"video_versions": null` for every non-video field, so the substring is a false
positive that routes a text post to the video pipeline (download then fails
"No video URL"). Same for `_extract_json_array_after_key`: skip `null`
occurrences and return the first array with content — the first `video_versions`
on a real video post is `null`, the real array comes later.

The same first-occurrence trap hits the author: `_extract_author` must parse the
post's `permalink` field (`"permalink":"...\u0040<username>..."` — `@`
JSON-escaped as `\u0040`), NOT the first `"username"` (that is the logged-in
session user, so every note gets mis-attributed). General rule for Threads
payloads: the first occurrence of a repeated field is the session-user/null
variant — find the post's OWN field (non-null `video_versions` array, `permalink`
author), never the first match.

Synthesis LLMs wrap the YAML frontmatter in a ```yaml fence AND use the fence in
place of the opening `---` delimiter, breaking the frontmatter parser + quality
gate. Run every raw-output synthesize step through `video_common.strip_code_fence`
before writing the note, and make `strip_code_fence` restore BOTH delimiters:
strip the fence, prepend `---\n` if the note no longer starts with `---`, AND
insert a closing `---` before the first `#` heading if none exists. The LLM omits
each delimiter independently — the opening one (fence-instead-of-`---`) and the
closing one (`---\n…yaml…\n\n# title` with no terminator). Stripping only the fence
leaves `date:...` with no opening delimiter — still broken frontmatter; and a
missing CLOSING `---` is invisible at a glance but makes the reader's frontmatter
parser skip the whole block, dropping `date` so the note sorts to the bottom of
the catalog.

`bunny_stream` (TDAH) was the last synthesize step NOT wired through
`strip_code_fence`; its ```yaml fence leaves the note's `tags` EMPTY, and a
TAG_FILTER reader (`TAG_FILTER=sommet-tdah-2026`) excludes a note with empty tags
ENTIRELY — missing from the catalog, not just undated. When adding a new content
type, wire its synthesize step through `strip_code_fence` from the start; a
note that vanishes from a tag-filtered instance is the tell.

Separately, the synth LLM emits a literal `# Title` / `## Title` heading with the
real title as a following paragraph, not `# <actual title>`. Normalize the title
to an H1 carrying the actual text: the reader takes the note title from the first
`# ` H1, so a literal `# Title` makes it show the word "Title" and a `## Title`
(no H1) falls back to the slug. Check the note's first heading after synthesis —
the instagram_reel notes are the known offender. The same synthesis can also emit
SECTION headings as H1 (`# Summary`, `# Key Points`) instead of `## ` — convert
every `# ` heading after the first (the title) to `## `, since a note whose
sections are H1 shows no recognizable `##` sections to the reader/gate.

Quality gates must match the note template the prompt actually emits. Threads
video notes are short-form (Summary / Key Points / Full Transcript / Context /
Critical Analysis / Reliability) with NO `## Concepts` section, so running them
through the YouTube gate (`quality_gate_youtube` = concepts≥3 + key points≥8)
fails every note. Use `quality_gate_threads_video` (key points ≥
`threads_video_min_key_points`). Reusing a richer content type's gate is the
failure mode — a gate must check the sections that content type emits. Gate
routing that branches on `content_type` must also match the `_synthesize`
variants: a synthesize-only re-run registers the content type as
`<type>_synthesize` (e.g. `instagram_reel_synthesize`), so a check for
`content_type == "instagram_reel"` misses it and the reel falls through to the
carousel branch ("Missing Slide-by-Slide Analysis" on every reel). Route the
base type and its `_synthesize` twin to the SAME gate.

Quote counting must handle BOTH `> quote` and `- > quote` (bullet + blockquote)
line shapes. The web/text notes emit `- > quote`, and a counter that only matches
`line.strip().startswith("> ")` reports 0 quotes and fails a note that visibly has
quotes — strip a leading `- `/`* ` bullet before testing for `> `.

`retry_task` re-runs only the FAILED step. The quality-gate step reads the note
already on disk, so fixing the synthesize code does NOT retro-fix notes written
with the old code — fix the notes on disk (strip fence, restore `---`, correct
author), THEN retry. Re-retrying against the untouched on-disk note just fails
again on the same content.

`tests/test_regression_real_cases.py` encodes the real URLs + payload shapes that
failed in the wild (null-vs-array video, share-link routing, comment_id
preservation, shortcode decode). When a detection/extraction fix lands, add its
case there — it is the cheap guard against reintroduction. Frame each new case as a HAPPY-PATH assertion on a REAL fixture (a real URL/payload/note shape, not a synthetic minimal one): assert the correct behavior and name it `test_<thing>_accepts_valid_note`, never `..._not_misdetected` / `..._restores_missing_X` or an explicit regression guard. The user wants happy-path tests from real use cases — the failure narrative is noise once the thing works.

A new step helper that shells out via `subprocess.run` (e.g. `ensure_h264`) breaks
every existing test that `@patch("subprocess.run")` — the mock intercepts the
helper's own ffprobe/ffmpeg calls and makes it believe a transcode succeeded
(returning a `_h264` path that the assertion never expected). In those tests,
patch the helper itself to a no-op instead:
`@patch("agent.pipelines.<module>.ensure_h264", side_effect=lambda p: p)` — the
step under test is the download/extract, not the codec normalization.

The threads VIDEO pipeline has no `extract_text` step, so `step_threads_detect`
must itself write author/captions/`is_reply`/parent_context to the raw metadata
file — otherwise a video reply drops both its author and its parent.

Post description (caption) is a first-class source, not optional context.
Music-only Instagram reels and many Threads videos carry their substantive
content in the caption, not the audio — a transcript-only synthesis of a
music-only reel emits an empty "No Transcript Content Available" note. The reel
synthesize step must FETCH the caption (yt-dlp `--print %(description)s`, degrade
to "" on any failure — stale cookies/private post/timeout) and the Threads video
synthesize step must read `captions` from the raw metadata and forward it to the
LLM as "POST CAPTION / DESCRIPTION", for BOTH music-only and normal reels. The
threads video path already stores `captions` in the raw file; it just was never
passed to the prompt. Music-only detection (`_is_music_only`, transcript chars
< 50) is the signal that the caption is the PRIMARY content.

Instagram anti-ban: every yt-dlp call (download, metadata, caption fetch) must
reuse `IGDL_RATE_FLAGS` (`--sleep-requests 3 --sleep-interval 5
--max-sleep-interval 15 --limit-rate 2M`) — an un-throttled yt-dlp invocation
hits Instagram at full speed and risks a ban, worse on a fresh low-trust account.
Video work is already serialized (`video_semaphore = 1`, one download at a
time). `_validate_ig_cookies` refuses to run without a `sessionid` in the cookie
file; a missing/rotated sessionid makes Instagram return 302/empty responses, so
the caption fetch silently degrades to "" — re-export cookies (with sessionid)
before re-queueing caption-dependent content.

YouTube bot-check (`LOGIN_REQUIRED` / "Sign in to confirm you're not a bot") on
yt-dlp = stale/incomplete `yt_cookies.txt`, not a code bug. A partial cookie
export is missing the auth tokens (`SAPISID`, `HSID`, `SSID`) that prove a
logged-in session, so YouTube gates the video stream and yt-dlp degrades to
audio-only (`.webm`/opus) or refuses outright. Check the cookie file for
`SAPISID` `HSID` `SSID` `__Secure-3PAPISID` `__Secure-3PSID` before retrying;
the fix is a fresh export via the `/upload-cookies` dashboard. Archive-side
symptom: a `.webm` that is audio-only (opus, no video stream) was likely
bot-gated at download time, not a genuinely video-less source — re-fetch with
fresh cookies before concluding the source has no video.

Passing the caption to the LLM is NOT enough — the LLM may paraphrase it away.
The note template must also REQUIRE a verbatim `## Post Description` section
(the caption text in a `>` blockquote, or "No post description." if none), for
reels (music-only AND normal) and Threads video alike. "Always pass the caption"
means both feed it to the prompt AND render it verbatim in the note — a caption
that only reaches the prompt but not the note is lost content.

Video codec must be browser-safe. Instagram, Threads, AND YouTube can serve
video as VP9/HEVC, and browsers — Safari especially — cannot play it. Three
distinct failure shapes, three pipelines:
- Instagram/Threads: yt-dlp's default "best" picks the higher-bitrate VP9 DASH
  stream over the H.264 progressive one, producing VP9-in-`.mp4` (broken in
  every browser).
- YouTube: `youtube.py` used `-f ...vcodec^=vp9...+acodec^=opus` +
  `--merge-output-format webm`, producing VP9+Opus `.webm` (Chrome/Firefox play
  it; Safari does not). Fix the format selection, not just the codec: prefer
  `bestvideo[height<=720][vcodec^=avc1]+bestaudio[acodec^=mp4a]/...`,
  `--merge-output-format mp4`, and a `.mp4` output path (update the synth prompt
  update the synth prompt and the storage-upload step's hardcoded `.webm`/`.mp4` together — they reference
  the same slug).
After download, run `video_common.ensure_h264` (ffprobe the codec; transcode to
libx264 if not h264/avc1; return the original on any probe/transcode failure so
a codec mismatch never blocks ingestion) in EVERY video download step — instagram
reel, threads video, AND youtube — before upload to object storage; it is the fallback
for videos that only offer VP9/AV1 at the chosen height. When a video won't
load, verify the archived object's CODEC with ffprobe, not just its existence —
the object can be present (`video/mp4`) and still unplayable.

To audit the archive for unplayable videos: `mc ls --recursive --json
tigris/kb-knowledge-base/{prefix}/` returns keys RELATIVE to the prefix (the bare
filename — no `reels/`/`videos/`), so rebuild the full path as `{prefix}/{key}`
or every `mc cp` fails "object not found". ffprobe needs SEEKABLE input —
`mc cat | ffprobe -` returns `probe-failed` for every file (the moov atom is
usually at the END of the file); download the object (`mc cp` to a temp file)
then ffprobe the file. Repairing existing objects: transcode, then re-upload to
the SAME `.mp4` key via the `tigris` mc alias (or `config.storage_alias`). A `.webm`→`.mp4` conversion is a NEW key, which then
requires updating the note's `source_files.video` URL in the vault (grep the
vault for the `.webm` URL and swap the extension), then push the vault. For re-encoding MANY videos at once (hours of footage), use a Modal A10 + NVENC one-shot job — see `references/video-reencode.md`.

## Verify, don't claim

After fixing notes/frontmatter, verify against the LIVE reader, not just the
filesystem: `curl -s http://127.0.0.1:8000/api/catalog` and sort date-desc to see
what actually sits at the top (a note whose closing `---` is missing parses to no
date and silently sorts to the bottom of the catalog). "Check the last N notes for
errors" means READ each note individually — enumerate frontmatter + title +
section headings + content for every one, then open the flagged files and inspect
the actual body. A mechanical regex scan that only flags a few patterns is not a
one-by-one review; do not claim it as one.

Re-verify a patched Python module in a FRESH process (terminal `python -c`, not
the execute_code kernel) — the kernel caches imported modules across calls, so a
re-run silently executes the OLD code and a "still wrong" read is a stale import,
not a real result.

## Frontmatter

Canonical schema uses `source_files:` with semantic keys (`raw`/`text`/`video`/
`audio`/`transcript`/`epub`/`pdf`), never a flat `minio:`. See
`docs/decisions/002-note-frontmatter-schema.md`.

`date` is the SYNTHESIS time (`datetime.now()` in the synth prompt), not the
content's publish date. A batch that runs past midnight splits across two days,
and the date-desc-sorted reader scatters the notes — the later-dated few sit at
the top while the rest bury among same-day older notes. After a batch, check the
catalog's date distribution and normalize a split batch to a single day so they
group together.

Two archival models:
- **Source-archival** (video types: youtube, bunny_stream, instagram_reel,
  threads_video) — `video:` (`videos/{slug}.{ext}`) + `transcript:`
  (`transcripts/{slug}.json`). Synth prompts write these paths directly;
  `archival.write_source_files_block` fills the real URLs.
- **Note/raw-archival** (web, books, instagram_post, threads_text) —  `raw:`/
  `text:` filled by the full pipeline's `storage_upload` step.

Never leave an unfilled placeholder in a note template — the LLM copies it
verbatim into every note (and paraphrases it inconsistently). The template
carried `- Raw source archived: \`minio:\` URL (see frontmatter)` in its Sources
section, and no step replaced it, so notes shipped the literal boilerplate
(the LLM even drifted it to "pending archival step"). `step_storage_upload` fills
ONLY the frontmatter `source_files.raw` field. Rule: either delete a placeholder
from the template/prompt, or fill it in the archival step with a deterministic
`re.sub` anchored on a stable heading (e.g. insert before `## See Also`) — do
NOT rely on the LLM to reproduce a fillable marker, it drifts.

## Batch ingestion — cost over latency

- `submit_ingest` → durable `ingest_queue` table; nothing runs at submit time.
- MCP `ingest_playlist` expands a YouTube playlist and queues each video.
  `submit_routed` is the single router: video → `submit_ingest`, else `submit_url`.
- **No vault dedup on the ingest path.** Only `submit_url` vault-dedups
  (`plan_submission` → `dedup_check`, greps `source_url: <url>` in the vault).
  `submit_ingest` and the batch collector (dispatches with `ignore_dedup=True`)
  skip it — so `ingest_playlist` re-queues already-ingested videos and
  re-transcribes them. Re-queueing an already-ingested link: webhook `/submit` →
  `skipped` (vault grep hits); `submit_ingest` → `queue_ingest` dedups by URL
  (returns the existing id, `duplicate: true`) but does NOT reset status, so a
  `dispatched`/`failed` item stays put and the batch skips it; only
  `ignore_dedup=True` creates a fresh task that re-runs the pipeline and
  OVERWRITES the existing note (same slug). To ingest only the NEW items from a playlist: expand it
  (`env -u PYTHONPATH <venv>/bin/yt-dlp --flat-playlist --print "%(id)s" <url>`),
  diff the IDs against existing `source_url`s in the vault, queue only the
  missing ones (`bulk_import` or `ingest` per URL).
- `scripts/batch_ingest.py` (nightly collector) reads `ingest_queue`; video →
  synthesize-only when a `{type}_synthesize` variant exists. `scripts/batch_transcribe.py`
  is the Modal transcription utility (ONE run per batch, per-type language/hotwords).
- `dispatch_synthesize(url, config, conn, content_type=..., slug=...)` creates a
  synthesize-only task (for collectors that already downloaded + transcribed).
- Trigger the batch via MCP `run_batch` (detached, logs `data/batch_manual.log`)
  or `hermes cron run <id>` — never bare-hand-run `python3 scripts/batch_ingest.py`
  (`batch_ingest.py` has NO lock of its own; the lock lives in the MCP wrapper).
  If the MCP tool is not callable from the current toolset, replicate `run_batch`
  instead of skipping the lock: `acquire(cfg)` →
  `subprocess.Popen([sys.executable, "scripts/batch_ingest.py"], start_new_session=True)`
  → `release(cfg)` (from `agent.core.batch_lock`).
- Concurrent runs are fine via per-item claiming: `claim_ingest_items` (atomic
  queued → downloading) grabs a disjoint set per run; `recover_stale_ingest`
  resets items stuck in-flight >2h back to queued. Per-run staging dirs
  `/tmp/batch_{videos,out}/run_<id>/...`.
- `main()`'s `failed`/`dispatched` summary counters only accumulate from
  `_process_videos` (standalone) + the non-video loop — the embedded-media
  handlers (`_process_embedded_images`/`_process_embedded_videos`) update item
  statuses but not the counters, so the final `DONE: N processed (x failed, y
  dispatched)` line silently undercounts media. Wire a new handler's counts into
  the summary, or the number lies.
- Storage seam: notes store object KEYS (`videos/x.mp4`), never absolute URLs —
  `write_source_files_block` emits keys and `upload_object` returns the
  bucket-stripped key (`dest.split("/",1)[1]`). Backend is S3-compatible Tigris
  via the `mc` CLI, driven by two Config fields: `storage_alias` (env
  `STORAGE_ALIAS`, default `tigris`) and `storage_bucket` (env `STORAGE_BUCKET`,
  fallback `MINIO_BUCKET`; live = `kb-knowledge-base`). The code is
  storage-agnostic (`upload_object`, `step_storage_upload`/`step_ig_storage_upload`/
  `step_threads_storage_upload`, `CONTENT_TYPE_TO_STORAGE_FOLDER`) — no MinIO
  identifiers remain (PR #202). Registered step names were migrated from
  `*_minio_upload` by `_migrate_step_names_minio_to_storage` (idempotent
  `UPDATE task_steps`); a code-only rename strands in-flight rows.
- `upload_object` runs `mc cp <file> {config.storage_alias}/{config.storage_bucket}/{dest}`.
  The old MinIO/Tailscale backend is retired; the full mirror→migrate→cutover
  history is in `references/storage-migration.md`. The repo is public — keep any
  endpoint/credential out of tracked files.
- `tags` arg (comma-separated) → `append_note_tags` (archival.py) appends to the
  note's `tags:` frontmatter; anchor `^[ \t]*tags:` and insert when absent.
- Failure visibility: `agent/notify.py` (Telegram) alerts consumer failed/paused;
  `batch_runs` table + 08:00 digest; `/dashboard` shows ingest_queue + errors.
- MCP tools: full list + worked example in `references/mcp.md`.

## Instagram comment deep-links

- A `?comment_id=` URL routes to `instagram_comment` (detection checks
  `comment_id` in the URL before platform resolution). Fetch via
  `www.instagram.com/api/v1/media/{media_id}/comments/?can_support_threading=true`
  with `sessionid` cookie + `x-ig-app-id: 936619743392459` + `x-csrftoken` +
  Android app UA. `i.instagram.com` returns a fail envelope — use
  `www.instagram.com`. The parent caption rides the SAME response (`caption`
  field), so one call yields comment + parent. Shortcode → numeric media id:
  base-64 decode over `A-Za-z0-9-_` (yt-dlp's `%(id)s` gives the shortcode, NOT
  the numeric media id).

## Watch sources (recurring discovery)

- `watch_sources` table + `register_watch_source`/`poll_all_due_sources`/
  `run_watch_scheduler` (`agent/core/watch_source.py`) + MCP `watch_source` tool.
- Consumer runs the scheduler in-process (`watch_scheduler_enabled: true`),
  polling 60s → `submit_routed`.
- TDAH summit is a watch source (terragrandir page, daily cadence).
- One canonical collector per source page. A generic watch source and a
  dedicated collector (e.g. `tdah_daily_check.py`) both watching terragrandir
  produce INCONSISTENT SLUGS: the watch source goes through `submit_ingest`
  (URL-derived slug `www.terragrandir.com_tdah-adulte-j4-X_`), while the
  dedicated collector calls `dispatch_synthesize` with a clean slug
  (`tdah-adulte-2026-j4-X`). The reader's speaker/program mapping keys off the
  slug's `-jX-` shape, so whichever path produced the URL slug silently loses
  speaker photos + program order. When a dedicated collector exists for a page,
  DELETE the overlapping watch source (or make both emit the SAME slug) — do not
  let two collectors of one source coexist.
- `extract_items_available` strips cards whose `data-open` is in the future
  before matching — so a watch doesn't baseline "coming soon" items.

## Substack embedded media (images + embedded videos)

A Substack article is usually text PLUS embedded media — multiple body images
(charts, screenshots) and embedded YouTube players. The lead image
(`topImage`/og:image) is an irrelevant presentation shot; the CONTENT is in the
body images, so read ALL of them, not just the lead.

- Body images: content images carry a `data-attrs` blob with a plain `src` AND
  `data-component-name="Image2ToDOM"` — that is the reliable content signal.
  Author/channel chrome (headshot, channel logo, banner, avatars, related-post
  thumbnails, subscribe CTAs) has NO `data-attrs src` and NO `Image2ToDOM`; it
  appears only as the URL-encoded CDN form (`substackcdn.com/image/fetch/…
  %2Fpublic%2Fimages%2F…`). Match the `substack-post-media.s3.amazonaws.com/
  public/images/<uuid>_WxH.ext` KEY with a `(?:%2F|/)` slash alternation (a
  plain-URL-only regex drops half the images), then keep content only — gate on
  `Image2ToDOM`/`data-attrs src` presence, falling back to a shape filter (drop
  <400px squares, drop ~1:1 square headshots/logos, drop >3:1 banners) when the
  component name is absent. OCR each kept image (tesseract
  `-l eng+fra+spa+deu+ara`) and append as `## Image N` to the raw markdown BEFORE
  synthesize so the LLM reads them.
- Embedded YouTube: two signals — the iframe `youtube-nocookie.com/embed/<id>`
  and the `data-attrs` `"videoId":"<id>"`. Do NOT download inline: videos are
  batch-processed at night. Enqueue each as `https://www.youtube.com/watch?v=<id>`
  via `submit_ingest` so `batch_ingest.py` downloads + transcribes it like any
  other YouTube submission (the user's standing rule — never process videos
  one-by-one).
- Enqueue from a pipeline step: lazy-import `submit_ingest` and `init_db` INSIDE
  the function (module-level imports circular-import against `agent.pipelines`),
  open a short-lived WAL connection to `config.kb_agent_dir / "data" / "agent.db"`,
  and close it in `finally`.
- The embedded-media step runs on BOTH `substack_text` and `substack_image` (a
  text article carries the charts), ordered firecrawl → cleanup → embedded_media
  → synthesize.

## Substack native video + Rumble — NOT blocked

Native Substack video IS downloadable; the "Mux CDN requires signed JWT" claim
is WRONG. The post JSON carries `post.type == "video"` + `videoUpload.id`; the
public endpoint `/api/v1/video/upload/<id>/src?type=mp4` 307-redirects to a
CloudFront-signed URL (`substackcdn.com/video_upload/…transcoded.mp4?Expires&Signature&Key-Pair-Id`) that Substack's server mints and hands over — no
client-side JWT, no session for public posts (`?type=hls` returns the playlist).
`videoUpload.is_mux`/`mux_playback_id` are `null` (Substack's own CloudFront CDN,
not Mux). yt-dlp ships a `Substack` extractor that drives this endpoint.
`step_substack_video_pause` is built on that wrong assumption — unpause it. A
Substack cookie is needed only for PAYWALLED posts (to see `videoUpload.id`),
not for public video.

Rumble is also yt-dlp-supported (`Rumble`/`RumbleChannel`/`RumbleEmbed`
extractors), but it is NOT YouTube: Rumble sits behind Cloudflare's managed
"Just a moment" challenge, and `cf_clearance` is IP-BOUND — a cookie exported
from the user's browser will NOT clear the 403 from a server/datacenter IP
(Cloudflare re-fires the challenge because the clearance was minted for the
user's home IP). This applies to ANY Cloudflare-protected site: an exported
`cf_clearance` only validates on the IP that passed the challenge.

The working server-side path is Flaresolverr (Docker,
`ghcr.io/flaresolverr/flaresolverr:latest`, port 8191, `--restart unless-stopped`)
— but NOT to hand its cookies to yt-dlp: the fresh clearance is bound to
Flaresolverr's own browser TLS, so yt-dlp still 403s even with that cookie AND
`--impersonate chrome`. Use Flaresolverr to RESOLVE the un-gated CDN URL, then
download that directly:
1. `POST http://localhost:8191/v1` `{"cmd":"request.get","url":"<rumble-url>","maxTimeout":60000}`
   → `solution.response` is the real page. Parse the REAL video id from
   `embedUrl` (`rumble.com/embed/v<id>/`) — the URL slug is a redirect alias and
   does NOT equal the id (`v2y5lfu-...` resolves to `v2vk68c`).
2. Flaresolverr `request.get` `https://rumble.com/embedJS/u3/?request=video&ver=2&v=<id>`
   → the video JSON (wrapped in `<pre>…</pre>`, so strip that wrapper before
   `json.loads`); take `ua.mp4[*].url`.
3. Download a `ua.mp4` URL directly — they live on `*.cdn.rumble.cloud`, which is
   NOT Cloudflare-gated (HTTP 200 `video/mp4`, no cookies). No Rumble cookie is
   needed for this path.

Stealth browsers do NOT auto-solve Rumble's challenge (plain playwright headless
+ a `navigator.webdriver` override leaves `cf_clearance` unminted — the challenge
never completes), so don't burn time there. `--impersonate` also needs `curl_cffi`
installed (`pip install curl_cffi`), but is not enough on its own — the
CDN-resolution flow is the answer. Substack is NOT Cloudflare-gated for public
posts — its cookie (`substack.sid`) only matters for paywalled content.

Implemented: `agent/pipelines/rumble.py` registers `rumble` + `rumble_synthesize`
(FlareSolverr resolve → embedJS → direct CDN download), and `web.py` registers
`substack_video` + `substack_video_synthesize` (public `/api/v1/video/upload/<id>/src`
endpoint) — both reuse the YouTube downstream steps (audio→transcribe→synth→gate→
archive) and are wired into `batch_ingest.VIDEO_DOWNLOAD_STEPS`. `step_substack_embedded_media`
also enqueues embedded Rumble URLs (content_type=rumble).

Deferred synthesis (IMPLEMENTED): a Substack article with embedded media
enqueues each image/video into ingest_queue linked to the parent
(`parent_slug` + `media_kind`), writes `{slug}_media.json`, and raises
StepError(PAUSE) — the deferral signal. `batch_ingest.py` partitions claimed
items on `parent_slug`: images → one Modal VLM batch (`batch_ocr.py`) appended
to the parent's raw.md as `## Image`; videos → download + batch-transcribe,
transcript appended as `## Video Transcript`. After each media item is marked
dispatched, `count_pending_media()` (now `status != 'dispatched'` — failed items
BLOCK, never count as done) drives the done-check; only when ALL siblings are
dispatched does the batch dispatch `substack_{text,image}_synthesize`. A failed
media item requeues next night via `recover_failed_media()` (bounded by an
`attempts` column, 3 tries); after that it stays failed and keeps blocking the
parent until removed/fixed — the all-or-nothing gate the user wants. Plain-text articles
(no media) still synthesize inline. The `ingest_queue.parent_slug`/`media_kind`
columns are auto-added by `_migrate` (add any new column to the CREATE TABLE and
`_migrate` ALTERs existing DBs). Image reading runs Qwen2.5-VL-7B on Modal
(`modal/kb_ocr.py`), never inline tesseract. Image formats: Substack serves
non-image `.bin` assets under the `images/` prefix (filter via `IMAGE_EXTS` in
`_is_content_image`), and real `.heic`/`.avif` images need `pillow-heif` +
`pillow-avif-plugin` in the Modal image (and the batch exts in `main()`).
The format allowlist lives in BOTH the Modal app (`modal/kb_ocr.py` `exts`) AND
the client (`scripts/batch_ocr.py` `IMAGE_EXTS`) — they MUST match, or an image
is staged but never sent to Modal (`no OCR output` → failed, parent blocked).
When changing one, grep the counterpart before merging.
Editing `modal/kb_ocr.py` requires copying to `/root/modal/` AND the next
`modal run` rebuilds the image when deps change.

## Pre-public security (Cursor review)

Fixed (regression-tested):
- **Generated-code injection**: any f-string that embeds a user value into a
  Python script (Playwright `page.goto("{url}")`, instagram.py) is RCE under the
  agent user — always `json.dumps(value)` inside the f-string, never the raw
  value. `json.dumps` output is a valid Python string literal (double-quoted +
  escaped), so it drops in verbatim.
- **`get_note` path traversal**: `agent/core/note.py` built `f"{slug}.md"` from
  the RAW slug alongside the sanitized one, so MCP `get_note(slug="../../…")`
  resolved outside `Knowledge base/`. Sanitize the slug everywhere in path
  construction (`_slug_path`), never the raw slug — and `_slug_path`'s length cap
  must equal `SLUG_MAX_LEN` (they drifted 80 vs 128, which was silently masking a
  long-slug lookup miss).
- **grep flag injection**: `search.py` + `see_also.py` passed user/LLM strings as
  argv to `grep -rl` — a `-`-prefixed query is parsed as an option. Always insert
  `--` before the pattern.

Still open (need user / design decision, not a code change):
- **Cookies in git history** (scrubbed): the session cookies once committed
  under `cookies/*.txt` were purged from ALL history with
  `git filter-repo --invert-paths --path cookies/ --path mcp-venv/`, force-pushed,
  and every stale branch deleted (a stale branch keeps the old commits — and the
  secret — reachable). Session rotation is still on the user; the scrub alone is
  not enough if the old commits leaked before rewriting. Force-push to protected
  `main`: the `allow_force_pushes` REST endpoint 404s ("Branch not found") on
  this repo — DELETE the branch protection, force-push, then re-create it from
  the saved `GET .../protection` JSON. Back up first: `git clone --mirror .
  /tmp/<repo>-backup.git`.
- **No app-level auth — accepted.** webhook + MCP tools are unauthenticated and
  rely on the perimeter: ufw default-deny (only tailscale + SSH) + Cloudflare
  Access service tokens on `mcp.sevend.io`. Verified adequate; do not add app
  auth. Config note: `infra/cloudflare/spec.yaml` maps `mcp.sevend.io →
  127.0.0.1:8000` while the MCP listens on 8002 — confirm the tunnel target if
  the endpoint ever misbehaves.

## Media-gate hardening (fixed)

- `queue_ingest` dedups on `(url, parent_slug)` with a `''` sentinel for
  standalone rows (`UNIQUE(url, parent_slug)`; `_migrate` rebuilds the legacy
  url-only table), so a URL shared by two articles links to EACH parent instead
  of only the first.
- Bulk resume skips `error LIKE '%awaiting media%'` tasks instead of bypassing
  the paused deferral step.

## Python / venv environment

- kb-agent runs on py3.11 via `/usr/local/lib/hermes-agent/venv/bin/python3`.
- Tests/coverage split across TWO venvs. Consumer (`agent/*`) tests run on the
  py3.11 hermes venv, but MCP tests (`test_mcp_auth.py`, `test_mcp_server.py`,
  `test_run_batch_subprocess_log_scrub.py`, the mcp cases in `test_batch_ingest.py`
  / `test_boundary4_error_url_redact.py`) import `agent.mcp.server` → fastmcp. The
  py3.11 hermes venv has fastmcp 4.0.11 but stale mcp 1.26.0 + no `mcp_types`, so
  those tests ERROR on collection (`ModuleNotFoundError: No module named
  'mcp_types'`) and mcp/server.py shows fake 5%/0% coverage. Run the FULL suite in
  mcp-venv (py3.12; fastmcp 4.0.11 + mcp 2.3.0 + mcp-types 2.3.0 — correct):
  `env -u PYTHONPATH mcp-venv/bin/python3 -m pytest --cov=agent --cov-report=term -q`.
  mcp-venv ships no test tooling and no book deps — install there first:
  `env -u PYTHONPATH mcp-venv/bin/pip install pytest pytest-cov pytest-asyncio pymupdf ebooklib beautifulsoup4`.
  A leaked `OBSIDIAN_VAULT_PATH`/`KB_VAULT_PATH` env var makes
  `test_load_config_rejects_retired_ab_vault` NOT raise (env override short-circuits
  the retired-vault guard) — clear both (`env -u OBSIDIAN_VAULT_PATH -u KB_VAULT_PATH`)
  when running config_vault tests.
- yt-dlp resolved via `YTDLP_BIN = shutil.which("yt-dlp") or <venv>/bin/yt-dlp`;
  needs `--remote-components ejs:github` + `--no-update` (both wired). Every
  pipeline that shells out to yt-dlp must use the resolved `YTDLP_BIN`, never the
  bare `"yt-dlp"` string — the MCP server/consumer run without yt-dlp on PATH, so
  a bare string fails `[Errno 2] No such file or directory: 'yt-dlp'`. bulk.py and
  youtube.py resolve it; any new pipeline file must copy that pattern.
- Manual CLI yt-dlp runs need `env -u PYTHONPATH` — the shell leaks Hermes
  py3.14 site-packages into the py3.11 venv and yt-dlp dies on a cffi version
  mismatch without it.
- `curl` cookies flag is `-b`/`--cookie` (singular); `--cookies` (plural) is
  yt-dlp-only and curl rejects it with `option --cookies: is unknown`. A
  `@patch("subprocess.run")` unit test passes right through a wrong shell flag
  (the mock never runs curl), so a shell-flag change must be verified with ONE
  real invocation against a live URL — the real call is what caught this bug.
- Modal app files are tracked in the repo under `modal/` (kb_transcribe.py,
  kb_ocr.py) but `modal run` executes from `/root/modal/` — the CLI workspace
  (`MODAL = "/root/modal"` + `cwd=MODAL` in scripts/batch_*.py). After adding or
  editing a Modal app, copy it to `/root/modal/` or the run fails
  `FileNotFoundError: /root/modal/<app>.py`.
- playwright + its chromium browsers live under the Hermes py3.14 venv
  (`/root/.hermes/installs/.../venv/bin/python3`), NOT the py3.11 project venv —
  a mismatched install surfaces as "Executable doesn't exist at .../chromium_..._shell-<ver>".
  Run playwright with the py3.14 python (`env -u PYTHONPATH <py314> script.py`);
  that venv has NO pip, so install playwright packages into it via the py3.11
  venv's pip or `python -m ensurepip` first.
- The SAME `env -u PYTHONPATH` rule applies to any pip install into a project venv
  (`/root/stream/venv`, this repo's venv, …): the shell's PYTHONPATH points at the
  Hermes install site-packages, so a bare `venv/bin/pip install <pkg>` followed by
  `venv/bin/python -c "import <pkg>"` both PASS against the wrong location while the
  venv itself stays empty — a systemd service (clean env, no PYTHONPATH) then crashes
  `ModuleNotFoundError: No module named '<pkg>'`. Install AND verify with
  `env -u PYTHONPATH`, and confirm the resolved path is under the project venv
  (`<pkg>.__file__`).
- `slugify` MUST preserve the YouTube `?v=ID`; cap length ONCE at the source
  (`SLUG_MAX_LEN = 128`), don't re-truncate downstream.
- Cookies live at `config.cookie_dir` = `/root/kb-agent/cookies`, uploaded via
  the kba.sevend.io `/upload-cookies` route. `ALLOWED_COOKIE_FILES` in
  `agent/webhook.py` is the SINGLE source for BOTH the dashboard `<select>`
  dropdown AND the upload validation — add one dict entry to introduce a new
  cookie type (yt/ig/threads/substack/rumble), then `systemctl restart kb-agent`.
