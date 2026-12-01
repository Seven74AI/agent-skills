# YouTube cookie refresh (audio archive)

The archive worker reads a Netscape-format cookie file each tick and passes it to yt-dlp via `--cookies`. Location: `COOKIE_FILE_PATH` env, default `/data/youtube-cookies.txt` (Fly volume). Worker runs only when `AUDIO_ARCHIVE_ENABLED==="true"` on prod; it reads the file fresh each tick — no restart needed after a rewrite.

## Normalize the pasted content
Netscape = tab-separated 7 fields (`domain flag path secure expires name value`), `#`-prefixed comment header. Before writing: drop truncated trailing fragments (a lone `.youtube.`), dedupe exact duplicate lines, and fix a header missing its `#`. Cookie VALUES may contain `/`, `+`, `:`, `%`, `=` — only tabs are separators. The `#HttpOnly_` domain prefix is OPTIONAL: yt-dlp sends HttpOnly cookies regardless; it only round-trips the attribute back out.

## Install directly to the Fly machine (bypasses admin UI)
The admin route (`/admin/youtube-cookies`) writes the file AND records a `YoutubeCookie` DB row + resets the failure streak. A direct file write skips the DB row — functionally fine (the worker never gates on the DB record), but the admin "last upload" won't reflect it.

`flyctl ssh console -C "<cmd>"` does NOT run a shell — it whitespace-splits argv, so `;`, `|`, `>` are LITERAL (a `-C "cmd1; cmd2"` string gets passed to `wc` as filenames). To run shell commands, pipe a script to `sh -s` via stdin:
```bash
B64=$(base64 -w0 /tmp/youtube-cookies.txt)
{ echo "B64='$B64'"; echo "printf '%s' \"\$B64\" | base64 -d > /data/youtube-cookies.txt"; } > /tmp/deploy.sh
flyctl ssh console -a <app> -C "sh -s" < /tmp/deploy.sh
```
No-metacharacter single commands work directly, e.g. `flyctl ssh console -a <app> -C "printenv VAR"`.

## Verify byte-identical
```bash
flyctl ssh console -a <app> -C "cat /data/youtube-cookies.txt" > remote.txt 2>err.txt
diff local.txt remote.txt
```
The `Connecting to ...` banner goes to STDERR, not stdout — do NOT `tail -n +2` stdout to strip it (that drops the real first header line).

## Diagnose a failing archive download
Reproduce the exact worker command locally against the failing URL:
```bash
yt-dlp --cookies <file> --extract-audio --audio-format mp3 --no-playlist \
  -f "bestaudio/best" --js-runtimes "node:$(which node)" --simulate "<watch-url>"
```
- No cookie / garbage cookie → `Sign in to confirm you're not a bot` (maps to COOKIE_EXPIRED).
- Valid cookie → `Downloading 1 format(s): <id>`, and `yt-dlp -F <url>` lists audio-only rows (m4a/webm) proving the video is downloadable.

## FORMAT_UNAVAILABLE = stale toolchain/credential symptom, not a video condition
`FORMAT_UNAVAILABLE` sits in `NON_RETRIABLE_ERRORS` with a comment claiming "Requested format is not available" is permanent-per-video. Wrong — it has TWO real causes, neither of which is "this video has no formats":
1. **Stale cookie** (bot-flag): YouTube returns storyboard/image-only formats, `bestaudio/best` matches nothing → FORMAT_UNAVAILABLE. A fresh cookie restores full formats.
2. **Stale pinned yt-dlp**: the JS challenge solver crashes against the current YouTube player. stderr signature: `[jsc:node] Solving JS challenges using node` then `TypeError: a.addOnDisposeCallback is not a function`, then `Signature solving failed` / `n challenge solving failed`, then `Only images are available for download` → FORMAT_UNAVAILABLE. The cookie is FINE here — the binary is too old.

Distinguish them decisively: run the EXACT worker command with the LATEST yt-dlp binary against the same URL + same cookie. If the latest binary resolves a real format (`Downloading 1 format(s): <id>`) while the prod binary fails, the pin is stale — bump it, don't chase the cookie.

Since `FORMAT_UNAVAILABLE` is non-retriable, the job stays `failed` either way, and `resetAuthFailedJobs()` only resets `AUTH`/`COOKIE_EXPIRED` — so affected jobs need a manual re-enqueue after the fix.

## yt-dlp is pinned in the Dockerfile — never auto-updates
`other/Dockerfile` downloads a hardcoded release URL (`ADD https://github.com/yt-dlp/yt-dlp/releases/download/<ver>/yt-dlp_linux ...` — the standalone x64 binary). Prod runs whatever version was pinned at the last image build. When YouTube changes their player, an old pin breaks downloads as above. Fix = bump the pin + redeploy. Also: the `container`/`deploy` CI jobs are gated `github.event_name == 'push'`, so a Dockerfile change is NOT build-validated on a PR — it only builds on merge to `main`. Validate a new pin by downloading that exact binary and running the worker command against a real URL BEFORE merging (on the machine use `node -e "fetch(url).then(r=>r.arrayBuffer()).then(b=>require('fs').writeFileSync('/tmp/yt-dlp',Buffer.from(b)))"` — the slim image has no curl).
