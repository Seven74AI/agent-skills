# Karaoke feature — pipeline + data model

Karaoke is a 4-slice feature on the music-library app. PRD: `.hermes/prds/karaoke.md` (also a GitHub issue on the fork). Slice order: (1) schema + video storage, (2) room overlay, (3) generation + create flow, (4) editors.

## Where the pipeline lives (CROSS-PROFILE — not in this repo)

The word-timing pipeline was validated end-to-end in the `seven-karaoke` PROFILE, which this profile cannot load. Authoritative source when implementing slice 3:
- Skill `karaoke-video` in the `seven-karaoke` profile (full detail + pitfalls).
- `/root/karaoke-pipeline/` (py3.12 venv `.venv`): `karaoke.py`, `charsiu_align.py` (EN), `french_align.py` (FR Viterbi), `burn.py`, `mms_french_align.py` (comparison), `mms/model.pt` (unused).
- Validated word-timing JSONs (word = `{word, start, end}` seconds): `english_charsiu_clean.json`, `video3_charsiu_clean.json`, `niska_french_lyrics.json` — usable as `ready` seed data to demo the overlay before slice 3 ships.

## Pipeline (validated on 3 tracks: 2 EN, 1 FR)

```
source video → Demucs vocal separation (htdemucs --two-stems vocals, 0ms time-aligned)
            → word-level timing (language-specific)
            → (formerly ASS burn; now CLIENT-SIDE overlay, no burn)
```
- English: WhisperX `large-v3` for TEXT, then Charsiu forced alignment for TIMINGS (HF `charsiu`, model `en_w2v2_fc_10ms`). Charsiu beats WhisperX's wav2vec2 pass (which lands early).
- French: correct lyrics (Genius/AZLyrics) + wav2vec2 Viterbi (`jonatasgrosman/wav2vec2-large-xlsr-53-french`). Force-aligns the CORRECT words; transcription hallucinates on rap.
- Fallback (no lyrics found): WhisperX transcript as the alignment text.
- IMPORTANT — in the APP the pipeline aligns against the track's AUDIO, not the source video: the room plays the track `<audio>` element as the clock and the video is MUTED (`karaoke-overlay.tsx`), so word times are relative to the track audio's t=0. The VPS prototype fed the video because the video WAS its only media; the app splits audio (`TrackAudioFile`) + video (`TrackVideoFile`), so the Modal dispatch must hand off a presigned URL for the AUDIO object, never the video.

## Pipeline pitfalls (cost real time — do NOT repeat)

- WhisperX hallucinates repeated refrains (a ×4 refrain transcribes as a wrong word ×15; its "first word" is NOT the verse onset). Verify onset with a free greedy-CTC decode / stem RMS energy envelope before any intro trim.
- Charsiu splits words at internal silences → `[SIL]`-separated fragments. Strip `[SIL]` AND merge consecutive identical words (the transcript never repeats a word consecutively).
- Never re-generate to a reused filename + `?v=N` (mid-write race → "not playable"). Unique `_v2` names.
- Safari `<video>` needs HTTP Range — serve via a Range-honoring route (Tigris already honors it), never `http.server`.
- Torch needs a py3.12 venv with `env -u PYTHONPATH`. Pins: torch/torchaudio 2.8.0, whisperx 3.8.6, faster-whisper 1.2.1, demucs 4.1.0.
- Viterbi gotchas: `frame_dur = product(conv_stride)/16000`; `.logits` not a tuple (transformers ≥4.57); merge by token POSITION (handles double letters).
- GPU for transcription: Modal A10G ≈ 54s/song (~$0.02–0.04) vs ~5–8 min CPU. libx264 burn is CPU-only (GPU does not speed it) — moot once the overlay is client-side.

## Lyrics providers (Genius + AZLyrics, pure HTML scrape)

- NO API token (user decision). Server-fixed hosts only — the track's title/artist (from the DB, never user input) is URL-encoded into a fixed host. SSRF defenses: exact-origin check on any URL read from a search response, AND re-check the final `res.url` host after redirects (a redirect can leave the fixed host).
- Genius: search `GET https://genius.com/api/search/song?per_page=5&q=<artist title>` (JSON, no token — the HTML search page is client-rendered, nothing to scrape there); lyrics in `div[data-lyrics-container="true"]`, strip `[...]` annotation markers, `<br>`→newline. Match hits on a Unicode-normalized artist+title; SKIP the fuzzy match when the normalized key is empty (a `""` key matches any hit and caches wrong lyrics for non-Latin names).
- AZLyrics fallback: `https://www.azlyrics.com/lyrics/<artistslug>/<songslug>.html` (slug = lowercase, accent-stripped, `[a-z0-9]` only; drop a leading "the"); lyrics in the class-less div after the `<!-- Usage of azlyrics.com content ... -->` comment.
- Cache with `cachified` (5-min TTL, key `lyrics:<JSON.stringify([artist,title])>` — `:`-joined keys collide on `A:B`+`C` vs `A`+`B:C`); cache success + not-found, NEVER `unavailable`. Rate-limit per-user with `makeRateLimiter` in the ACTION (not the lookup — the lookup has no userId).
- Fixture-tested (`tests/fixtures/lyrics/`, no live network). The real DOM selectors are UNVERIFIED against live sites — the deferred follow-up is a live check, incl. stripping Genius's `data-exclude-from-selection` header divs.

## Modal generation app (separate deployment — DEPLOYED at `https://m-lamart--karaoke-generation-web.us-east.modal.run`)

- Scaffold lives at `/root/karaoke-modal/modal_app.py` (NOT in this repo). Contract mirrors the app-side dispatch/webhook already built: `POST /jobs` (bearer `KARAOKE_API_TOKEN`, body `{jobId, versionId, trackId, videoFileId, language, text, audioUrl}`) → `{providerJobId}` = echo the app's `jobId`; `GET /jobs/{jobId}` → `{state, lines?, text?, error?}`; the worker POSTs the result to the app webhook with `x-karaoke-webhook-secret`. Secrets live in a Modal Secret `karaoke-webhook` (keys `KARAOKE_API_TOKEN`, `KARAOKE_WEBHOOK_SECRET`, `KARAOKE_WEBHOOK_URL`), NEVER in the file — `modal secret create` keeps values out of any git repo.
- Modal SDK shape: `@modal.asgi_app()` + FastAPI for the web layer (`web_endpoint` was renamed to `fastapi_endpoint` pre-0.73.82; asgi_app gives path params + auth deps cleanly). Header auth = `HTTPBearer()` + `Depends`. Job state = `modal.Dict.from_name(name, create_if_missing=True)`; fire-and-forget pipeline = `Function.spawn(body)`. Image = `modal.Image.debian_slim(python_version="3.12").apt_install("ffmpeg").pip_install(...).add_local_dir(...)`.
- Charsiu is NOT on PyPI (404) — `pip install charsiu` fails the image build. Vendor the source tree instead: `add_local_dir("/root/karaoke-pipeline/charsiu", "/root/charsiu")` + `sys.path.insert(0, "/root/charsiu/src")` + `from Charsiu import charsiu_forced_aligner` (it is a flat `src/Charsiu.py` module, not a package). Charsiu's deps (top-level imports in `processors.py`/`utils.py`): `g2p_en`, `g2pM`, `nltk`, `librosa`, `soundfile`, `praatio`, `scipy`, `numpy`, `future`; g2p_en/g2pM download their models lazily on first instantiation.
- The validated reference JSONs are FLAT `[{word,start,end}]` lists — the app schema needs LINE-GROUPED `lines` (array of lines, each `[{word,start,end}]`). The app's `karaokeLinesSchema` (`app/features/track-video/karaoke-lines.ts`) is the source of truth: `word` 1–100 chars, `start`/`end` finite ≥0 with `end >= start`, `start` NON-DECREASING across the whole structure, ≤500 lines, ≤200 words/line. A webhook 400 "Invalid lines" means the produced lines failed exactly this schema.
- Line-grouping: greedy by per-line word count (surplus → last line) works for MULTI-line lyrics, but a Whisper transcript (single line, no newlines) lands in ONE line and blows the 200-word cap → 400. Sanitize first (drop empty/non-finite words, clamp `end >= start`, enforce non-decreasing `start`, truncate `word` to 100 chars), then chunk single-line text into ~12-word lines, and split any line over 200 words. Diff the multi-line case against `english_charsiu_clean.json` / `niska_french_lyrics.json`.
- Modal auth on the VPS: token in `~/.modal.toml` (profile `m-lamart`), CLI at `/root/.local/share/uv/tools/modal/bin/modal` (a uv tool venv — `import modal` from system python fails; use that interpreter to introspect the SDK).
- GPU device mismatch: `.to("cuda")` BOTH the model and the input tensor. A hand-loaded HF model (`Wav2Vec2ForCTC.from_pretrained(...).eval()`) stays on CPU, so feeding it a CUDA tensor raises `RuntimeError: Input type (torch.cuda.FloatTensor) and weight type (torch.FloatTensor) should be the same` — add `.to("cuda")` to the model. Charsiu's `charsiu_forced_aligner(device="cuda")` moves both internally, so that path is safe.
- Webhook delivery is fire-and-forget, but the app's reconciler polls `GET /jobs/{id}` as a fallback — on webhook failure leave the job `{"state": "completed", "lines": ...}` (never overwrite with `failed`, or the reconciler never recovers the already-computed lines). Include the response body in the webhook error (`resp.text`) so "Invalid lines" vs "Invalid body" is visible in the Modal logs/Dict.

## Data-model decisions (settled, in the PRD)

- `TrackVideoFile`: global, ONE video per track (`@@unique` on trackId), `serviceId` NOT NULL, NO `audioFingerprint` (Chromaprint is audio-only), key prefix `video/tracks/` + its own orphan cleanup.
- `TrackKaraoke`: pointer row `{ trackId @unique, currentVersionId @unique }` (modeled on `Room.currentHostParticipantId`). `TrackKaraokeVersion`: append-only IMMUTABLE, copy-on-write, `currentVersionId` repoint must be a compare-and-swap (EditLock prevents concurrent *editing*, not pointer lost-updates).
- `lines` is a `String` JSON field (NOT Prisma `Json`, NOT a flat word list): array of lines, each an array of `{word, start, end}`. Line start/end derived from first/last word. Line membership is required by the multi-line overlay.
- `status` `draft|ready` + `language` `en|fr` are `String` fields validated with zod (repo convention), not Prisma enums. Auto output is ALWAYS `draft` (too rough) → editor pass → `ready`; only `ready` plays in a room; draft is visible to all.
- EditLock: karaoke edits use a NEW `entityType` `"karaoke_version"` (reusing `"track"` collides with the metadata lock AND the plain-lyrics editor on `@@unique([entityType, entityId])`).
- Publish gate: mark-ready/restore must reject a version whose `KaraokeGenerationJob` is not `completed` (a pending/dispatched/processing/failed job means empty or partial `lines`); and `completeGenerationJob` must no-op unless the version is still `draft`. Without BOTH, a late job overwrites an immutable `ready` version and a room can play an empty "ready" track. A manually-edited version (save-edit copy-on-write → new version, no job) is publishable immediately.

## Key decisions (do not re-litigate)

- Generation compute: Modal GPU; language user-picked (EN/FR), never auto-detected.
- Text source: 4 buttons — paste / Whisper-generate / AZ-or-Genius fetch / use-track.lyrics. Genius/AZ ToS risk ACCEPTED by the user; lyrics fetch endpoint must be SERVER-FIXED (no user-supplied URL → SSRF).
- Overlay: HOST-DEVICE-ONLY, video MUTED (audio element = the clock, both start at t=0), 2–3 line viewport. Remote synced-video sing-along is deferred.
- Video serving: room-authorized route mirroring the speaker grant (`assertRoomSpeakerTrackAccess`), NOT the personal `track-ownership` route (would 403 for catalog tracks the host doesn't own).
- External-compute job dispatch (Modal) is GREENFIELD: no outbound client, no webhook ingest route — design dispatch + result delivery (webhook preferred over poll) from scratch.
