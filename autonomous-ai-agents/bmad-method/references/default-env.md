# BMAD default cloud environments (offload the VPS)

Goal: run BMAD headlessly on managed cloud, uv baked in once, VPS offloaded. Verified 2026-11-13.

## Cursor: Build (CONFIRMED end-to-end, smoke-tested)

A "Build" is a bootable disk snapshot: Cursor clones the env's repos, runs the `install` command, snapshots the disk. New agents boot from the active Build.

1. Create environment (REST, `Authorization: Bearer $CURSOR_API_KEY`, base `https://api.cursor.com`):
   `POST /v1/environments`
   body: `{"owner":"personal","name":"bmad-uv","repos":[{"url":"https://github.com/OWNER/REPO"}],"environmentJson":"<JSON-ENCODED STRING>"}`
   `environmentJson` is a JSON-ENCODED STRING, e.g. `{"install":"<script>"}`.
   install script (uv to /usr/local/bin so it is on PATH in agent shells; sudo works in the build):
     `curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh 2>/dev/null || curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh; uv --version && git --version && uv python install 3.12`
2. Build: `POST /v1/environments/{id}/builds` (body `{}`) -> 202. Poll `GET /v1/environments/{id}/builds` until `SUCCEEDED` (~1 min). `GET /v1/environments/{id}/builds/active` -> `{"type":"build",...}`.
3. Dispatch (no SDK change): `env=CloudEnvironment(type="cloud", name="bmad-uv")`, and NO `repos` (repos + named env = 400). The env clones its repos at the DEFAULT branch; for another branch prompt the agent `git fetch && git checkout <branch>`.
4. Verified: uv 0.13.x at /usr/local/bin/uv, git, Python 3.12, all on PATH in the agent shell; ~22s agent run.
5. Gating: Cloud Agents need "Premium and higher" (Free/Plus excluded). Builds are included with Cloud Agents.

Note: a repo with a committed `.cursor/environment.json` auto-registers a repoFile-derived environment (e.g. music-library). Add the install line there instead of a named env if per-repo config is preferred.

## Claude: managed cloud (uv pre-installed) + routine or tmux-pty

Managed cloud VM: 4 vCPU / 16 GB / 30 GB, Ubuntu 24.04, uv + node + gh PRE-INSTALLED. No Build needed.

Start paths (NO one-shot `claude -p --cloud` exists; `headlessCloudPrint` is dead code in 2.1.322, re-check after `claude update`):
- A (works live, unsupported workaround): tmux-pty `claude --cloud "<task>"` — the "interactive terminal" check is a TTY check a pseudo-terminal satisfies. Prints session ID, exits. Permission mode is uncontrolled (can stall on a prompt).
- B (supported, one-time web setup): routine at claude.ai/code/routines with an API trigger -> `POST https://api.anthropic.com/v1/claude_code/routines/trig_XXX/fire` (Bearer token, `anthropic-version` header) -> `{claude_code_session_id, url}`. Routine runs start in auto mode; can STALL on a permission prompt.

Result retrieval (both): poll via `claude -p "Call RemoteTrigger action get_run_log with session_id <ID>. Print the final result: line." --allowedTools RemoteTrigger --model haiku` (~9s, cheap). Or poll the pushed `claude/*` git branch.

Fire path: `RemoteTrigger run` (OAuth) needs interactive approval ("running a routine needs your approval") — use the curl fire with the routine's bearer token instead; that is the headless path. The token is scoped to that one routine and shown once; store it as a secret (config-file writes need explicit user OK).

Network: the default "Limited" egress allowlist includes nodejs.org, raw.githubusercontent.com, github.com and registry.npmjs.org (so nvm installs work on Limited); deb.nodesource.com is NOT allowed. "Full" network (routine env → network) is only needed for other domains.

Node versions: node is plain dirs /opt/node20/21/22 (22 on PATH via /opt/node22/bin, NOT nvm-managed); session runs as ROOT (HOME=/root, no /root/.nvm). Agent Bash PATH = the Claude process PATH, so `.bashrc` and `nvm alias default` do NOT reach it. Fix (verified v24.22.3 on Limited): nvm install 24 into /root/.nvm, then symlink node/npm/npx/corepack into /root/.local/bin (ahead of /opt/node22/bin). Script: `export NVM_DIR=/root/.nvm; mkdir -p "$NVM_DIR"; [ -s "$NVM_DIR/nvm.sh" ] || curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | PROFILE=/dev/null bash; set +e; . "$NVM_DIR/nvm.sh"; set -e; nvm install 24; NODE24_BIN="$NVM_DIR/versions/node/$(nvm version 24)/bin"; mkdir -p /root/.local/bin; for b in node npm npx corepack; do [ -e "$NODE24_BIN/$b" ] && ln -sfn "$NODE24_BIN/$b" /root/.local/bin/$b; done; /root/.local/bin/node -v | grep -q '^v24\.'`

Self-hosted ccpool (`--environment ccpool_...`) is TEAM/ENTERPRISE-only — refused on Pro/Max/individual accounts. Not an offload option.
