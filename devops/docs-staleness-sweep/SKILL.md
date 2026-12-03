---
name: docs-staleness-sweep
provenance: agent-created
description: Use when sweeping docs for stale temporal language.
---

# Docs staleness sweep

Recurring cron across 4 repos (music-library, kb-agent, the-swarm=/root/repo, agent-workflow). Remove/rephrase temporal language that will rot. Open one PR per repo (branch off main, never merge). Skip repos with nothing stale.

## Isolated workspaces (SHARED-TREE GUARD)

Sweep in the dedicated worktrees, never in the shared trees:
- music-library → `/root/agent-worktrees/docs-sweep/music-library`
- kb-agent → `/root/agent-worktrees/docs-sweep/kb-agent`
- the-swarm → `/root/agent-worktrees/docs-sweep/the-swarm`
- agent-workflow → `/root/agent-worktrees/docs-sweep/agent-workflow`

Each is a detached-HEAD worktree at `origin/main`. Branch with
`git fetch origin main && git checkout -b <branch> origin/main` — never
`git checkout main`. Never `git reset --hard`, `git clean -fd`,
`git checkout -f`, or `git branch -D` in a shared tree.

## Scope — scan only living docs
- `docs/` (decisions/ADRs, specs, guides) and top-level `*.md` (`CONTEXT.md`, `README.md`, `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`).
- EXCLUDE dated session artifacts: `_bmad-output/` (the-swarm). "today" there means "as of that session" — a historical record; do not touch.

## Stale (edit) vs legitimate (leave)
Stale — present-state markers that rot as code changes:
- `now` / `today` / `currently` marking current state ("now draws" → "draws").
- dated snapshots ("as of 2026-11-21 all 73 alerts").
- `not yet done` / `upcoming` (things that will arrive/complete).
- `today` = "as of writing" ("implemented today" → "already implemented").

Legitimate — leave:
- Feature names: "Now playing", "Recently Played Strip", "Up Next", "Heavy Rotation".
- Quoted UI strings / error messages (e.g. Fly `volume is currently bound to machine`).
- Code: `Date.now()`, `@default(now())`, `clock.now()`.
- Self-anchored "as of this decision" (ADR historical record — correct as written).
- `as soon as` (conjunction = "once"), `just` = "merely", `latest` = "most recent" (git/ordinal).
- Runtime behavior descriptions ("affordable now", "current stretch", "pay for now").

## Edit style
Surgical: delete the temporal word, keep meaning. Commit: `docs: strip stale temporal language (<what>)`.

## Per-repo PR mechanics
- music-library: fork — PR to `Seven74AI/music-library` (gh resolves to upstream mnlamart; pass `--repo Seven74AI/music-library`). `env -u GITHUB_TOKEN` before git/gh (token often stale).
- the-swarm = `/root/repo` (Seven74AI/the-swarm); kb-agent = Seven74AI/kb-agent; agent-workflow = Seven74AI/agent-workflow.
- Branch: `chore/docs-staleness-sweep` (+ `-N` or `-YYYY-MM-DD` suffix when a prior sweep branch/PR is still open).
- Never merge. Existing open sweep PR ⇒ repo is already covered; if main unchanged, skip that repo.

## Verify before concluding "clean"
Check what actually changed since the last sweep (`git log --since … -- 'docs/**' '*.md'`). Main moving on code/deps commits alone means no new docs — nothing to sweep.
