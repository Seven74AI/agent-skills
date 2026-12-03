---
name: claude-code-agents
provenance: agent-created
description: Use when delegating code/review to Claude Code (Anthropic).
version: 1.2.0
author: Hermes Agent
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [claude, anthropic, delegation, review, audit-fix-loop]
    related_skills: [claude-code, cursor, agent-dispatch, audit-fix-loop, implement-loop, github-auth]
---

# Claude Code Agents — delegation via the Claude Code CLI (Anthropic)

This is the PERSONAL dispatch policy for this Hermes install. The CLI manual (flags, modes, `--cloud`, Remote Access, LiteLLM backend) is the `claude-code` skill; load it alongside this one.

## When to Use

Delegating coding, PR review, research, or a repo audit to Claude Code after `agent-dispatch` has chosen Claude. The router owns that choice (VPS-local files or services, Cursor quota exhausted, or a step that must block for a decision). This skill is the Claude mechanics. This user runs Claude Code on an Anthropic Max subscription (see "This user's auth"). Headless loop work is local `claude -p`. Interactive `--cloud` cannot be combined with `-p` and is not a loop backend.

**Do not delegate NSFW/explicit work to Claude Code or Cursor.** Claude Code refuses NSFW/explicit content generation outright — it is a hard safety policy, not a framing problem: it will not write code whose purpose is sexual/NSFW output, and it flags photorealistic input images as possible real-person/minor regardless of generation metadata proving otherwise. Cursor cloud agents (Anthropic-backed) refuse the same way. For that class of task, build directly or use a non-Anthropic agent.

## Goal

Spawn a coder (push a branch; the parent opens the PR) or a reviewer (`--from-pr`, returns a VERDICT line) via `claude -p`, then apply the result. Approval and merge are `ship-pr`. The loops that orchestrate these agents are `implement-loop` and `audit-fix-loop`. This skill is the delegation mechanism.

## Prerequisites

- Install: `npm install -g @anthropic-ai/claude-code` (v2.x).
- Auth — ONE of (generic CLI options; this user's rule is below):
  - **Subscription (Pro/Max):** `claude auth login` (browser OAuth). Only the user can AUTHORIZE their account in the browser; the agent CAN drive the headless part (start the login in a PTY, hand over the URL, feed back the code — see below).
  - **API key:** `export ANTHROPIC_API_KEY=...` or `claude auth login --console`. NOT for this user's Claude Code dispatch — see below.
- Verify: `claude auth status --text` shows a logged-in account; `claude --version` ≥ 2.x. A valid login does NOT prove the subscription has Claude Code quota left — only a real `claude -p` run does.

### This user's auth (subscription OAuth only — never the API key)

This user runs Claude Code on their **Claude Max subscription via OAuth**, NEVER `ANTHROPIC_API_KEY`. The API key is reserved for VISION only (`auxiliary.vision`, model `claude-haiku-4-5`) — do not pass it to `claude`/`--bare` as a shortcut, even for a one-off audit. `--bare` requires the API key, so it is off-limits here too (upstream's "use `--bare` for CI" tip does not apply to this user). If an exported key is masking the OAuth login, run with `env -u ANTHROPIC_API_KEY` (see `claude-code` → Local CLI facts).

- **Check state:** `claude auth status` — `loggedIn: false` + `authMethod: none` means logged out. The credential lives in `/root/.claude/.credentials.json` under key `claudeAiOauth` (`subscriptionType: max`); an EMPTY `accessToken` and `refreshToken` there = the OAuth tokens were cleared and a fresh login is required (the refresh token is gone, so there is nothing to silently refresh).
- **Dispatch shape (not `--bare` + API key):** `claude -p '<prompt>' --model opus --effort high --allowedTools 'Read,Bash' --max-turns 50 --output-format json`, run FROM the repo dir (there is no `--workdir` flag). Under root, `--dangerously-skip-permissions` is refused outright — use `--allowedTools` + `--permission-mode acceptEdits` for unattended writes.

### Headless OAuth login (subscription auth, code mode)

`claude auth login` on a headless host prints a URL then waits at `Paste code here if prompted`. The agent CAN run this part: start it as a BACKGROUND PTY so it stays alive while the user authorizes, read the URL it prints, and hand the URL to the user. After they authorize, the browser shows an auth code that MUST be pasted WITH its `#state` fragment — the full value is `CODE#STATE`. Pasting only the part before `#` fails with `Invalid code. Please make sure the full code was copied.` Feed the full string via pty write (raw bytes), never a shell echo where `#` starts a comment. Confirm with `claude auth status --text` (shows the plan + org, e.g. `Claude Ultra account`).

## Model mapping

Phase → model is the table in `agent-dispatch`. This skill only says how to pass it on the CLI. It overrides upstream `claude-code` cost tip #8.

- Mechanical phases (coder, cross-check, consolidate, fix): `--model claude-sonnet-5-5` (`sonnet`), `--effort medium`. Delta audits use sonnet at `--effort high`.
- Reasoning phases (planning, full audit, review, research, convergence): `--model claude-opus-5-5` (`opus`), `--effort high`.
- `haiku` only for mechanical summary or dedupe, prompts under 100k tokens.
- Always pass `--model`. Never take the CLI default.
- Do not use `claude-fable-5-2` unless the user explicitly asks for it on one decision. `--model fable` is a valid alias. Avoid `claude-opus-4-8`.

**Model names.** A user says "opus 5.5"; the flag needs the `claude-` prefix (`claude-opus-5-5`, never `opus-5-5`). A wrong name fails with `Did you mean "..."?`. Confirm aliases with `grep -oE '"claude-[a-z0-9-]+"' ~/.claude.json | sort -u` (`claude-code` → Local CLI facts).

## Dispatch patterns (print mode)

**Hard rule — pull latest before ANY work, but never blind-reset locally.** Claude Code has TWO modes: `claude -p` (headless) runs LOCALLY in the real repo; `claude --cloud` (v2.1.322+, interactive-only — cannot combine with `-p`) runs on an Anthropic cloud sandbox. Headless `-p` dispatch is therefore ALWAYS local: run `git status --short` first to confirm no uncommitted/unmerged work (a `reset --hard` would destroy it), then `git fetch origin <base> && git merge origin/<base>` (or `git rebase origin/<base>`) — NEVER `reset --hard` locally. `reset --hard` is safe only in an ISOLATED sandbox (Cursor cloud, or an interactive Claude `--cloud` session) where there is no local work to lose.

**Dispatch location.** Backend choice is `agent-dispatch`. This skill's loop path is local `claude -p`. `--cloud` cannot combine with `-p` and is not a loop backend. Use local `-p` when the task needs files, services, or secrets on this machine. See rule 1 for host-load diagnosis.

Print mode (`-p`) runs one-shot, returns the result, exits — no interactive dialogs, no workspace-trust prompt. This is the automation path. Run each dispatch FROM the repo directory (`cd /root/projects/<repo> &&` or `subprocess(cwd=...)`) — **`--workdir` is NOT a Claude CLI flag**; it is silently ignored or errors. Put the prompt in a file (rule 5).

### Coder — fix a finding, push a branch (auto_create_pr equivalent: parent opens the PR)
```bash
claude -p "$(cat prompt.md)" \
  --model sonnet --effort medium \
  --allowedTools 'Read,Edit,Write,Bash' \
  --permission-mode acceptEdits \
  --max-turns 40 --output-format json
```
(Run FROM the repo dir via `subprocess(cwd=...)` — `--workdir` is not a flag.)
The prompt ends with the branch name to push (e.g. `fix/audit-round-N-<tag>`). Claude Code does NOT auto-open a PR — the PARENT opens it: `gh pr create --base main --head <branch>`. Same as the Cursor "cloud coder pushes branch, must be collaborator" gap.

### Reviewer — review a PR, return a VERDICT line
```bash
claude -p '<prompt ending: End with exactly one line: VERDICT: APPROVE|REQUEST_CHANGES|REJECT>' \
  --model opus --effort high \
  --from-pr <N> \
  --allowedTools 'Read,Bash' \
  --max-turns 40 --output-format json
```
`--from-pr <N>` RESUME a session linked to that PR — it does NOT load the PR diff. The reviewer must fetch and diff itself: `git fetch origin && git diff origin/main...origin/<branch>` (or `git show` the merge-base). Parse the verdict from the result, then apply: approve → App identity + `gh api .../merge`; request_changes → send the coder back to the SAME branch (resume its session, not a cold start). Brief the reviewer with the distinguishing facts (rule 7).

### Audit / cross-check / consolidate
Same print-mode shape, scoped tools:
- Audit (read-only, whole repo at a pinned SHA): `--allowedTools 'Read,Bash' --max-turns 50 --model opus`. The prompt pins the SHA with the local pull rule: if `git status --short` is not empty, stop; otherwise `git fetch origin && git merge --ff-only origin/main`, then check `HEAD`. Never `reset --hard` in this local brief.
- Cross-check: `--allowedTools 'Read,Bash' --model sonnet`.
- Consolidate (merge branches, run suite, push ONE branch): `--allowedTools 'Read,Edit,Write,Bash' --model sonnet --max-turns 60`.

`--output-format json` gives `{result, session_id, num_turns, total_cost_usd, usage, modelUsage}` — parse `result` for the answer, `total_cost_usd` for spend tracking, `session_id` to `--resume` later.

### Research Delegation (web-enabled agent)

Delegate research — current-state questions like "what models exist now", "how does technique X work", "what are the good/bad points of this model" — to a web-enabled print-mode agent rather than answering inline:

```
claude -p "$(cat research-prompt.txt)" --model claude-opus-5-5 --allowedTools "WebSearch,WebFetch,Bash" --max-turns 80 --no-session-persistence > /tmp/research-out.md 2>&1
```

- **Default: opus, `WebSearch,WebFetch,Bash`, 80 turns.** (A lighter variant used for short reasoned write-ups is `--model sonnet --allowedTools "WebSearch,WebFetch" --max-turns 12`; the opus default wins when in doubt, per the pinning policy.)
- The prompt must demand a URL for every factual claim (so the answer is grounded, not from the model's priors) and end with a concrete, actionable recommendations list. `WebSearch` + `WebFetch` are valid `--allowedTools` values; if unsure, probe with a 1-turn `claude -p "say ok" --allowedTools "WebSearch"` before the real dispatch. Write the brief to a file and `$(cat ...)` it (rule 5).
- **Pin the calendar year in the brief.** A "recently released" / "last month" query must state the current year explicitly — the agent searches whatever year you write and does NOT infer today's date. Write "October/November 2026" not "October/November". When the user names a model family ("it's from Alibaba"), add it as a constraint instead of leaving the agent to guess.
- **Pure analysis (a reasoned strategy/write-up, no code changes) stays read-only.** No `Edit`/`Write` (and drop `Bash` when the agent only needs to reason and check claims against the web) — this is the pattern for a "run <model> on X" request where the user wants a write-up, not a diff. Capture with `> out.md`, never `| tail` (rule 10).
- **Exception: if the deliverable is a FILE that must land in the repo (a reference note, a parameter table), allow `Write` and tell the agent to write that file directly.** A read-only dispatch will have the agent try to Write, get blocked, and fall back to a SUMMARY on stdout, so the `> out.md` redirect captures only the summary and the full content (tables, all rows) is lost. (Same rule as "Permissions in automation" below.)
- WebFetch-verify every cited URL before relaying it (rule 15).

## Permissions in automation

- `-p` has no interactive dialogs, but it does NOT auto-approve: a tool call that needs approval is **DENIED** (Manual-mode default since v2.1.302), and the run can still exit 0. Always check `permission_denials` in the JSON result (or `system/permission_denied` in `--output-format stream-json`) — non-empty means the work was blocked mid-run; treat it as needs-input/failure, never as success. To actually block for a decision, use the Agent SDK `canUseTool` callback, a `PreToolUse` `defer` hook, or `--permission-prompt-tool` — see the orchestrator notification contract (one queue, subscribe before dispatch, reply handle + deadline per ask).
- For unattended WRITES, use `--permission-mode acceptEdits` (auto-approve file edits, still prompt-less in `-p`) or `--allowedTools 'Read,Edit,Write,Bash'` to scope. `--dangerously-skip-permissions` auto-approves everything but is BLOCKED under root/sudo (Hermes runs as root) and, non-root, prints a BYPASS warning; in `-p` that warning is non-blocking. Prefer `--allowedTools` + `--permission-mode acceptEdits`.
- Scope hard: a reviewer should get `Read,Bash` only, not `Edit/Write`.
- **Pre-clone any repo a read-only investigation agent must inspect, and hand it the local path.** A `git clone` hits the approval gate that `-p` denies, the agent emits `NEEDS_INPUT`, and exits. Clone first (`env -u GITHUB_TOKEN gh repo clone <o>/<r> /tmp/<name> -- --depth 1`), then dispatch with `--allowedTools 'Read,Grep,Glob,Bash(git:*,ls:*)'`.
- **Let a child run its own gates.** Print-mode children frequently hit an approval wall on `npx vitest`/`npm test` (and on writes outside the repo) and skip them silently. Include `Bash(npx *)` in `--allowedTools` up front: `npx` is the vitest/tsc/prisma runner and is NOT matched by `Bash(npm *)`. Env-prefixed and long-running commands are NOT matched by either prefix — `env FOO=bar npx …` matches the first token `env`, and a backgrounded `npm run dev` never returns, so both hit the approval wall and the child silently skips them. For investigation/root-cause agents that must boot a dev server or run arbitrary builds, give `--allowedTools "Bash(*)"` and gate the risky bits with `--disallowedTools "Bash(git push*),Bash(gh*),Bash(flyctl*)"` instead of enumerating allowlist prefixes.
- A report/analysis agent whose DELIVERABLE is a written file (not a returned verdict) needs `Write` in scope — the read-only scope (`Read,Bash`) lets it run `git`/`gh` but silently blocks the file write, so it finishes the analysis, returns only a summary, and the full artifact is lost (you re-run at full cost). Grant `Edit,Write` in `--allowedTools`, or tell it to write via a bash heredoc (`cat > file <<'EOF'`), which `Bash` already permits. Belt-and-suspenders: do BOTH and also have it echo the full report as its final `result` so the content survives even if the write fails.

## Self-approve gap

The coder pushes branches as `Seven74AI` (GITHUB_TOKEN). A review posted as that same identity is self-approval and GitHub rejects it. Approve and merge through `ship-pr` (`hermes-sevenai-reviewer`). `authorAssociation: NONE` on the App's review is normal and still counts. Do not post the review with a shell `gh -f body=...` built by an LLM — that leaks the environment. Use the token script `ship-pr` names.

## Concurrency & isolation (local by default; `--cloud` = isolated sandboxes)

Multiple `claude -p` processes CAN run in parallel on one machine. Isolate them (or use `--cloud` so each agent gets its own remote sandbox and the local-tree races below vanish) — see rule 18 (parallel coders clobber) and rule 19 (don't touch the tree mid-flight):
- **Separate git worktrees** per concurrent agent so their `git checkout`/branch writes don't collide: `git worktree add ../<repo>-w<k> <base>` then run the agent FROM that worktree dir (`subprocess(cwd=...)`). (`claude -w <name>` does this itself: `.claude/worktrees/<name>` + optional `--tmux`.)
- Each agent is a separate OS process — kill it and the work stops (no orphaned cloud agent, the OPPOSITE of Cursor).
- Clean up worktrees + tmux sessions after (`git worktree remove`, `tmux kill-session`).
- **`gh pr create` breaks after you add git worktrees** — it resolves head/base SHAs through the local git context and returns `Head sha can't be blank ... No commits between main and <branch>` even though the branch is pushed and ahead. Workaround: create the PR via the GitHub MCP `create_pull_request` tool (owner/repo/title/head/base) instead of `gh pr create`. Also keep LOCAL `main` synced (`git fetch origin main:main`) — a stale local `main` (behind origin/main) makes `gh` report bogus "no commits between" errors.
- **A `git worktree` does NOT share `node_modules` (or `.env`).** Each parallel local coder must run `npm ci` (slow, minutes) + copy `.env` before its gates/tests run — 4 worktrees = 4 installs. And the repo's `.husky/pre-commit` hook usually runs the FULL test suite on commit, which FAILS in a fresh worktree (missing generated types, wrong node version, unrelated test timeouts) and blocks the commit. Instruct local coders to commit with `--no-verify` (the dispatcher's `run_gates` + CI are the authoritative gate), or skip worktrees entirely and SERIALIZE coders in the main repo (which already has `node_modules` + `.env`), one `git checkout -b` at a time. Serialization is slower wall-clock but zero install cost and no shared-workdir race.
- The "never mutate the working tree while a background suite runs" rule is MORE important now — the agent shares the machine with your own tests.

## Parallel slices

The build loop is `implement-loop`. Claude worktree setup for one wave of that loop is `implement-loop/references/claude-worktrees.md`. Folding the branches into one PR is `agent-dispatch/references/consolidation.md`.

When a PRD is broken into vertical slices with dependencies, implement them with Claude in **dependency waves**: run every slice whose blockers are already merged in parallel, each agent in its own git worktree so parallel edits never collide (rule 18). The procedure and its pitfalls are in the worktree reference, not repeated here.

## Rate limits (same exhaustion risk as Cursor on-demand)

Anthropic subscriptions cap Claude Code usage (Pro is limited, Max ~5h/day; the limit also throttles long sessions and parallel runs). `claude /usage` (interactive) shows the remaining quota. Mitigate: `--max-turns` (prevent runaway), `--max-budget-usd` (spend cap, min ~$0.05), `--effort low/medium` for coder phases, `--fallback-model haiku` for overload, and DON'T run audit+review+coders all in parallel against a tight subscription. A `usage_limit`/`billing_error` in the stream is the exhausted-quota signal — same recovery as Cursor: reduce parallelism, wait for the cycle, or switch auth.

## Differences vs Cursor cloud agents (what changes, what doesn't)

- **Local by default, `--cloud` available.** Plain `claude -p` runs in the real repo workdir (no stale-clone problem, but local process death = agent death, and it competes with your terminal/suite for CPU/disk). `claude --cloud` runs the session in an Anthropic cloud sandbox instead — offload the VPS and get Cursor-like isolation, at the cost of no direct access to the local repo (the sandbox works on a checkout, so local-file edits go through git).
- **No `open_as_cursor_github_app` / `auto_create_pr` / `pr_url`** — replaced by `--from-pr <N>` (review context), parent-opened PRs, and `--allowedTools`. The "cloud coder can't open a PR on the fork → parent opens it" gap is now the DEFAULT, not a fallback.
- **Model split is opus/sonnet, not grok/composer.** Verify the phase mapping before every dispatch, not once.
- **The audit-fix-loop methodology is unchanged.** Lenses, boundaries, levers, a user check before round 1, cross-check, parent classification, one PR, a VERDICT review, then `ship-pr`. The bundled dispatchers that exist are `audit-fix-loop/scripts/dispatch-audit.py` (Cursor) and `claude-audit.py` (local `claude -p`). There is no `.hermes/audit/` script set to rewrite.
- **GitHub auth for the agent:** Claude Code pushes via whatever git credential is in the env (GITHUB_TOKEN / hosts.yml). Same `env -u GITHUB_TOKEN` → hosts.yml fallback as the parent when the token is stale.

## Dispatch rules (this install)

### Where it runs, what to load, how to brief

1. **Plain `claude -p` runs locally; `--cloud` runs on Anthropic's cloud.** Without `--cloud`, the agent loop and every tool it spawns (tests, builds) run on the HOST and consume host CPU/RAM; only model inference is in the cloud. With `--cloud` (v2.1.322+), the session runs in an Anthropic cloud sandbox — offload the host for anything that doesn't need local files. On a shared VPS, concurrent LOCAL agents ARE a load source: diagnose with `ps -eo pid,ppid,cmd | grep claude` and trace the parent chain up to the gateway PID to see which Hermes profile dispatched them.
2. **Implementation tasks have a governing loop the parent must load explicitly.** "Implement these issues" or "run full auto" loads `implement-loop`. A one-time clean-up of an existing repo loads `audit-fix-loop`. Neither frontmatter sets `disable-model-invocation`, so load the matching skill by name before writing a dispatch. The parent does not self-code feature work: classify each item, dispatch one coder per disjoint slice, consolidate into one PR, dispatch a review, then merge through `ship-pr`. Refactor debt is deferred and surfaced by default.
3. **Delegate substantial implementation to a Claude agent — hand-edit only small, already-diagnosed patches.** The user's workflow is agent-driven coding; a multi-file stage (wiring adapters, fixing a library API mismatch, a coordinate-frame fix) goes to `claude -p` with a prompt file, not turn-by-turn file edits. Inline edits are for one-line version pins or a fix you fully diagnosed while already holding the state — this is the only exception to rule 2's "parent does not self-code". If you're patching the same file across many turns, that's the signal to dispatch.
4. **Load the skill(s) that govern a task BEFORE writing its dispatch prompt — the skill already holds the correct approach and pitfalls, and a prompt written from memory re-makes decisions it resolved.** A dispatch once told an agent to download a 280 MB asset on the VPS + bake it, when `modal-gpu` already said to download INSIDE Modal into a Volume (~10× faster over GCP bandwidth). `skill_view` every domain the task touches (modal, git, a library/API) and fold its pitfalls into the prompt's 'verified state' + 'pitfalls' sections; a prompt that contradicts a loaded skill is a bug to fix before firing, not a fresh opinion.
5. **Write every non-trivial prompt to a FILE and pass it via `claude -p "$(cat prompt.md)"` — and for coding tasks, give it four sections.** Inline `-p "..."` prompts break: backticks and `$()` inside double quotes are shell-expanded (code refs arrive as `Command 'x' not found` / `syntax error`), and briefs full of quotes, bullets and backticks break an inline quoted string. The file form survives all of it (or use `--append-system-prompt-file`). For a coding/implementation task the file has four sections: (a) verified current state — what already works, "do NOT redo" (gives the agent ground truth instead of letting it rediscover the repo), (b) working version pins + hard constraints, (c) pitfalls already hit in this work, (d) the bounded task + acceptance criteria. A bare one-liner makes the agent re-derive state and waste turns; a good prompt file turns one dispatch into a working diff.
6. **Scope each dispatch to ONE bounded stage, not "build the whole remaining pipeline".** A huge dispatch makes the agent stop at the first blocker and ask for direction mid-run. Dispatch per stage, then feed the previous stage's verified result into the NEXT prompt. Drive the loop yourself ("don't stop until complete") — the agent does the code, you do the sequencing.
7. **Brief a review/verification agent with EVERY fact that distinguishes hypotheses, not just a symptom summary.** State the comparison case and what is already ruled out ("the same code runs fine elsewhere", "X is off the hot path", "Y is measured at single-digit ms"). An undersold differential fact sends the agent down a false root-cause path and costs a second full dispatch to correct — supplying the distinguishing facts is the brief's job, not the agent's to rediscover.
8. **Pin the repo's formatter in every coder prompt — name the exact command and forbid others.** A coder left to its own defaults runs `prettier` on an oxfmt repo (or any wrong formatter), leaving a large whitespace-only diff that bloats review and invites merge conflicts. State the exact format command (e.g. `npm run format`) and "do not run prettier or any other formatter" in the dispatch prompt.
9. **Agents burn turns blocking on slow remote probes (Modal image builds, GPU cold starts) and hit `--max-turns` with nothing done.** Before dispatching, do the cheap diagnosis yourself (read the GLB/data file, grep the source) and hand the agent the answer or the fast path; explicitly direct it to "diagnose from local data, verify with ONE remote run" instead of polling a 20-min build. If it returns "Reached max turns" after waiting on a probe, re-dispatch with that constraint spelled out.

### Capturing and verifying results

10. **Capture `claude -p` output to a FILE, not `| tail -N`.** The background-completion notification truncates the result to ~2KB, and `tail` truncates a long write-up, so piping a long review through `tail` loses the top of a structured report (e.g. the `[must-create]`/`[must-update]` section) and forces a full re-run. Redirect to a file OUTSIDE the repo (`claude -p ... > /tmp/review.txt 2>&1`, or `> out.md` for a research write-up) and `read_file` it instead.
11. **Verify the agent's self-reports — they are claims, not facts.** A subagent's "pushed branch X, tests green" is a self-report: confirm with `git ls-remote --heads origin <branch>` + `git show <sha>`, re-read `git diff main...<branch>` before merging, and run the tests it claims passed yourself (`-q`, watch for a hang vs a green exit — an agent once reported "176 tests pass" while a test actually hung (180 s timeout) because its own change introduced the regression and it never re-ran the full suite). Print-mode children often skip gates silently on the approval wall (see "Permissions in automation" for `Bash(npx *)`). `git status`/`git log` to confirm what it actually committed (it frequently leaves work uncommitted), and independently confirm any "verified"/"works"/"committed as X" before repeating it to the user. Its commit may also sweep in scratch files (`.coder/*.md` dispatch logs) via `git add -A` — review `git status --short` before committing its work. For an artifact it claims it wrote/downloaded locally (a Modal render, a fetched file), check the local file's mtime is fresh AND its md5 differs from the source/volume copy — an agent claimed "`/tmp/X` written" while the local file was still the stale prior render (unchanged mtime+size); the new output was sitting on the Modal volume, undownloaded.
12. **When an agent writes a shell script that drives an external CLI (modal, gh, ffmpeg, ffprobe), read the script and verify its flags against the CLI before letting it run — agents invent flags.** `modal volume get -f` (no such `-f`) silently killed a run *after* a full paid TRELLIS job had already finished writing the mesh, wasting the whole cycle. A 5-second check — `modal volume get --help`, or just `read_file` the script the agent wrote — catches it before launch. "The drivers are running" is not verification that the commands inside them are valid: the process can be alive while the next line in its script is an invalid flag.
13. **Vision-check rendered output yourself before relaying an agent's visual verdict — a Claude agent cannot see its own renders.** When a dispatch produces images or video, its "looks good / wave visible / smile applied / upright" claims are guesses, not observations: it has no vision, so it cannot tell a static T-pose from an animating character. Twice in one session an agent reported a natural pose and a light smile while the extracted frames showed a stuck T-pose and a blank face. For any render/MP4 the agent produces, extract frames (ffmpeg `select='eq(n\,N)+...'`) and `vision_analyze` them yourself, and report the vision finding — not the agent's self-report — as the truth. This is the visual twin of rule 11: the render is ground truth, the agent's words are not.
14. **An agent cannot hear audio, so its "sounds natural / human" is a guess — and metrics don't catch it either.** A TTS A/B returned "WER 0% for all voices, no hallucinations" while the user's listening test found both English voices robotic and only one French voice human: WER measures script fidelity, not naturalness. For any voice/audio/A-B task, generate a matrix of candidate voices (label + m4a) and have the USER listen and pick; never relay an agent's audio-quality claim or a metric-only verdict as fact. This is the audio twin of rule 13.
15. **A research agent's cited URLs can be fabricated or dead — WebFetch-verify each link before relaying it to the user.** A listing report cited a character under the wrong vendor slug and the URL 404'd when the user clicked it. When an agent returns links/listings/products, fetch each URL and confirm it loads (non-404) before telling the user it exists; for research dispatches, mandate in the prompt "fetch-verify every cited URL, report dead links separately". A citation that 404s is a hallucination, not a typo.
16. **High-stakes verification gets TWO passes: yours + an independent `claude -p` review.** When the ask is "is this correct", "did we regress", or "are the docs current", do your own read AND dispatch a separate read-only review agent — the user expects both. A fresh agent without this session's context catches what you're blind to from building the change (it has caught a real bug the local gates passed).
17. **Reviewing a fix/revert — check hunk independence and docs-as-root-cause.** (a) A fix that reverts the "bad half" of a multi-purpose commit can over-revert: a change bundled in the SAME commit may be a separate correct fix that must be KEPT, and reverting it reintroduces the bug it fixed (a by-id lookup that fixed an index-shift race looked "coupled" to an ordering bug but wasn't). Verify each hunk against `git show <commit>`, not the diagnostic brief's "coupled"/"unrelated" labels. (b) When a regression traces to self-contradictory docs ("insert at front (FIFO)"), the docs are the root cause — a fix round "corrected" the code to match the wrong half. Fix the docs AND the tests that encode the wrong reading alongside the code, or the next audit round re-breaks it from the same wording.

### Parallelism and process management

18. **Parallel coders on ONE tree clobber each other's `git checkout`.** If several `claude -p` instances run in the same directory and each does `git checkout -b <branch>` (the implement-loop coder pattern), one instance's checkout resets another's in-flight work — last-writer-wins, silently dropped commits. For git-branching coders, isolate each with `-w/--worktree` (isolated worktree at `.claude/worktrees/<name>`), `/batch` (auto-creates worktrees), or a manual `git worktree add` (Parallel Slice section); a bare `git worktree` has no `node_modules`, so `npx vitest`/`tsc` fail in it — symlink `node_modules` or `npm ci` first (see Concurrency & isolation). When you can't isolate, dispatch coders SEQUENTIALLY and verify each one before starting the next.
19. **Don't edit or run tests on a tree while a dispatched coder is mid-flight — and commit your own work before its commit lands.** A background `claude -p` in the same directory leaves a PARTIAL state (half-created types) that fails the parent's test run with parse errors, and its final `git add -A && commit` sweeps the parent's uncommitted edits into the child's commit (mixed, hard to untangle). Do the parent's own edits/tests only against a clean tree: commit or stash before dispatching an agent that ends in `git add -A`/`commit`, and wait for the child to finish before running the suite.
20. **A killed or timed-out `claude -p --output-format json` run writes NOTHING — resume it, never re-dispatch first.** The JSON is emitted only at the end, so a timeout leaves a 0-byte file and the whole answer is discarded. The work is not lost: the session persists at `~/.claude/projects/<escaped-cwd>/<uuid>.jsonl`. Find the newest `.jsonl` there and resume with `claude -r <uuid> -p "continue, deliver the final report"` — all prior investigation context is in the session file, so the resume costs a fraction of a fresh run (a fable investigation resumed for ~$0.50 vs a full re-dispatch). Never re-dispatch from scratch before trying the resume. Corollary: give long/high-effort runs (fable, opus+high) a generous timeout or background them — but if one dies, resume it, don't re-run.
21. **An empty or frozen agent log does not mean the agent is dead — diagnose the process tree before killing it.** `claude -p` stdout only carries the agent's TEXT responses, not its tool activity, so during one long tool call (a foreground `modal run`, a big image build) the log legitimately stays empty. Check what it is actually doing with `ps --ppid <agent_pid>` / `pstree -p <pid>`: live `sleep`-poll loops, `modal run`/`uv run` orchestrators, or `nohup` render processes mean it is working, not hung. The opposite failure also exists: an agent that launches a render in the background and polls it can FREEZE on 'waiting on renders' even after the render already finished ('RENDERED' / 'App completed' in `modal app logs`) because its poll never detects completion — the log is stuck but the work is done. Confirm the output already landed in the Volume (`modal volume ls`), then kill the stuck poller and re-dispatch a retrieve-only step instead of re-running the render.
22. **A `while pgrep -x claude` heartbeat monitor matches EVERY claude process on the host, not just the agent you dispatched — scope the watch to the specific PID.** Other sessions/projects run their own claude agents concurrently, so a name-based watchdog keeps reporting "still running" after the target already exited. Watch `ps -p <pid> -o pid=` (or `kill -0 <pid>`) instead, poll log growth / `stat` inside the same loop, and kill the monitor once the target PID is gone — the completion you act on is the TARGET's `terminal(background)` exit, not the monitor's heartbeat.

## Pitfalls

- **`claude` may use `python` not `python3`** — on a host without a `python` symlink its Bash commands fail on first try; it self-corrects, but prefer stating the exact command in the prompt.
- **`--max-budget-usd` min is ~$0.05** (system-prompt cache creation); lower errors immediately.
- **`--max-turns` is print-mode only.** Ignored in interactive sessions.
- **JSON output needs enough turns** — a coder told to write code AND report with `--output-format json --max-turns 3` hits `error_max_turns` before it finishes. Give coders 40+, reviewers 30+.
- **`-p` must run FROM the right directory** — set the subprocess `cwd` to the repo/worktree dir (`--workdir` is NOT a flag), or the agent edits the wrong tree.
- **An empty/short `result` is not failure** — check the repo state (`git log --oneline -3 origin/<branch>`, `git show --stat`) before re-dispatching, same as the Cursor empty-summary rule. And an empty summary can hide a silent regression — run `tsc --noEmit` / `npm run build` yourself after.
- **Parallel agents on one repo conflict on branch state** — see rule 18.
- **`--dangerously-skip-permissions` errors out entirely under root/sudo** — `cannot be used with root/sudo privileges for security reasons`. Hermes runs as root, so never use it; use `--allowedTools 'Read,Edit,Write,Bash,...' --permission-mode acceptEdits`. Non-root interactive mode defaults the accept dialog to "No, exit" (Down+Enter to accept); in `-p` it's otherwise a non-issue.
- **In-session subagents need `Task` in `--allowedTools`.** Claude Code's subagent tool is `Task`, not implied by `Read,Edit,Write,Bash`. A workflow that fans out internally (e.g. BMAD's `bmad-build-auto`) halts with `no subagents` unless `Task` is whitelisted. Add it only when the task spawns subagents — parent-side fan-out (N separate `claude -p` processes) does not need it.
- **Redirect stdout OUTSIDE the repo** — a `> result.json` in the workdir leaves an untracked file that fails any clean-tree gate (BMAD's build, some pre-commit hooks) before the agent starts. Redirect to `/tmp` or the scratch dir.
- **A subscription exhausts mid-batch** — the earlier parallel agent burns the shared daily quota and the later ones `usage_limit`-fail. Run the expensive phases (audit, review) SEQUENTIALLY when on a subscription, and watch `total_cost_usd` per run.
- **`git add -A` in the repo sweeps untracked `.hermes/audit/` dispatch scripts into the commit** — the local `.hermes/` dir (dispatch scripts, `__pycache__/`, audit reports) is NOT gitignored, so `git add -A` commits it all plus stray `docs/`. Stage only the touched SOURCE files (`git add <paths>`, or filter `git diff --name-only`), never `-A` from a repo that has local tooling. To undo an accidental sweep after push: `git reset --soft HEAD~1 && git restore --staged .hermes docs && git commit --no-verify -m ... && git push --force-with-lease` (own feature branch only — never rewrite a shared/protected branch).
- **PR CI conclusion is NOT in the GitHub MCP `get_pull_request_status`** — on this fork it returns empty `statuses`/`total_count 0` even while CI runs. Poll the real run by head SHA: `env -u GITHUB_TOKEN gh api repos/<o>/<r>/actions/runs?head_sha=<sha> --jq '.workflow_runs[0].conclusion'` (also `?branch=<b>`). Wait for `success`/`failure` (null = still queued/in_progress) before merging; set a background poll-and-notify watcher rather than re-checking by hand.
- **Scope `--allowedTools` to the task's edit shape.** A refactor that renames a symbol across dozens of files (import sweep, find-replace) needs `Bash(sed *)` / `Bash(python3 *)` / `Bash(find *)` in the whitelist — scoping to only `Bash(git *),Bash(npm *),Bash(grep *)` blocks the bulk edit mid-tree and the coder hands back a half-refactored, tsc-broken repo. When a coder is blocked mid-refactor (bulk edit, or an environment problem like a stale e2e DB / held port), the parent finishes the mechanical tail: run the coder's own rewrite script + verify, or commit its uncommitted fix and mark it pending env verification — never let one stuck slice stall the queue.
- **Prove a suite failure is pre-existing before treating it as a regression.** A full-suite run surfaces failures in files the change never touched. `git checkout --detach <base-sha>` and run that one test in isolation (`npx vitest run <file>`); if it fails there too it is pre-existing — flag it, don't fix it in this round. ~30s and it stops you chasing an unrelated red test as your own regression.
- **Consolidate the round through `agent-dispatch/references/consolidation.md`.** Keep both sides. Do not restate the cherry-pick procedure here.
