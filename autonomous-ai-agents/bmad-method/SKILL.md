---
name: bmad-method
description: Use when installing, setting up, or running the BMAD method.
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [bmad, claude-code, orchestration, headless, ai-sdlc]
    related_skills: [claude-code-agents, claude-code, audit-fix-loop, implement]
---

# BMAD Method — orchestration via Claude Code

## When to Use

Installing, setting up, or running the BMAD method (github.com/bmad-code-org/BMAD-METHOD) as the worker engine for AI-assisted delivery. BMAD is a set of skills that run INSIDE an AI coding tool (Claude Code, Cursor, Codex). Hermes orchestrates by dispatching natural-language instructions to `claude -p`; the BMAD skill triggers inside the worker. This skill is the install/setup/dispatch mechanics and the pitfalls.

## Architecture

- Skills are THIN RENDER WRAPPERS: each SKILL.md is a stub telling the agent to run `uv run {project-root}/_bmad/scripts/render_skill.py --project-root {project-root} --skill {skill-root}` then follow the printed workflow. The real workflow renders at runtime into `_bmad/render/<skill>/.../step-*.md` step files.
- Render runtime = uv + Python; Node is only for the `npx skills` installer. BUT the build's test/verify steps still need the REPO's own toolchain (the pinned node version, deps) — the cloud env must provide it, or the build fails at the test step even though the render succeeded. See references/default-env.md for baking node into the env.
- Two modules. core-tools (12 skills): `bmad` (help/router/setup), bmad-customize, bmad-deep-recon, bmad-forge-idea, bmad-review, bmad-shard-pro, bmad-ingest, bmad-brainstorming, bmad-advanced-elicitation, bmad-facilitate, bmad-party-mode, bmod-core-tools. method (16): six named agents `bmad-agent-{analyst,architect,dev,pm,po,ux-designer}` plus bmad-build, bmad-build-auto, bmad-code-review, bmad-architecture, bmad-ux, bmad-qa-generate-e2e-tests, bmad-retrospective, bmad-walkthrough, bmad-project-context, bmod-method.
- Headless entry point = `bmad-build-auto` ("...end to end WITHOUT human interaction... usually by an orchestrator"). `bmad-retrospective` also supports `-H/--headless`.

## Install (project-scoped, isolated)

```bash
cd <repo> && git init -q . 2>/dev/null   # if new
npx -y skills add bmad-code-org/BMAD-METHOD/skills/core-tools --skill '*' -a claude-code -y
npx -y skills add bmad-code-org/BMAD-METHOD/skills/method --skill '*' -a claude-code -y
```

- Default scope is project → skills land in `<repo>/.claude/skills/` (copy mode), isolated from `~/.claude/skills`. Do NOT use `-g/--global` unless every project should be affected.
- `--list` (without `--json`) previews available skills read-only. The CLI detects the environment and installs non-interactively — no prompts to handle.
- Pin the version: `main` is pre-release and moving (v7 preview, version string `6.13.0-next`). Pin by commit SHA in the install source — `npx skills add "bmad-code-org/BMAD-METHOD/skills/core-tools#<sha>" --skill '*' -a claude-code -y --copy` — because the generated `skills-lock.json` (v2) stores a per-skill content hash but NO commit field, so the lockfile alone does not pin the commit. Never run `bmad setup` or `skills update` unattended — they invoke `npx skills update` and silently move you to a newer (breaking) v7. Vendoring the skills + `_bmad/` into the repo makes the commit itself the pin: nothing is fetched at runtime.

## Setup (_bmad)

```bash
uv run --no-cache .claude/skills/bmad/scripts/setup.py --project-root <repo> --skill .claude/skills/bmad --status   # read-only check
uv run --no-cache .claude/skills/bmad/scripts/setup.py --project-root <repo> --skill .claude/skills/bmad           # creates _bmad/ + runtime
```

- `--status` prints one JSON object; `bmad_exists:false` + `next:"bmad setup"` means setup is needed. Setup is non-interactive when `pending_questions` is empty.
- Config lives in `_bmad/config.toml` (project_name, output_folder default `_bmad-output`). Overrides go in `_bmad/custom/`.
- Output/ticket tree lands in `_bmad-output/` — gitignore it OR commit it (durable plans/results live there); decide once per repo.

## Headless dispatch (works under root)

```bash
cd <repo>   # MUST run from project root — render_skill finds _bmad/ upward from cwd
claude -p "Run the bmad-build-auto skill to implement this intent, oneshot route: <task>" \
  --model sonnet --effort high \
  --allowedTools 'Read,Edit,Write,Bash,Task' \
  --permission-mode acceptEdits \
  --max-turns 80 --output-format json \
  > /root/.hermes/cache/scratch/<name>.json   # redirect OUTSIDE the repo
```

- `Task` in `--allowedTools` is REQUIRED — the workflow spawns in-session subagents (Claude Code's Task tool). Omit it → halt `no subagents`.
- `--dangerously-skip-permissions` is blocked under root/sudo. Use the `--allowedTools` + `--permission-mode acceptEdits` shape.
- Invoke by skill NAME in the prompt so Claude Code matches the skill.
- A successful run ends `status: built`, commits LOCALLY, NEVER pushes. Hermes does push/PR/App-identity merge afterward — the parent-opens-PR pattern is unchanged.
- Budget: a ~10-line feature ≈ sonnet/high + quick review = ~$0.30, ~1 min, ~20 turns. Knobs: `--set workflow.review=none|quick|thorough`, `--set workflow.route=oneshot|full`; the ticket's `risk` (low/med/high) decides review depth.

## gds module (Game Dev Studio)

`gds` is a third installable module (`--modules bmm,gds`), with its own skill set: gds-create-story, gds-dev-story, gds-sprint-planning, gds-check-implementation-readiness, gds-create-epics-and-stories, gds-create-game-brief, gds-gdd, gds-game-architecture, gds-code-review, gds-agent-game-{dev,solo-dev,architect,designer}. Config lives in `_bmad/gds/config.yaml` (keys: `game_dev_experience`, `communication_language`, `document_output_language`, `user_name`, `planning_artifacts`, `implementation_artifacts`).

Dispatch is the SAME `claude -p` shape as bmm, with these differences:

- Invoke by gds skill name in the prompt: "Run the gds-create-story skill to create story 1.1".
- Add `WebSearch,WebFetch` to `--allowedTools` for gds-create-story — it runs a web-research step for latest library versions; the bare `Read,Edit,Write,Bash,Task` list starves that step.
- gds skills do NOT auto-commit (their `on_complete` is empty; no workflow step commits). The parent verifies the artifact, then commits+pushes. Tell the worker explicitly "do not commit or push" when you want to control the commit.

Story lifecycle (tracked in `{implementation_artifacts}/sprint-status.yaml`): `backlog` → `ready-for-dev` (gds-create-story writes `{story_key}.md` and flips the entry) → `in-progress` (gds-dev-story) → `review` (gds-dev-story step 9; then run gds-code-review with a DIFFERENT LLM) → `done`. Story keys are `epic-story-name` (e.g. `1-1-project-scaffold`). gds-dev-story auto-discovers the FIRST `ready-for-dev` story when given no path — pass the story path to skip discovery. Read results from sprint-status.yaml and the story file, never the worker's chat summary.

Create stories just-in-time, one at a time — never batch-materialize the whole backlog. `gds-create-story N` reads story N-1's Dev Agent Record, file list, and review feedback to write story N's guide, so files for later stories written before the earlier ones are implemented are stale on arrival. The visible backlog already lives in sprint-status.yaml (or a GitHub Issues ticket store); per-story files are a just-before-dev artifact. Batching also costs ~$1.70 × N in create-story runs.

gds stories are larger than bmm tickets — use `--model opus` (create-story, which runs a web-research step, ≈ $1.70; dev-story larger still). Budget per story, not per feature.

When the designer runs the gds skills inside Claude Code themselves, they push to a `claude/<slug>` branch and ask Hermes to "update/deploy". That loop is: `git fetch` → if a `claude/*` branch is ahead of `master`, `git merge --ff-only origin/claude/<slug>` → `git push origin master` → rebuild + verify the client → `curl -s https://<host>/ | grep -oE '/assets/index-[^"]*\.js'` to confirm the new asset hash is actually served. If `git log HEAD..origin/master` is empty but a `claude/*` branch advanced, the work is unmerged on the branch — merge it before rebuilding.

## Cursor cloud agents

BMAD also runs on Cursor cloud agents (cursor_sdk), but the managed cloud VM (`type='cloud'`) has no `uv` by default, so the render command fails `uv: command not found` (exit 127). Two ways to get uv:

- **Build (persistent, recommended, SMOKE-TESTED CONFIRMED):** bake uv into a Cursor cloud "Build" — full verified recipe in references/default-env.md. Confirmed end-to-end: uv lands at /usr/local/bin (on PATH in agent shells), sudo works in the install step, dispatch via env=CloudEnvironment(type="cloud", name="...") boots from the Build. No per-run bootstrap.
- **Per-run bootstrap (works today):** tell the agent to `pip install uv` first (uv 0.13.x at `~/.local/bin/uv`), then render + workflow. Verified: full build-auto completed (plan → code → quick-review → verify → commit), status `built`, test passed. ~30-60s overhead per dispatch (VM is ephemeral).
- Subagents are supported on Cursor (a `generalPurpose` quick-review subagent ran, blocking, one message) — the workflow's subagent step did not HALT.
- The cloud VM is EPHEMERAL — uv does not persist between runs; every dispatch needs the bootstrap (~30-60s).
- "Commits locally, never pushes" is meaningless on Cursor: the sandbox clone is discarded, so the agent MUST push a branch back to origin for Hermes to see the work. Hermes then fetches + opens the PR. Verified: pushed branch `cursor/<slug>` carrying the files.

Verdict: for OFFLOADING the VPS, Cursor managed cloud + a Build (uv baked) is the cleanest fully-headless path; Claude managed cloud already has uv but has no one-shot `claude -p --cloud` — fire a routine and poll `RemoteTrigger get_run_log` (recipes in references/default-env.md). `claude -p` LOCAL is the cheap fallback (model on sub, only shell/tests on the VPS). Self-hosted envs (ccpool / Cursor machine) do NOT offload, and ccpool is Team/Enterprise-only.

## Orchestration model

BMAD uses ONE `claude -p` session that fans out internally via Task subagents. The audit-fix-loop spawns N SEPARATE `claude -p` processes (one per lens). A Hermes→BMAD adapter dispatches one `claude -p` per ticket; it does not fan out itself.

## Artifacts (BMAD's durable context)

- Plan file `<type>-<slug>-plan.md` (or `plan-<slug>.md` for free-text intent) in `_bmad-output/`: frontmatter `status/route/risk/review/baseline_revision/deferred`, an `<intent-contract>` (problem + approach), Review Triage Log, Verification commands.
- Ticket tree `tickets.toml` + IDs like `1.2`, driven by `tickets.py` (`find`, `mark <ref> <status>`, `status`). Store options: repo (default) or GitHub Issues/Jira/Linear/Notion/Trello.
- Read results from the plan frontmatter / `tickets.py status`, never the agent's chat summary — chat output is not proof of success.
- `bmad-retrospective` (headless-capable) produces the epic retrospective that feeds the next plan.

## Pitfalls

- **Clean-tree gate halts on ANY untracked file** — including the harness's own `> out.json` if it lands in the repo. Redirect outside the repo and pre-clean (`git status --porcelain` empty) before dispatch. A halt is recorded, not skipped.
- **The build commits locally, never pushes** — confirm with `git log -1` / the commit SHA in the plan, not the agent's self-report.
- **`_bmad-output/` is untracked by default** — it dirties the tree and blocks the NEXT run unless gitignored or committed.
- **BMAD is not Hermes-native** — its skills run inside the worker, not Hermes; the bridge is natural-language dispatch, no direct skill interop.
- **Version volatility** — `main` is pre-release; pin the install, never deep-integrate against skill internals.
- **The worker cannot write `.npmrc` (and similar dotfiles) — Claude Code's permission harness flags them "sensitive file" and denies the Write.** The dev agent will not work around it and leaves the task unchecked. The orchestrator writes the file directly (its own file tools are not under that harness) and flips the story status.
- **gds-dev-story leaves the story `in-progress`, not `review`, when it hits an item only the orchestrator/user can resolve** (repo-settings changes like enabling GitHub Pages, or a file write the harness denied). Resolve those items, then mark the story `done` in sprint-status.yaml and the story file yourself.
- **Verify the implementation, not just the worker's summary.** After gds-dev-story, independently run `npm ci && npm run typecheck && npm run lint && npm test && npm run build` before committing — the agent's "all checks pass" must be reproduced.
- **A GitHub Actions Pages `deploy` job gated on `github.event_name == 'push'` is SKIPPED by `gh workflow run`** (which fires a `workflow_dispatch` event). Trigger the Pages deploy by pushing to the branch, not by re-running the workflow.
- **Enabling GitHub Pages is a repo-settings change — ask the user first.** `gh api -X POST repos/<owner>/<repo>/pages -f build_type=workflow` flips `has_pages` on; the `configure-pages` action's `enablement: true` input does NOT work with the default `GITHUB_TOKEN`.
