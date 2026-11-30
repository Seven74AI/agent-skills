# Bulk video re-encode (codec repair at scale)

When many archived objects need VP9/HEVC → H.264 (the `ensure_h264` fix
retro-applied to the whole MinIO archive), CPU libx264 on the 6-core host runs
~2-4x realtime and the big (1-2h) YouTube talks take hours. A Modal A10 with
NVENC is ~10x faster for long videos. Use it when total duration ≳ a few hours.

## Modal CLI + existing pattern

- CLI: `/root/modal/venv/bin/modal` (client 1.6.x). Existing app
  `/root/modal/kb_transcribe.py` shows the A10 + volume pattern — copy its
  `modal.Image.debian_slim(...).apt_install("ffmpeg")` + `gpu="A10"` +
  `volumes={...}` shape.
- Cost: A10 = $1.10/hr. ONE job, all inputs in one run — cold-start once, not
  per file. The re-encode itself is the only real cost.

## Flow (one-shot, everything inside the instance)

1. Stage locally: `mc cp` every object from the `minio/` alias to a staging dir
   (keep the basename; ~GB scale is fine).
2. `modal volume create <vol>` (once) → `modal volume put <vol> ./staging /staging`
   (uploads the dir).
3. `modal run reencode.py` — the app reads `/data/staging`, transcodes, writes
   `/data/out` (both on the mounted volume). Manifest = a JSON list of
   `{key, src, dst}` passed to the remote function via a local_entrypoint.
4. `modal volume get <vol> out ./out` (downloads) → `mc cp` back to MinIO.

`modal volume get` pitfalls (all hit in practice):
- FOLDER downloads concatenate. `modal volume get <vol> out ./out` — even with
  the CORRECT relative path (no leading slash) — returns ONE multi-GB file with
  all objects concatenated, NOT a directory of files. The reliable method is
  PER-FILE: loop the manifest and run `modal volume get <vol> "out/<name>.mp4"
  <local>` once per object (each is a valid standalone file). A leading `/` on
  the path is the same failure with a confusing name. `modal volume ls <vol>`
  first to confirm the tree (`out`, `out/<name>.mp4`, …), then download each
  entry individually — never trust a folder path to expand.
- `modal volume get` REFUSES to write to an existing destination
  ("Output path 'X' already exists"). Pass `--force` to overwrite (a timed-out
  prior attempt leaves a partial dir that blocks the retry).
- The remote function mounts the volume at `/data`, so it writes
  `/data/out/<name>`; that is volume-root `out/<name>` for `modal volume get` —
  drop the `/data` mount prefix when addressing the volume from the CLI.

Volume reads/writes are EGRESS-FREE: Modal's $0.04/GiB egress (Oct 2026) applies
only to container network-interface traffic — `modal volume put`/`get` are exempt,
so the GB-scale transfer in both directions costs $0. Don't add a public S3 mount
to avoid egress; the volume already avoids it.

## NVENC (full-GPU) vs CPU fallback

- Full-GPU pipeline (decode VP9 on NVDEC + encode on NVENC):
  `ffmpeg -hwaccel cuda -hwaccel_output_format cuda -i in -c:v h264_nvenc
  -preset p4 -cq 23 -c:a aac -b:a 128k -movflags +faststart out.mp4`
- CPU fallback for small batches: `-preset veryfast` (NOT `medium`) + a long or
  absent subprocess timeout. `-preset medium` on a 1-2h video exceeds a 20-min
  timeout and raises `TimeoutExpired` uncaught → the whole batch crashes on the
  first file. Wrap ffmpeg in `try/except subprocess.TimeoutExpired` and continue
  per file; report the failure, don't abort the batch.

## Key discipline

- `.mp4` repair (VP9-in-MP4) = transcode and re-upload to the SAME key — no note
  change. `.webm` → `.mp4` = a NEW key, so update the note's
  `source_files.video` URL in the vault and push.
- Delete each local file right after `mc cp`-ing it back to MinIO. A 30-file
  batch of multi-hundred-MB videos accumulates faster than the disk frees it —
  the next download fails "no space left on device". If a download DOES fail
  mid-batch, `df -h /` before retrying and free the temp staging (prior
  `out`/`out_mp4` blobs, the `reenc_staging` input dir) — they are pure temp,
  safe to delete once the job is done.
- ffprobe codec from a SEEKABLE file (download first), never `mc cat | ffprobe -`
  (moov atom at the end → `probe-failed` for every file).
- `mc ls --recursive --json` returns keys RELATIVE to the listed prefix — rebuild
  `{prefix}/{key}` or every downstream `mc cp` fails "object not found".
