# Storage migration (MinIO → Tigris)

S3-compatible object storage (Tigris, `fly.storage.tigris.dev`, region `auto`,
virtual-hosted addressing). The pipeline is the seam: notes already store KEYS
(post-STORAGE_ALIAS change), so migrating = move the objects + flip two env vars.

## Provision + mirror

- Tigris bucket namespaces are GLOBAL across all users. A generic name like
  `knowledge-base` is likely already taken (`mc mb` fails "bucket name is not
  available") — use a namespaced name (`kb-knowledge-base`) and expect to bump
  the bucket name in the pipeline (`MINIO_BUCKET`) + reader (`BUCKET_NAME`) at
  cutover.
- `mc alias set tigris https://fly.storage.tigris.dev <access-key> <secret>` —
  creds persist in `~/.mc/config.json` (not memory, not any repo).
- Mirror: `mc mirror minio/knowledge-base tigris/kb-knowledge-base`. It is
  RESUMABLE — re-running WITHOUT `--overwrite` skips objects already on the target
  (same name+size) and uploads only the rest. Do not re-add `--overwrite` for a
  resume; it re-uploads everything.
- Transient network drop mid-PUT fails with
  `net/http: transport connection broken: ContentLength=... with Body length 0`
  or `Connection closed by foreign host`. It is NOT a data problem — the same
  object copies clean on retry. Two mitigations, both needed for a large bucket:
  `--retry` retries the FAILED object inline (backoff) instead of aborting the
  whole mirror, and `--max-workers 2` cuts the parallel-connection count that
  triggers the drops (default autodetect opens too many; Tigris closes them on
  ~16MiB multipart parts). A bare shell retry LOOP alone exhausts — each attempt
  re-uploads the same large videos before dropping again. The working combo:
  `for i in 1 2 3 4 5 6; do mc mirror --retry --max-workers 2 ... && break; sleep 10; done`.
  Verify completion by object COUNT + size parity (`mc du` both sides), not by
  the "Transferred" line (failed PUTs inflate it).
- The dropped connections leave abandoned multipart uploads on the TARGET — they
  consume storage but are NOT counted in `mc du`. After the mirror, abort them:
  `mc ls --incomplete tigris/<bucket> --recursive` to list, then
  `mc rm --incomplete tigris/<bucket> --recursive --force` (recursive delete → the
  terminal approval gate pauses for the user's OK).

## Migrate notes

- Old notes carry the media URL with a PORT: `http://<tailscale-host>:9000/knowledge-base/<key>`.
  Grep a sample URL (`grep -rhoE "https?://<host>[^ \"']*"`) BEFORE writing the
  strip-prefix — the `:9000` port is easy to miss and a prefix without it matches
  nothing (0 notes). Strip `<scheme>://<host>:9000/knowledge-base/` → bare key.
- `scripts/migrate_note_urls.py` does this idempotently (dry-run by default,
  `--apply` to write); re-run is a no-op once the prefix is gone.

## Cutover (order matters)

Defer the env activation until the mirror is DONE and notes are migrated:
- pipeline (kb-agent `.env`): `STORAGE_ALIAS=tigris` + `MINIO_BUCKET=kb-knowledge-base`
  TOGETHER — setting only `STORAGE_ALIAS` keeps the old `knowledge-base` bucket and
  uploads to a nonexistent/foreign bucket.
- reader (`stream/.env`): `AWS_ENDPOINT_URL_S3=https://fly.storage.tigris.dev` +
  `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`/`BUCKET_NAME`. The reader's boto3
  `presign()` checks `AWS_ENDPOINT_URL_S3`; without it, it falls back to the MinIO
  SDK — so write the creds now but add the ENDPOINT line only at cutover.
- The reader venv (`/root/stream/venv`) needs boto3 installed for the Tigris
  backend, and the install must use `env -u PYTHONPATH venv/bin/pip install boto3`
  + verify with `env -u PYTHONPATH venv/bin/python -c "import boto3"`. The shell's
  PYTHONPATH points at the Hermes install, so a bare `pip install`/`import` check
  passes against the WRONG site-packages while the venv stays empty — the systemd
  service (clean env) then crashes `ModuleNotFoundError: No module named 'boto3'`
  on startup, after `systemctl is-active` still reports it as cycling.
- Do NOT restart the services mid-mirror with these vars set: a stray restart
  switches the pipeline/reader onto a half-copied bucket (new writes land on
  Tigris while the mirror is still in flight → missed objects). Keep the switch
  vars OUT of `.env` until the mirror completes, then flip + restart together.
- After cutover verify playback through the live route (`curl -sI
  http://127.0.0.1:8001/media/<key>` → 302), then retire MinIO.