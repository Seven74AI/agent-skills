---
name: audit-fix-loop
description: Self-correcting audit-fix-review-merge loop until a repo is clean.
version: 2.1.0
author: Hermes Agent
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [audit, fix-loop, autonomous, code-review]
    related_skills: [agent-dispatch, ship-pr, implement-loop]
---

# Audit-Fix Loop (generic)

Pitfalls → `references/pitfalls.md`; architecture-pass techniques → `references/architecture-pass.md`.

## When to Use

Use this for a ONE-TIME hardening pass that locks a codebase into a clean, final state. Run the audit-fix loop until it converges, then stop. Triggers: "fully audit and fix everything", "lock this app in a perfect state", a pre-release sweep. Not for ongoing maintenance or one-off bug fixes (use code-review / tdd).

Run the loop until it CONVERGES: a full round yields no genuine findings left to fix. Each round must also catch the regressions its own fixes introduce (see `references/pitfalls.md`, "round's own fix is next round's finding"), so you converge instead of leaving a bug for a later round to rediscover. Terminate on EMPTY cross-checked findings, never on an agent's "clean" verdict.

This skill is the METHODOLOGY and stays repo-agnostic. All agent work goes through `agent-dispatch`, the router over the cursor / claude / codex / opencode backends. For the spawn/code/review mechanics of a given backend, see `cursor` (Cursor cloud agents) or `claude-code-agents` (local `claude -p`).

## Per-repo setup — do this ONCE before the first audit

First READ the repo's docs: README, `docs/` (especially ADRs, the architecture decision records), and any design/spec files. Learn the intended design, invariants, and terminology BEFORE defining anything below. The audit checks code against the INTENDED design. Without the ADRs you will flag correct-but-non-obvious code as bugs and miss real violations of the documented contract. Derive lenses, boundaries, and levers from the documented architecture, not from reading the code cold.

Write three things for the repo, then reuse them every round:

1. **DOMAIN LENSES**: pick N review lenses that do not overlap. Default template: (1) correctness/bugs + dead code, (2) security/secrets/hygiene, (3) architecture/coherence, (4) ONE domain-specific lens covering the repo's core invariants (kb-agent = media-ingestion state machine; music-library = audio/metadata/library invariants). Each lens's FOCUS must ENUMERATE every module/subsystem explicitly. Naming one anchor makes agents under-audit the rest.
2. **STANDING BOUNDARIES**: the repo's invariant checklist. For each boundary give its name, a one-line "must hold" statement, and BOTH failure directions (runs-too-early AND skips-too-late, fails-open AND fails-closed). Re-verify every audit; extend as new boundaries emerge.
3. **STRUCTURAL LEVERS**: the unbounded surface classes, i.e. things fixed per call site that keep reopening. These become choke-point refactors when the loop plateaus (see below).

**VERIFY the setup with the user before the first dispatch.** Show the lenses, standing boundaries, and structural levers, and get explicit approval. The loop runs on a bounded agent budget, and a wrong lens or boundary wastes a full round (or a full loop). The user knows the repo's invariants better than the docs reveal. Only dispatch round 1 after approval. Do NOT re-ask in later rounds: the setup is stable once verified.

Worked instances: `references/kb-agent.md` (the first repo run through this loop), `references/music-library.md` + `references/music-library-scope.md`.

## The audit

Dispatch N agents, each reviewing the WHOLE repo through one lens against the same pinned SHA. Each gets a shared PRE (pinned SHA + what was already fixed + the standing boundary checklist) plus a per-lens FOCUS. Each reports FINDINGS ONLY (no code changes). For each finding: file, line, severity (critical/high/medium/low), what is wrong, why it matters, suggested fix. Reports land as `{lens}.md`.

**Bundled scripts** (in `scripts/`). Use these rather than rewriting dispatchers ad hoc. Each takes a JSON config (`expected_sha`, `out_dir`, `boundaries`, `lenses`, …; see the docstrings) and writes `<out_dir>/<lens>.md`:
- `dispatch-audit.py`: audit lenses as **Cursor cloud agents**, one thread per lens, in parallel. Needs `CURSOR_API_KEY` and a Python that has `cursor_sdk` (resolve the live venv first; see the dispatch-backend pitfalls). Its model defaults to `composer-2.5`, so set `CURSOR_MODEL=grok-4.7` for the audit phase. Exit 1 = partial: re-dispatch ONLY the failed lens with the SAME prompt.
- `claude-audit.py`: audit lenses via **local `claude -p`** (Claude Code CLI, OAuth). Bounded concurrency (`max_concurrent`); lenses share one workdir, so keep it low (sequential runs reuse the cache prefix). Also reads CONTEXT.md + ADRs before auditing.
- `claude-triage.py`: MERGE / CLOSE / REBASE triage of open PRs via local `claude -p`. Use it to clear a backlog of stale/DIRTY PRs before round 1.

No bundled coder, cross-check, consolidation, or review dispatcher exists. Those phases go through `agent-dispatch`, using the `cursor` / `claude-code-agents` patterns (fix coders with `auto_create_pr=False`, a consolidation coder, a review agent emitting a VERDICT line).

**Backends and models.** Pick the backend per phase through `agent-dispatch`. Default models per phase:
- cursor: `grok-4.7` for audit and review; `composer-2.5` for everything else (cross-check, coder, consolidate, migration).
- claude: `opus-5-5` for a full audit, review, and convergence rounds; `sonnet-5-5` for delta audit, cross-check, coder, consolidate, and fix.

Verify a model string against the live catalog before pinning a new one. NEVER dispatch `fable-5-2` unless the user explicitly asks (too expensive). Observed: a grok-4.7 review catches materially more than composer-2.5. Examples: a whole additional fail-closed cursor class, a cover-cleanup data-loss race, and a unique-index migration that fails on pre-existing dupes. Treat its REQUEST_CHANGES as high-signal, and expect it to surface the symmetric cases a weaker review lets through. If a backend hits its usage limit, switch backend for that phase rather than stalling.

**Cost reductions:**
- (a) **DIFFERENTIAL AUDIT.** After round 1, audit only `git diff <last_audited_sha>..HEAD` plus the importers of the changed files. Put the range in the lens FOCUS and record the last audited SHA per round; the bundled scripts have no built-in delta mode. This catches REGRESSIONS from the prior round's fixes but MISSES pre-existing debt in UNCHANGED files. So still run a FULL sweep at round 1, about every 5 rounds, and on the final convergence rounds. Otherwise the architecture loop silently stops surfacing new debt.
- (b) **DETERMINISTIC GATES** (prisma generate / tsc / build / full vitest) run once in the consolidation step and in CI. Fix coders run only `vitest related <files>`.
- (c) **Parallelism follows the backend.** Cursor lenses run in parallel (separate cloud VMs). Local claude lenses share a workdir, so run them sequentially or at low concurrency.

Lenses are NON-OVERLAPPING, so a boundary can be flagged broken in one report and "hold" in another. "Holds" is not evidence. When agents disagree, read the cited file:line yourself and decide from the code, never from the count of agents. Never let one agent's "no findings" clear a boundary another flagged. A single lens reporting clean says nothing about the others.

Each agent LOOPS INTERNALLY until exhausted before reporting: audit → verify every lead against live code (drop fixed/false leads) → for each confirmed finding, grep its symbol + call sites to chase adjacent surfaces → re-scan until a full pass adds nothing. State the pass count.

The audit is only as good as the SHA pin. Each report states its audited SHA on line one; discard any report whose SHA ≠ current `origin/main` (stale clone). Then cross-check (loop step 2): read each cited file:line on live main before acting. This is defense-in-depth, never a replacement for the agent's own verification.

## The loop

Every step below that touches code or reads the repo is an **agent dispatch via `agent-dispatch`** (cursor cloud agent or local claude, per the backend chosen above), not parent work. The parent ONLY: classifies, surfaces design decisions to the user, and applies the merge (App identity; self-approve is blocked). Do not self-audit, self-cross-check, self-code, self-consolidate, or self-review.

1. **Audit** against a pinned `origin/main` SHA: dispatch the N lens agents.
2. **Cross-check** every finding against live code. Dispatch ONE cross-check agent and give it the merged findings list. It runs `git fetch && git reset --hard origin/main`, verifies each cited file:line on live main, drops fixed/false/stale leads, and re-emits only confirmed findings with corrected file:line (plus DROPPED-with-reason). Each finding is a LEAD, not a fact.
3. **Classify** (PARENT; the only step that is not an agent): code bug (fix) vs design decision (ask the user) vs accepted risk (label, don't fix). Looping over the last two wastes iterations.
4. **Dispatch** disjoint fix coders, with tickets framed as INVARIANTS (below). The fix phase ALWAYS goes through coders. Self-coding is a deviation the user will question, even for small diffs.
5. **Consolidate** the round's branches into ONE PR. Dispatch ONE consolidation coder: fresh branch from `origin/main`, cherry-pick each branch, keep-ALL on conflicts, run the full suite + gates, push ONE branch.
6. **Review** against the boundary checklist + symmetric surfaces. Dispatch ONE review agent (see `cursor` / `claude-code-agents`: VERDICT line; on cursor, `pr_url` in CloudRepository and `auto_create_pr=False`). The parent only applies the verdict via the App identity.
7. **Merge** (PARENT): approve as a DISTINCT identity, then merge the single PR (one CI run, one merge, no BEHIND cascade). Branch protection requires 1 approving review from a write-access identity. The identity that OPENS the PR (the agent PAT) CANNOT self-approve: `gh pr merge` fails with "At least 1 approving review is required by reviewers with write access". Approve via the review-bot GitHub App, then merge: `TOKEN=$(python3 /root/.config/gen-installation-token.py) && gh api repos/<o>/<r>/pulls/<n>/reviews -H "Authorization: Bearer $TOKEN" -f event=APPROVE -f body="Approved via hermes-sevenai-reviewer bot"`, then `gh pr merge <n> --merge` (or the GitHub MCP `merge_pull_request`). Re-post the APPROVE after any push to the PR, because dismiss_stale_reviews resets reviewDecision (see pitfalls).
8. **Re-audit**, but only after `gh pr list --state open` is empty AND `origin/main` has advanced past the round's base.

## Pinned-SHA audit (prevent stale clones)

Cloud agent VMs reuse a cached repo clone. An audit dispatched after merges can still read pre-merge code and re-report already-fixed items. Fix this at DISPATCH time:
1. Only dispatch after `git fetch origin` and after `gh pr list --state open` shows nothing blocking. Compute `EXPECTED=$(git rev-parse origin/main)`.
2. Inject that SHA into every audit prompt: "Before auditing, run `git fetch origin && git reset --hard origin/main`, then verify `git rev-parse HEAD == <EXPECTED>`. If it differs, re-fetch and retry — do NOT audit a stale checkout. State the HEAD sha you audited on your first line."
3. If a report's self-stated SHA ≠ current `origin/main`, discard the WHOLE report. Every finding in it is stale.

## Fix and audit by INVARIANT, not by location

Whack-a-mole (fixed X but not sibling Y) comes from naming ONE surface and trusting a review that mirrors the coder's own scope. Apply one discipline at every dispatch point:
- FIX tickets state the invariant + "grep ALL call sites of this operation and fix every one or justify each exemption".
- REVIEW prompts add "list every OTHER path performing the same operation and verify each is fixed or exempt". The reviewer's job is to find what the ticket SHOULD have touched.
- AUDIT PREs carry the boundary list and report WHICH boundary broke, not the local bug.
- When the invariant spans files, add a parametrized invariant test that enumerates all writers/readers, so a divergent path fails CI.

## Consolidate the round into ONE PR

Merging N PRs one at a time forces every remaining PR BEHIND (update-branch → re-approve → re-CI each). Instead:
- Dispatch N coders in parallel on DISJOINT file sets, each with `auto_create_pr=False` (push its branch only, so there are no stray PRs to close).
- Dispatch ONE consolidation coder: fresh branch from `origin/main`, cherry-pick each branch, keep-ALL on conflicts, run the full suite, push ONE branch with `auto_create_pr=True`.
- Open ONE PR and run ONE review whose prompt ENUMERATES every branch's intended change, then merge.

Traps:
- Two branches editing the SAME function cherry-pick into last-writer-wins, which silently drops the first guard. Enumerate every guard in the consolidation prompt and require keep-both.
- COMPLEMENTARY pairs (two helpers implementing one invariant) look like alternatives. Name the invariant and require that both survive.
- A 'remove dead code' branch is STALE once a sibling makes that symbol live. Keep the symbol, drop only the removal, and verify the net-zero diff.

## Classify, don't loop

End each round by CLASSIFYING every remaining finding:
- **Code bug** (wrong condition, unguarded call site) → fix.
- **Design decision** (auth model, public-safe defaults, a data-model/migration fork such as how duplicate rows key) → surface to the user.
  - When the user is UNSURE about a surfaced design decision, offer a GROUNDED agent recommendation rather than leaving it open or silently picking. Dispatch a strong model (opus, or fable-5-2 only if the user explicitly asks). Its prompt READS the actual schema/code and returns ONE option, a justification grounded in what it read, the concrete schema/migration change, and the failure modes. It must explicitly list any assumption it could not verify, so the user can ask you to verify it (the flagged assumption is usually the next thing the user wants checked). A grounded recommendation is what moves the user from "not sure" to a decision; guessing, or holding the fork open, stalls the round.
  - When the user does not answer promptly mid-loop (a long autonomous run), HOLD the finding as a SEPARATE PR (a migration must be its own PR anyway) and proceed with the parallel coders for the non-design findings in the same round. Never block the round on it. A `clarify` that times out is the signal to hold-and-continue, not to stall or to silently pick the fork yourself.
- **Accepted risk** (check-then-fetch, delegated sidecar) → label explicitly.

**Refactor debt is not a bug.** The ARCHITECTURE agent's findings are disproportionately REFACTOR/unification debt that it tags 'high' for coherence. They are NOT code bugs, and auto-fixing them makes the loop never terminate. The loop CONVERGES when the remaining findings are (a) refactor/unification debt and (b) accepted residuals. The DEFAULT for refactor debt is 'defer, surface to user'.

**Architecture pass (opt-in, separate loop).** If the user opts into fixing refactor debt ("full architecture pass"), run it as a SEPARATE LOOP after the bug loop converges. It is the same audit→cross-check→fix→consolidate→review→merge cycle, with a re-audit after each archi PR.
- Do NOT switch the moment security+domain read clean and correctness reads LOW. A LOW-severity finding is still a genuine bug (a mail error-leak doubles as account enumeration; a 'stub latch' LOW is a session-long data bug). Run ONE more bug loop to confirm before switching.
- A single archi pass leaves incomplete tails. An error-boundary fix scoped to 4 named sites misses 4 sibling leaks, and a unify that migrates one route leaves the other inlining the sequence. The architecture agent also surfaces NEW debt as prior debt is cleared. Terminate the archi loop only when a re-audit shows LOW-CONFIDENCE/deferred items or the user stops, never after one pass.
- Shape of each pass: parallel agents grouped by DISJOINT subsystem. Findings that touch the same file share ONE agent: a god-module split and its import-cycle break are one agent; an ingest unify and its error-boundary cleanup are one. Then ONE consolidation agent opens a single PR, followed by the normal review/merge.
- Never fold god-module splits or cycle-breaks into bug-fix PRs. They have a huge blast radius and muddy review of the actual fixes.
- Techniques (cycle-breaking, god-module splits, scheduler unification, extra consolidation gates, invariant-phrased tickets) → `references/architecture-pass.md`.

## When the loop plateaus, it's an unbounded surface class — fix the STRUCTURE, not the next surface

First tell a DEEP-VOLUME round apart from a plateau. They look opposite but are easy to confuse:
- **Deep-volume round:** 30-40 findings at once, with severity DROPPING (high→medium→low) as the audit descends from auth/data-integrity into concurrency/TOCTOU/edge-case/dead-code/test-quality. That is normal PROGRESS, not non-convergence. Classify, split into disjoint coders, and keep going.
- **Plateau:** the INVERSE. A handful of 'genuine' MEDIUMs per round, all of the SAME class, with severity FLAT.

If N rounds still each surface 1-3 'genuine' MEDIUMs while severity stops dropping, STOP dispatching another fix round and diagnose WHY. The tell: one domain converged (it got a coherent MODEL) while others keep reopening. The reopening ones are UNBOUNDED SURFACE CLASSES fixed PER CALL SITE: ~30 write sites each doing its own partial scrub, ~3 drifting classification tables, policy copy-pasted across modules. Per-call-site fixes are whack-a-mole: fixing X leaves sibling Y raw, and the next audit finds Y as a new MEDIUM.

The remedy is a structural CHOKE POINT plus an invariant test that ENUMERATES every surface, NOT another round. The generic lever shapes:
- **Single choke-point module** for a scattered operation (one persist helper with policy semantics, one classifier table whose exemption set is DERIVED from the extractor set, one state-machine leaf) + an AST/inventory test that fails any bypass.
- **Derived sets** instead of parallel tables, so drift is structurally impossible.
- **Single resolvers** for identity keys (stem/slug/storage) instead of duplicated per-file resolvers.

Rules for running levers:
- Dispatch levers SEQUENTIALLY, one coder + one PR each, because they overlap on shared files.
- DONE criterion: invariant tests green + 2 consecutive rounds with 0 MEDIUM+ on the tested classes. NEVER 'architecture report empty': the architecture agent re-lists unbounded refactor debt forever, and its findings go to deferred-refactor issues, not merge-gating PRs.
- A lever is COMPLETE only when a grep for the OLD pattern returns zero across the WHOLE tree. Expect 2-3 more rounds of closing the last scattered instance per surface type. That is the lever BEING completed, not the loop failing.
- A 'dedup the copies' fix (replace N local `isUniqueConstraintError` helpers with the shared one) MUST ship its inventory/AST test in the SAME round. Observed failure: round N removed 7 copies, and the next audit found 9 SIBLINGS. The coder grepped only the files the ticket named, plus two more that the inventory test would have caught (the cover module and the party-room queue module). Dedup without the invariant test is whack-a-mole on a fixed site list; the test that fails any future local copy is what actually closes the class.

## References

- `references/pitfalls.md`: every pitfall from past loop runs (CI/merge mechanics, stale clones, consolidation traps, and the bug-class catalogue: TOCTOU, cursors, migrations, SSRF, secrets in URLs/logs, choke points…), plus the dispatch-backend pitfalls (volatile Cursor venv path, usage limits).
- `references/architecture-pass.md`: techniques for the opt-in architecture loop.
- `references/batching-and-limit-fixes.md`, `references/fix-scope-verification.md`, `references/verifying-fixes-and-regressions.md`: focused notes on batching/bind-limit fixes, fix-scope checks, and regression verification.
- `references/kb-agent.md`, `references/music-library.md`, `references/music-library-scope.md`: worked per-repo setups.
