---
name: agent-workflow-docs
provenance: agent-created
description: "Use when editing or harmonizing agent workflow docs."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [agent-workflow, ADR, docs, harmonization, AGENTS.md, decision-records]
    related_skills: [repo-docs-audit, codebase-design]
---

# Agent Workflow Docs

Canonical source of the dev/AI workflow: repo `Seven74AI/agent-workflow` (cloned at `/root/agent-workflow`). Holds 8 domain docs, workflow ADRs, and templates. Each project repo (`music-library`, `kb-agent`, `the-swarm`) carries its own `AGENTS.md` with the process inline plus repo-specific gotchas.

## Architecture

- **Coordination layer = GitHub Issues + Projects v2** (ADR 0008). One board (`Development`, Seven74AI, number 1) aggregates music-library, kb-agent, the-swarm, agent-workflow. Axes: triage labels (needs-triage / needs-info / ready-for-agent / ready-for-human / wontfix) + Status (Todo / In Progress / Done) + Priority (P1 / P2 / P3). Hermes kanban is dormant (all boards done/archived, zero active) — not a live queue; new cross-project work goes to GitHub Issues + the board. Board setup recipe: `references/github-projects-board.md`.
- **Workflow docs = `agent-workflow` repo** (cloned at `/root/agent-workflow`): 8 domain docs, workflow ADRs, templates. Served as plain files — no workflow MCP in v1 (deferred; add ranked-search MCP only if a real gap shows).
- **Each repo's `AGENTS.md` = slim router**: inline non-negotiable gotchas (secrets out-of-context, risk gate, read `docs/decisions/` before proposing primitives) + repo-specific gotchas + reference to `agent-workflow` for detail.
- **The only per-repo delivery variation is fork vs non-fork** (ADR 0007): fork (`music-library`) → PR to fork main → release PR upstream; non-fork → PR to main.
- **Two different files — don't conflate:** `CONTEXT.md` = what the codebase is (domain glossary, always per-repo, never centralized). `AGENTS.md` = how to work (process, the shared part).

## Harmonizing repos

1. Survey every repo's agent config: `AGENTS.md`/`CLAUDE.md`, `docs/agents/`, `docs/decisions/` (and legacy `docs/adr/`), `CONTEXT.md`. `diff` the shared files to see what's already aligned.
2. Identify the richest/evolved copy; lift the cross-project commonality (triage labels, issue-tracker semantics, PR loop) into `agent-workflow`.
3. Standardize: ADR folder = `docs/decisions/` (migrate `docs/adr/`); one canonical triage-label set everywhere (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`).
4. Rewrite each repo's `AGENTS.md` to one uniform skeleton: Workflow (inline) → Domain docs → Issue tracker → PR flow → Repo gotchas → Pre-commit. Only the gotchas differ.

## Pitfalls

1. `AGENTS.md`/`CLAUDE.md` are protected agent-instruction files — writing them triggers an approval prompt that can time out silently on messaging platforms. Two independent guards fire: (a) the **stale-write check** — `write_file`/`patch` on an existing file refuses until you `read_file` it in this session, and this fires BEFORE approval, surfacing as a "stale write blocked" refusal, not an approval timeout; (b) the **approval prompt** — get explicit consent up front (one `clarify`), then write protected files ONE AT A TIME while the user is watching (batched protected writes all time out together). After any `git checkout`/`reset` of a protected file, re-`read_file` before the next write. Never bypass either guard via terminal.
2. Don't overwrite an existing rich `AGENTS.md` — some repos carry a full Cursor operating guide. Read it, then `patch` in the workflow section and preserve the repo-specific gotchas.
3. ADR discipline: record only system-level decisions (harmful if re-decided); frame the title as "what we're saying no to"; include a `revisit-if` clause; wire ADRs into `AGENTS.md` as a "steering veto list."
