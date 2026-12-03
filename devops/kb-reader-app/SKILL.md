---
name: kb-reader-app
provenance: agent-created
description: "Use when editing the KB Reader web app (kb.sevend.io)."
version: 1.0.0
platforms: [linux]
author: NousResearch
license: MIT
metadata:
  hermes:
    tags: [kb-reader, fastapi, self-hosted, web-app]
    related_skills: [knowledge-base, cloudflare-tunnel-hosting]
---

# KB Reader App

## When to Use

Trigger when the user asks to change or fix the KB Reader web app — the video player, PiP, source viewer, EPUB/PDF readers, navigation, or anything at `/root/stream/app.py` / `kb.sevend.io`.

Single-file FastAPI app at `/root/stream/app.py` — serves the Obsidian vault notes + MinIO videos as one UI. Public `https://kb.sevend.io/` (Cloudflare Access), local `http://127.0.0.1:8000/`.

## Ops

- Restart: `systemctl restart kb-stream`, then verify `systemctl is-active kb-stream` AND `curl -s http://127.0.0.1:8000/`.
- The entire frontend (HTML+CSS+JS) is one inline `HTML_PAGE` string in the same file. After editing, extract the inline `<script>` block and `node --check` it before restarting — a JS syntax error 500s the whole page. There is also a tiny theme `<script>` in `<head>`, so extract the MAIN block by matching from `const SUMMIT = __SUMMIT__;` to `</script>` — not the first `<script>` in the file.
- `HTML_PAGE` is a RAW string (`r"""..."""`), not a plain triple-quote. The inline JS uses `\d`/`\s` regex escapes — a non-raw triple-quote makes Python parse those as escape sequences (SyntaxWarning now, SyntaxError later). Keep it raw and write JS regexes as plain `\d` (no double-escaping). Before assuming a raw change is safe, grep the HTML block for any other escape (`\n`, `\t`, `\'`, `\"`, `\\`, `"""` in content) — only `\d`/`\s` are safe to leave. Verify with `python3 -W error::SyntaxWarning -c "import ast; ast.parse(open('app.py').read())"`.
- Deep-link format: `#/slug`. Catalog = notes merged with MinIO videos (`_videos_by_slug`) by slug; dated-first normally, program order when `TAG_FILTER` is set. `_notes_by_slug()` must glob RECURSIVELY (`KB_DIR/**/*.md`), not just `*.md` — YouTube/worker notes live in the `videos/` subfolder, and skipping them leaves them undated (they sort to the bottom as video-only).
- Catalog `date` comes from `_note_meta`, which parses frontmatter ONLY when BOTH `---` delimiters are present (`text.startswith('---')` AND a closing `text.find('\n---', 3)`). A note with only the opening `---` yields `date=''` and sorts to the bottom of the catalog — so "why isn't my new note showing up" is usually a missing closing `---` in the note's frontmatter, not a missing file or a reader bug. Diagnose via the catalog API (check `date` per slug), not by grepping files for a `date:` line; fix on the writer side (kb-agent `strip_code_fence` must emit both delimiters).
  On a TAG_FILTER instance the symptom is stronger: a note whose frontmatter never
  parses (a ```yaml fence instead of the opening `---`) has `tags=[]`, and
  `catalog()` drops it ENTIRELY — absent from the catalog, not merely undated.
  If a filtered instance is missing a note altogether, check the note's first
  line is a real `---`, not a code fence. Catalog `title` comes from the same `_note_meta` parse (`re.search(r"^#\s+(.+)$", ...)`) — the FIRST `# ` H1 line. A literal `# Title` heading (real title as the following paragraph) makes the catalog show the word "Title"; a `## Title` H2 (no H1) falls back to the slug. Diagnose by reading the note's first `#` heading, not the catalog `title` field; fix on the writer side (emit `# <actual title>`). Non-summit default `sortKey='date'` must SYNC the `#sort` `<select>` to `'date'` and hide the meaningless `program` option — otherwise the dropdown shows "Programme" while the list is actually sorted by date (looks broken). Every slug→path lookup must go through a recursive `_note_path()` helper — a bare `os.path.join(KB_DIR, slug + '.md')` only hits the top level and 404s (`note not found` → "note introuvable") for `videos/` notes. Affected: `api_note`, `api_transcript`, `_note_source_files`, `_note_title`, `_known_slugs`.
- Timestamp share link: `#/slug?t=<seconds>`. `slugFromHash()` splits on `?`, `timeFromHash()` parses `[?&]t=(\d+)`. Capture the share time at the TOP of `select()` BEFORE `history.replaceState('#/slug')` — that call strips the `?t=` query, so reading `timeFromHash()` after it returns null and the seek silently never fires.
- The share control is a MODAL (`#share`), not a direct copy: the `#copy` button opens a dialog with a "Commencer à [time]" checkbox + a range slider (0→video duration; fall back to parsing the note's `duration` string when `player.duration` is NaN pre-metadata) and a "Copier le lien" button that builds the link. Bottom nav order is Transcription · Share · Download · Play/Pause · Speed · List.
- Nav control icons are inline SVG (Material glyphs, `fill="currentColor"`, explicit width/height, `style="display:block"`), NOT emoji — the user rejected an emoji share button and wants the mainstream look (Material "share" three-node glyph). The play/pause button flips ▶/⏸ off the `play`/`pause` events.
- Video-scoped controls (`#playpause`, `#speed`, `#download`) toggle `style.display` off `v.has_video` inside `select()` — hidden on note pages with no video; `#transcript-btn`, `#copy`, `#listbtn` stay always-visible.
- Leaving a note page must stop playback: the mobile `#back` handler pauses BOTH `playerEl` and `audioEl`, and `select()`'s no-video branch clears both `src` + pauses — otherwise the hidden `<audio>` keeps playing in the background.
- Download = `/api/download/{slug}` streaming the MinIO object with `Content-Disposition: attachment` via `StreamingResponse` (a generator over `resp.stream(amt=1024*1024)` with `close()`/`release_conn()` in `finally`), NOT `_read_object_bytes` (loads the whole file into RAM). The button just navigates to `/api/download/<slug>`. Add `StreamingResponse` to the fastapi.responses import.
- Media: ALL object access (list/stat/bytes/range/stream/presign) goes through the
  `storage.py` `store` singleton (built at import by `make_storage(...)`), never
  a `Minio(...)` client constructed inline in `app.py`. It returns a `TigrisBackend`
  (boto3, virtual-hosted addressing) when `AWS_ENDPOINT_URL_S3=https://fly.storage.tigris.dev`
  is set in `.env` (+ `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`/`BUCKET_NAME`), else a
  `MinioBackend` (list `localhost:9000`, presign `media.sevend.io`). `_videos_by_slug`,
  `api_download`, `_read_object_bytes`, the epub range reader, and `presign()` all call
  `store.*`. A new backend must implement the same six methods (list_objects/stat/
  get_bytes/get_range/stream/presign). `storage.py` must be importable at service
  startup — install its deps into the venv with `env -u PYTHONPATH` (the boto3
  install trap is documented in the kb-agent skill's storage-migration reference), or the
  service crashes `No module named 'boto3'`.
  `/media/{key}` 302-redirects to a presigned URL — video gets `VIDEO_PRESIGN_TTL` (24h, long talks must not 403 mid-playback), everything else `FILE_PRESIGN_TTL` (1h). The TTL branch matches `os.path.splitext(key)[1]` against `VIDEO_EXTS` WITH the dot (`.mp4`) — do NOT `.lstrip(".")` the extension or `"mp4" in VIDEO_EXTS` is False and video gets the 1h TTL (the test catches this). `/api/raw/{slug}/{subkey}` proxies objects same-origin (avoids CORS) and answers HTTP `Range` — see `references/epub-reader.md`.

## Filtered / themed instances (one app.py, N sites)

A filtered or themed duplicate is the SAME `app.py` in a new systemd unit on a new port — never a code fork.

- `TAG_FILTER=<tag>` — server-side filter: `catalog()` keeps only notes carrying the tag (+ their videos, slug-matched). Copy `kb-stream.service`, add `Environment=TAG_FILTER=...`, change `--port`.
- When `TAG_FILTER` is set, catalog order comes from the hardcoded `SUMMIT_PROGRAM` slug list (not date), and each entry gains a `day` field (`_day_of()` keys off the `-jX-` prefix in the slug) for day grouping.
- Conditional frontend: `index()` does `HTML_PAGE.replace("__SUMMIT__", "true"/"false")`; the JS declares `const SUMMIT = __SUMMIT__` and gates themed UI on it. Reuse this placeholder for any edition flag.
- `/api/transcript/{slug}` parses the transcription annex + chapter table into `{segments:[{time,speaker,text}], chapters:[{time,title}]}` — feeds the synced transcript UI (click-to-seek, playback highlight, speaker colors) + chapter chips.
- Worker-generated note content is INCONSISTENT: some notes are French (`## Transcription`, `## Chapitres`, `## Résumé`), others English (`## Transcript`, `## Chapters`, `## Summary`), and timestamps are `MM:SS` in some notes, `HH:MM:SS` in others. Regex must tolerate every variant — `## Transcript(?:ion)?`, `## (?:Chapitres|Chapters)`, an optional `(?::(\d{2}))?` seconds group, with `MM:SS`→`M*60+S` vs `HH:MM:SS`→`H*3600+M*60+S` — or the silent failure mode is 0 segments/chapters with no error. After touching the parser, verify counts across ALL slugs, not just one.
- To standardize section order/language across notes, rename `## ` headings LINE-BY-LINE (split on `\n`, regex each `^## ` line) — never a single section-spanning regex: `re.sub(r"^##\s+.+?$", ...)` without `re.M` matches the whole section or nothing, leaving headings silently unchanged while the in-memory sort key looks correct. Verify the on-disk result with `grep -nE "^## "`, not the sort key.
- Resume state is localStorage ONLY (`resume_<slug>` video position, `last_slug`, `theme`). Save `currentTime` throttled on `timeupdate` + on `beforeunload`; restore in `select()` via a `loadedmetadata` listener (setting `currentTime` before metadata loads throws). No server-side per-user state.

## Note rendering + theming

- `/api/note/{slug}` renders markdown → HTML with `tables`/`fenced_code`/`sane_lists`, strips frontmatter + the duplicate H1, and drops the transcription annex via `## Transcript(?:ion)?` (rendered separately by `/api/transcript`) — the heading spelling varies between notes. Chapitres tables need explicit `#note table/th/td` CSS — a raw `<table>` renders with no borders. `select()` tags the first blockquote `.lang-note` (the "Language:" callout).
- `markdown.markdown(...)` has NO wikilinks extension, so Obsidian `[[slug]]` links render as literal dead text — the note's "Voir aussi"/"See Also" related-note links are NOT clickable. To make them navigate, post-process the rendered HTML: convert `[[slug]]` and `[[slug|alias]]` to `<a href="#/slug">label</a>`, label = the target note's H1 title (cached `glob` slug→title map). Only convert targets that EXIST in the vault (check against the slug set) — leave unknown targets literal, otherwise a misformatted `[[domain.com]](url)` reference becomes a dead internal link instead of a readable reference.
- The note IS the page — render it inline as the main body, never hide it behind a "read" tab. The transcript is a collapsible appendix (`#transcript` toggled by a nav button), not a sibling tab.
- After injecting the note HTML, call `makeChapterJumpButtons()`: for each `table tbody tr` whose first `td` is `MM:SS`/`HH:MM:SS`-shaped, replace that cell's content with `<div class="ts-wrap"><span>{time}</span><button class="jump">▶ Aller à</button></div>` and wire the button to `player.currentTime` seek. The button sits on the RIGHT of each card — the user rejected clickable-timestamp cells and wanted an explicit jump button; do not make the timestamp itself clickable.
- Light/dark theme: palette vars on `:root`, overrides on `html.light`. Convert hardcoded hex (row borders, active-seg background, code bg, on-accent text) to vars or they stay dark in light mode. A pre-render `<script>` in `<head>` toggles `html.light` from localStorage (avoids flash); the `#theme` button toggles + persists.

## Mobile responsive + transcript overlay

- Mobile landing: don't auto-select the first item on load — gate `select(0)` in `apply()` with `!isMobile()` so users land on the list/homepage, then tap through to the note page as a separate view. Only desktop (two-pane) auto-opens. `select()` adds `body.viewing` on mobile to swap list↔detail; the `‹` button removes it.
- Wide tables (Chapitres is 4-col) are unreadable on narrow screens — stack them into cards inside the `@media (max-width:760px)` block: `#note table, thead, tbody, tr, th, td { display:block }`, hide `thead tr`, give `tr` a border + radius, make `td:first-child` (timestamp/speaker) accent and `td:nth-child(2)` bold.
- CSS ordering pitfall: a `@media` override loses to a base rule of the SAME specificity (`#id`) that appears LATER in source order. When a media override silently doesn't apply, check order first, then bump specificity — `body #id` beats `#id` without reordering. (Here the base `#transcript` sits AFTER the `@media` block.)
- Long content placed after an `overflow:visible` note (mobile) renders off-screen, so its toggle looks dead. Make the transcript a fullscreen `position:fixed; inset:0; z-index:150` overlay on ALL viewports — never inlined below the note (a button already opens it). `renderTranscript` wraps segments in a scrollable `.trans-body` (`flex:1; overflow-y:auto; min-height:0`) and APPENDS a bottom `✕` bar (`flex-shrink:0`, wired to the same toggle) — controls sit at the bottom of the screen for thumb reach, not a top header.
- Robust clipboard: `navigator.clipboard.writeText` throws outside a user gesture / secure context — fall back to a hidden `<textarea>` + `document.execCommand('copy')`; show "✅ Copié" only when one returned true, else show the URL.

## Background audio (locked screen) + speaker assets

- A `<video>` does NOT keep playing when a phone screen locks on iOS Safari; an `<audio>` element is the vehicle. For locked-screen audio WITHOUT extracting a separate file: point a hidden `<audio id="player-audio">` at the SAME MP4 URL as the video (audio/video share the HTMLMediaElement backend), and hand off on `visibilitychange`/`pagehide` — read `player.currentTime`, seek `audioEl`, `audioEl.play()` then `playerEl.pause()`; reverse on foreground. Prime the audio element once per src inside the video's `play` event (muted play→pause) — iOS rejects programmatic `play()` outside a user gesture. Media Session API (`navigator.mediaSession.metadata` + `setActionHandler`) gives the lock-screen title/artwork/controls. Caveat: reliable on Android Chrome; iOS Safari stays flaky even with this — verify on a real device, don't assert it works.
- Summit speaker photos/roles/dates are NOT in the notes — they live in FIVE hardcoded structures in app.py, ALL keyed off the `-jX-` prefix in the slug: `SPEAKERS`, `DAY_INFO`, `SUMMIT_PROGRAM`, `_day_of()`, and `_speaker_key()`. Adding a summit day means extending ALL FIVE — miss one and that day silently loses speaker imgs (empty `SPEAKERS` lookup), day grouping (`_day_of()` returns ""), or program-order sort (`_program_pos()` returns the tail). Served via `/img/speaker/{name}` where `{name}` is the FULL filename INCLUDING the `.jpg` — the route just joins `SPEAKER_IMG_DIR` + name and 404s without the extension.
- The speaker/program mapping is keyed off the slug's exact `-jX-` SHAPE, so it breaks when the ingest pipeline changes slug format. A URL-derived slug (`www.terragrandir.com_tdah-adulte-j4-caroline-fabbri_`) makes `_speaker_key()` return `caroline-fabbri_` (trailing `_`) → empty `SPEAKERS` lookup → no photo/name/role, and `_program_pos()` misses `SUMMIT_PROGRAM` → sorts to the tail; `_day_of()` still works because it only needs `-jX-`. Harden `_speaker_key()` to `.rstrip('_')` the extracted key so both slug shapes resolve, and prefer fixing the SLUG at the ingest side (one canonical collector per source) over special-casing the reader — but the rstrip is cheap defense that stays. A speaker with MULTIPLE talks gets one slug per talk (`catherine-testa-metiers`, `catherine-testa-argent`) while `SPEAKERS` has one key for the person (`catherine-testa`) — map the per-talk suffix away in `_speaker_key()` (`key.split('-metiers')[0].split('-argent')[0]`) or add explicit per-talk SPEAKERS entries, or that speaker shows no photo even with a clean slug.
- Hardcoded UI counts go stale as the catalog grows (the summit hero's conference total is a literal in `HTML_PAGE`). Compute from `catalog()` in `index()` (`len([e for e in catalog() if e["has_note"]])`) and inject via a `__CONF_COUNT__` placeholder, never a literal number. The hero is hidden by default (`#hero{display:none}`) and only shown when the JS adds `.on` in summit mode, so a dynamic count on the un-filtered instance is harmless.
- Day-conditional tags/badges live in the INLINE JS, a sixth day-keyed spot — e.g. `const isNew = v.day === 'Jour 2'` labels every other day with the fallback tag (`'2025'`). When extending to new days, grep the inline `<script>` for `'Jour N'` string comparisons and rewrite them as range tests (`v.day !== 'Jour 1'`) so only the genuinely-excluded day takes the fallback, not every day that isn't the one hardcoded.
- Speaker name/role/avatar are all extractable from the summit program page in one pass: each `<li class="tg-conf tgd-card" data-open="ISO-date">` holds the slug (`<a href=".../tdah-adulte-jX-key/">`), the avatar (`<img class="tg-av" src="cloudfront-url">`), and text `"<title> <Name> · <Role> ▶ Regarder"`. Download avatars with `ffmpeg -y -loglevel error -i "<cloudfront-url>" -frames:v 1 -q:v 4 speakers/<key>.jpg` (ffmpeg reads the URL directly, no curl step). For smaller files, resize to ~256px square JPEG with PIL (`crop(...).resize((256,256)).save(..., quality=85, optimize=True)`) — a 1.3 MB PNG becomes ~15 KB.

## Source viewer (in-app, no new tab)

Files from a note's `source_files` open in a fullscreen `#viewer` modal:
- text `.txt/.md/.json/.vtt` → fetch `/api/raw`, render in `<pre>`.
- `.pdf` → `<iframe src="/api/raw/...">` (native browser PDF viewer).
- `.epub` → server-side chapter rendering, NOT epub.js — see `references/epub-reader.md`.
- `.mobi` → no in-browser reader; fall back to "open in new tab". To support it, convert to `.epub` once with Calibre `ebook-convert` — text is preserved, only fixed-layout formatting may shift.

## Verify the actual behavior, not the endpoint

"Returns 200" is not proof a browser feature works — the user will call this out. Two verification tiers:
- **Layout / visibility / mobile CSS**: run playwright headless chromium at real viewports and assert with `page.evaluate` — `getComputedStyle(el).display`, `getBoundingClientRect()` (is it actually IN the viewport, not just `classList.contains('on')`), and `scrollWidth` vs `clientWidth` for overflow. A toggle can "work" (class flips) while its target renders thousands of px off-screen — always check the bounding box. Install once: `playwright install chromium` (~120 MB).
- **Library behaviour (rendering, epub parsing)**: Node + jsdom + `vm` (see `references/epub-reader.md` for the harness).
- **Note-content fixes** (frontmatter / date / author): `curl -s http://127.0.0.1:8000/api/catalog` and confirm each affected slug has a non-empty `date` and the undated count is 0 — a file edit that looks right can still leave `date=''` (missing closing `---`), which hides the note at the bottom of the date sort. Re-curl AFTER the fix and read the actual catalog; never claim fixed from the file edit alone.
Watch the app log too: `journalctl -u kb-stream` shows the browser's real requests, which is how you catch a library hitting the wrong URL.
