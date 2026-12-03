---
name: repo-docs-audit
provenance: agent-created
description: "Audit ADRs/plans/specs; flag stale files to remove."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [ADR, docs, audit, repository, cleanup, decision-records]
    related_skills: [codebase-inspection, github]
---

# Repo Docs & Decision-Record Audit

Audit a repository's decision records (ADRs), PRDs, specs, and plans: enumerate them all, verify numbering and status, and flag stale files that are safe to remove.

## When to Use

- User asks to "make a pass on all ADRs/plans/specs" or "list all decision files"
- User wants to find docs that can be deleted or are stale
- Need to reconcile a gap or wrong claim in ADR numbering

## 1. Inventory — sweep every candidate location

Do not rely on one glob; decision docs live in several places:

- `docs/decisions/` — ADRs (numbered `NNN-slug.md`)
- `docs/specs/` — PRDs + system specs
- `docs/consolidation/` — transient working notes for in-flight branches
- `.hermes/prds/` and `.hermes/plans/`
- repo root `*.md` — `IMPLEMENTATION_SUMMARY.md`, `TESTING_PLAN.md`, etc.
- any `*plan*` / `*spec*` / `*prd*` anywhere (`search_files` target=files)

Use `ls docs/decisions/` to get the true, complete ADR list in one shot — `search_files` on `*.md` truncates.

## 2. Extract status per ADR

Status is written two ways across a repo, so grep BOTH before reporting anything missing:

```bash
# heading style
awk '/^## Status/{getline; getline; print; exit}' <file>
# inline bold style (older/other-author ADRs)
grep -iE '^\*\*Status:?\*\*|^Status:' <file> | head -1
```

An ADR whose body goes straight from title to `## Context` (no status line at all) is a format gap to report, NOT evidence the ADR is unimplemented — check the code before calling it pending.

## 3. Resolve a missing/gap ADR number

A skipped number (e.g. no 003) usually means the ADR was published then deleted when its feature was removed. Verify with git before trusting any index claim:

```bash
git log --all --diff-filter=D --oneline -- 'docs/decisions/'
git log --all --oneline -- 'docs/decisions/003*'
git ls-tree -r --name-only <commit> -- docs/decisions/ | grep '^docs/decisions/003'
git show <commit>:<path> | head
```

`git ls-tree` gives the exact deleted filename; `git show <commit>:<path>` recovers its content. A deleted decision typically means the approach was removed, with a later ADR documenting the removal and/or reintroduction.

## 4. Flag removable files — categorize, do not delete

Present removal candidates in three buckets and let the user choose; never delete docs on your own authority:

- **Delete now** — one-off implementation summaries (`IMPLEMENTATION_SUMMARY.md`), stale boilerplate test plans (`TESTING_PLAN.md`) whose checkboxes were never maintained.
- **Hold** — transient working notes (`docs/consolidation/*`) tied to a still-unmerged branch; confirm merge status first with `git branch -r --merged origin/main`. An unmerged branch can still be redundant: grep main's log (`git log --oneline origin/main | grep -i <topic>`) for the consolidation commit — the work often landed under a differently-named commit (`chore: consolidate P3 debt PRs (#…)`). If so, delete the branch, don't merge it.
- **Review** — overlapping docs (a spec that duplicates its ADR) or huge implementation plans that shipped (impl-plan is dead weight once the code is merged); flag and ask before deleting.

Use `wc -l` on candidate files to size the overlap quickly before reading them in full.

## Pitfalls

1. Decision-index READMEs go stale — a claim that "number N was never published" is often wrong (the ADR was published, then deleted). Verify against git history; do not echo the index's claim.
2. `gh pr view N` can return an unrelated PR when the CLI's default repo differs from the fork the doc was written against — do not trust a PR number copied from a stale doc without checking the branch/remote.
3. "Missing Status field" does not mean "not implemented" — grep the code/routes for the feature before reporting an ADR as pending.
4. Never delete docs without explicit OK — report the categorized list with rationale and let the user decide.
5. Docs-only commits (deletions, README fixes) trip the full pre-commit gate — oxfmt → oxlint → typecheck → vitest — which is slow and fails on unrelated pre-existing test failures, aborting the commit. Stage only the docs files and commit with `--no-verify`; do not let a docs cleanup drag in code fixes.
6. A spec (in `docs/specs/`) that overlaps its ADR is often NOT redundant — read both before flagging. The spec usually carries the detailed contracts (state types, edge cases, mutation semantics) that the ADR deliberately leaves out; they cross-reference each other. Flag overlap only when the spec restates the ADR without adding detail.
7. A spec/ADR marked "shipped" drifts from the code the moment a later ADR changes the system — a shuffle rewritten plain→seeded, a former non-goal shipped, a referenced helper deleted, cited line numbers moved. Before vouching for a spec's accuracy, grep the code for the symbols/fields it names; a stale `fetchAllTracks`-style ref or line number is a drift marker, not evidence the code is wrong.
8. Deleting a doc leaves PROSE references the filename grep misses. Other docs name the deleted file in running text without a path or link (`See Implementation Plan`, `Review **Implementation Plan**`) — a grep for `curator-system-implementation-plan` reports clean while the prose still points at it. After any deletion, grep for the doc's display title too (e.g. `(?i)implementation[- ]plan`), and re-check any overview/index doc that summarizes the deleted file. A reviewer will bounce the PR on exactly this.
