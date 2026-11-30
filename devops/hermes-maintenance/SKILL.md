---
name: hermes-maintenance
description: Update, install, and maintain the Hermes Agent installation — fork-based editable installs, dependency management, and version troubleshooting.
---

Maintenance procedures for a Hermes Agent installation. Covers updating (including fork-based setups), dependency management, and install troubleshooting.

## Trigger

Use when updating Hermes, checking for new versions, troubleshooting install/import errors, or when `hermes update` returns "Already up to date!" but you know a newer version exists.

## Checking current version

```bash
hermes --version
```

Also check the git state for editable installs:
```bash
cd /usr/local/lib/hermes-agent
git describe --tags
git log --oneline -1
```

## Updating from a fork (editable install)

### The problem

`hermes update` only checks **origin** (your fork), not **upstream** (NousResearch). If your fork is behind upstream, `hermes update` will report "Already up to date!" even when major new releases exist.

### The fix

```bash
cd /usr/local/lib/hermes-agent

# 1. Fetch upstream tags and main
git fetch upstream main --tags

# 2. Check how far behind you are
git log --oneline HEAD..upstream/main | wc -l

# 3a. Attempt merge (may fail with massive conflicts if fork diverged)
git merge upstream/main --no-edit

# 3b. If merge produces 500+ conflicts (fork heavily diverged):
#     Abort and hard-reset to upstream
git merge --abort
git reset --hard upstream/main

# 4. Reinstall to pick up new dependencies
source venv/bin/activate
pip install -e .
```

### When to hard-reset vs merge

- **Hard reset** (`git reset --hard upstream/main`): Use when the fork has cherry-picked commits that are already in upstream, producing massive add/add conflicts. Most fork commits with upstream PR numbers in their messages are already absorbed.
- **Merge**: Use when the fork has genuine custom patches that aren't in upstream. Expect to resolve individual conflicts manually.

### After reset: re-apply local patches

If the fork had local-only changes (check with `git stash list` before reset):
```bash
git stash pop   # may produce conflicts — resolve individually
```

If the stash has old inline code that upstream already refactored (e.g., kanban watchers extracted to a mixin), prefer upstream's version:
```bash
git checkout --theirs <file> && git add <file> && git stash drop
```

## Checking for new releases

Search GitHub releases page:
```
site:github.com/NousResearch/hermes-agent releases latest
```

Or check tags:
```bash
git tag --sort=-v:refname | head -10
```

## Dependency management

After updating, `pip install -e .` handles new dependencies. Watch for:
- **Version conflicts**: Non-critical if from unrelated packages (e.g., mega-py wanting older tenacity)
- **New packages**: `pip install -e .` will download and install them automatically

## Pitfalls

- **Secrets are duplicated across every profile `.env` — rotate ALL copies, not just the one that leaked.** Secrets live in `/root/.hermes/.env` AND in a near-identical `.env` under each profile (`/root/.hermes/profiles/<name>/.env`; `coder`, `planner`, `reviewer`, `cursor-coder`, etc.). Every profile gets its own isolated `HERMES_HOME` and its own copy of the same keys. When a secret leaks, find every file defining that key and update each one — the stale copy in a profile still authenticates that profile. Enumerate with `find /root/.hermes -maxdepth 3 -name .env` plus `grep -l '^KEY='` on each, then rotate in all matches.

  Propagation: read the new value ONCE from main, then loop it into every file that defines the key, and verify with a mismatch diff (never trust a blind sed).
  ```bash
  MAIN=/root/.hermes/.env
  FILES=$(find /root/.hermes -maxdepth 3 -name .env)
  for KEY in GITHUB_TOKEN GOOGLE_CLIENT_SECRET AGENTMAIL_API_KEY; do
    VAL=$(grep -E "^${KEY}=" "$MAIN" | head -1 | cut -d= -f2-)
    for f in $FILES; do
      grep -qE "^${KEY}=" "$f" && sed -i -E "s|^${KEY}=.*|${KEY}=$(printf '%s' "$VAL" | sed 's/[&/\]/\\&/g')|" "$f"
    done
  done
  # verify zero mismatches:
  for KEY in ...; do MV=$(grep -E "^${KEY}=" "$MAIN" | cut -d= -f2-); \
    grep -rl "^${KEY}=" /root/.hermes/profiles/*/.env | while read f; do \
      [ "$(grep -E "^${KEY}=" "$f" | cut -d= -f2-)" != "$MV" ] && echo "MISMATCH $f $KEY"; done; done
  ```
  Two more stale-secret surfaces to scrub on rotation: `.env.bak-*` backups (main + `profiles/*/`) and `hermes-snap-*.sh` env snapshots under `profiles/*/cache/scratch/` — both hold the old full values and outlive the live `.env`.

- **Adding a NEW secret to `.env` exports it into the live shell at once — clean shell + snapshots before sending the value anywhere.** The terminal backend auto-sources `/root/.hermes/.env` on each call, so an appended `KEY=value` is exported immediately and captured by the shell-env snapshot (`cache/scratch/hermes-snap-*.sh`, plus `profiles/*/cache/scratch/`). After appending a fresh secret (e.g. an API token you just minted), before handing it to the user: delete any temp file that printed the value, `rm` the snapshot, `unset KEY` from the live shell (otherwise every later snapshot re-captures it), then confirm zero residual matches with ripgrep across `logs/ sessions/ cache/ backups/ scratch/` — the value should survive only in `.env` and the message you are sending.

- **`HERMES_REDACT_SECRETS=true` redacts SOME keys in an env dump, not all — never treat a "redacted" dump as proof nothing leaked.** An agent can write its full process env into an external output (a GitHub PR review body, via `BASH_EXECUTION_STRING`) where the redactor masks keys it knows (e.g. `EDGEE_API_KEY=sk-edg...2SF8`, `NOTION_API_KEY=ntn_21...u8o2`) but lets others through in full (`AGENTMAIL_API_KEY`, `GOOGLE_CLIENT_SECRET`). After any leak, grep the ACTUAL emitted output for the full value — the redactor's coverage is the thing being tested, not your assumption about it. Leaked values also land in `state.db`/`state.db-wal` and session transcript files (`/root/.hermes/sessions/*.json`) because the tool result echoes them — scrub those too when rotating.

- **`hermes update` is fork-only**: It checks `origin` (your fork), not `upstream` (NousResearch). If your fork hasn't synced with upstream, you're stuck on the old version until you manually fetch and reset/merge. The "Already up to date!" message is misleading in this context — it means your fork is up to date, not that Hermes itself is on the latest version.
- **Hard reset loses fork history**: `git reset --hard upstream/main` discards all local commits. Before doing this, verify that local commits are either cherry-picks already in upstream (look for upstream PR numbers like `(#30858)`) or are safely stashed.
- **Editable installs need explicit reinstall**: After pulling new code, `pip install -e .` is required to pick up new dependency declarations. Skipping this step means the old dependency set is used, which can cause import errors for new features.
- **PRing a code change to the fork: sync the fork main first.** The install's local `main` tracks upstream (via `hermes update`), so the fork's `main` drifts tens of thousands of commits stale — even files that don't exist on the fork yet. A PR branched off the stale fork main balloons to the whole gap. Fast-forward first: `git fetch upstream main && git push origin upstream/main:main` (fork main is unprotected; it's a pure fast-forward). Then branch from the synced main and re-apply your change — the target file has usually changed since your local HEAD, so a saved `git diff` won't apply cleanly; re-apply the logical edits with the patch tool against the fresh version, then `git checkout main && git stash pop` to restore the live install's working tree.

- **PM dependency system — `no dependency environment is committed for this install` during an update is transient, not a real failure.** v0.21.6+ builds committed dependency generations via `pm/environments.py` under `~/.hermes/installs/<install_key>/environments/<id>/venv`, recorded in `~/.hermes/installs/<install_key>/facts.json`. An update can rebuild the whole tree (including a Python major-version bump); while it runs, every cron external worker fails its dependency boot with that `RuntimeError` and every cron job flips to `last_status: error` — it self-heals once `facts.json` commits the new environment. Diagnose before rotating keys or chasing the watchdog: read `facts.json` → `packages.venv.environment`; a lingering `source-completion-pending` file means the source tail is unfinished. The legacy in-tree `venv/` + `pip install -e .` is superseded by the committed generation.
- **A running `hermes update` blocks EVERY `hermes` CLI command** — any subcommand returns `source-update completion failed: an update is still running; wait for it to exit`. There is no bypass: wait for `source_completion.py --finish-update` to exit (watch `ps aux | grep source_completion`). A gateway restart can (re)trigger a pending update, which is why the CLI can go dead right after a restart.
- **`hermes update` resets the running source tree to the update target**, so any source edits sitting on an UNMERGED feature branch drop out of the live install until that branch is merged to the fork's `main` (or upstreamed). The commits stay safe in git history on their branch, but the live code no longer runs them. After an update lands, verify which commit the install is on (`git -C /usr/local/lib/hermes-agent log --oneline -1`) and re-apply branch-only changes if needed.
- **Stash conflicts on refactored code**: If you stashed changes to a file that upstream heavily refactored (e.g., extracted to a mixin), the stash will conflict. Prefer upstream's version — the refactoring is intentional and your old patch is likely obsolete.
- **`~/.hermes/config.yaml` cannot be edited with the file tools.** `patch`/`write_file` refuse it as security-sensitive configuration. Use `hermes config set <key> <value>` instead, which auto-coerces types: `hermes config set custom_providers '[]'` writes a real empty list (fixing the `custom_providers: '[]'` string drift that floods errors.log), and `hermes config get <key>` echoes the resolved value.

- **Stale `platform_toolsets` → "Unknown toolsets: <name>" warning.** Worker profiles cloned from `default` carry a `platform_toolsets` list naming toolsets a later Hermes version removed or renamed (observed dead names: `messaging`, `hermes-google_chat`, `hermes-homeassistant`, `hermes-teams`). Every worker spawn passes that list to `--toolsets` and the CLI warns per unknown name — harmless (the toolset is just skipped) but noisy. Diagnose by diffing the config lists against the live registry: `/usr/local/lib/hermes-agent/venv/bin/python3 -c "from toolsets import TOOLSETS; print(sorted(TOOLSETS.keys()))"`. Strip dead names from `platform_toolsets` (and the now-empty platform blocks) in every profile's `config.yaml`; verify each still parses with `yaml.safe_load`. Takes effect on next gateway restart — the live process serves a cached config.

- **Cannot restart the gateway from inside a gateway session.** `hermes gateway restart` and `systemctl restart hermes-gateway` are refused (even detached via `systemd-run`) because SIGTERM propagates to the agent's own child processes and kills the command mid-run. Hermes cron is no help either — the scheduler runs INSIDE the gateway. Workaround: write a one-shot script that runs `systemctl restart hermes-gateway.service` and schedule it via the SYSTEM cron daemon (`/usr/sbin/cron`, via `crontab`), a separate process. One-shot pattern: install a crontab entry for a specific future minute (`MM HH DD MM * /path/to/restart.sh`), then `crontab -r` after it fires.

- **Before rebooting the host, enumerate what won't auto-start.** Two things silently stay down after a reboot: (1) running-but-not-enabled systemd services — `for u in $(systemctl list-units --type=service --state=running --no-legend | awk '{print $1}'); do echo "$u -> $(systemctl is-enabled $u)"; done` and flag anything not `enabled`; (2) docker containers with `restart: no` — `docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' <name>` (these need a manual `docker compose up -d` after the box returns). `ssh.service` showing `disabled` is NORMAL on socket-activated Ubuntu — `ssh.socket` is `enabled` and brings SSH back. unattended-upgrades never reboots on its own (`Automatic-Reboot` is commented out), so the installed kernel waits for a manual `reboot`; the `dmesg`-clean SIGTERM cascade from a glibc upgrade is a service restart, not a boot (verify `uptime -s`).

- **A backup cron that commits archives to a git repo and "rotates" old ones grows the repo unboundedly — rotation trims HEAD only, and git keeps every committed blob in history forever.** The daily sanitized backup pushes ~50 MB tarballs to `hermes-backup`, then `git rm`s stale ones; that bloated the repo to ~16 GB across hundreds of commits while HEAD held ~116 MB. `git rm` reclaims nothing. Rule: back up archives to object storage (Tigris/S3), never git. If git is the only option, periodically rewrite history (`git filter-repo`/BFG) instead of relying on HEAD rotation.

## References

- `references/browser-diagnostics.md` — Diagnosing browser tool failures: Firecrawl config, playwright service, agent-browser fallback
- `references/curator-workflow.md` — Full skill library curation pass: status survey, duplicate detection, consolidation, pruning
- `references/dashboard-auth.md` — Dashboard auth gate + crash-loop (v0.21.6+): `--insecure` no-op, basic_auth/password setup, `/auth/password-login` endpoint
- `references/cron-automation.md` — Monitor-gated cron pattern: stable-signal monitor script, constant-when-idle output, CI-failure responder shape
