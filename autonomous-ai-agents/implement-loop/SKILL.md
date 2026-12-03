---
name: implement-loop
provenance: agent-created
description: "Use when driving a PRD + ready-for-agent issues to merged code autonomously (\"run full auto\"), on any coding-agent backend."
version: 2.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [implement, review, loop, delegation, prd, issues, autonomous]
    category: autonomous-ai-agents
    related_skills: [agent-dispatch, cursor, claude-code-agents, ship-pr, code-review, tdd, implement, audit-fix-loop]
---

# Implement-Loop (backend-agnostic)

## When to Use

After `/to-prd` + `/to-issues` have produced a PRD and a set of `ready-for-agent` issues. This skill drives those issues to MERGED code using dispatched sub-agents: plan → implement → review → merge, one issue at a time in dependency order, auto-running until every issue is done. Stops ONLY on a design decision or a hard block (see Stop conditions).

It is the sibling of `audit-fix-loop`: that skill CLEANS an existing repo; this one BUILDS a feature from issues. This skill is the METHODOLOGY only, kept repo- and backend-agnostic:
- **Dispatch** (backend choice, per-phase models, notification contract, verifying self-reports) → `agent-dispatch`, which routes to `cursor` / `claude-dispatch` (currently `claude-code-agents`).
- **Merge** (CI gate, risk gate, distinct-identity approval, auto-merge) → `ship-pr`.
- **Review rubric** → `code-review`; coders follow `tdd`.
- Matt's `/implement` stays the human, single-session variant of the same loop.

Repo-specific examples for the seven-3d project (Blender/GPU pipeline) live in `references/seven-3d-examples.md`.

## Per-environment configuration

Nothing below is hard-coded in the method. Set these once per environment and inject them into prompts and commands:

| Setting | Meaning | Example value (Hermes VPS, today) |
|---|---|---|
| `DISPATCH_BACKEND` | Default backend; `agent-dispatch` may override per task | `cursor` (cloud); `claude` for VPS-only work |
| `GITHUB_ORG` | Org/user that owns the target repos and forks | `Seven74AI` |
| `REVIEW_APP` | Distinct-identity GitHub App used to approve (self-approval is blocked) | `hermes-sevenai-reviewer` (token via `/root/.hermes/scripts/gen-installation-token.py`, see `ship-pr`) |
| `SDK_VENV` | Python env that has the backend SDK (e.g. `cursor_sdk`) | resolved live under `/root/.hermes/installs/<install>/environments/*/` — never copied |
| `DELEGATION_PROOF` | Artifact that proves a dispatch really ran on the backend | Cursor: a `bc-…` cloud-agent id in the worker log; Claude: a `session_id` in the JSON result plus a live `claude` child process |
| `VERIFY_ENV` | Command set for the parent's clean re-run | Python: `git worktree add` + fresh venv + `pip install -e '.[dev]'` + `pytest`; Node: worktree + `npm ci` + `npm test` |

## Inputs (read once at start)

- The PRD (in the repo or passed as a file path).
- The issue list: fetch with `gh issue list --repo <owner>/<repo> --label ready-for-agent --json number,title,body`. Re-read the issue body + PRD before EACH issue's dispatch — do not implement from memory.
- Build the dependency order (a DAG) from the `Blocked by` lines in each issue body (fall back to issue numbers). Independent issues (no blockers) may run in PARALLEL; blocked issues wait for their blockers to be MERGED.

## Model assignment

Use the per-phase table in `agent-dispatch` — this skill does not pin models. In short: PLANNER and REVIEWER use the planning and review row (Cursor `grok-4.7` / Claude `claude-opus-5-5`; a stronger reasoner, and its REQUEST_CHANGES are high-signal); CODER uses the coding row (Cursor `composer-2.5` / Claude `claude-sonnet-5-5`). Never `fable` by default. Verify the model string against the backend's live catalog before pinning — catalogs are server-side and change, and a wrong string fails at spawn (Cursor: `invalid_model`).

## Pre-dispatch (once per run)

1. **Resolve the live backend environment.** For an SDK backend, resolve `SDK_VENV` live: list the candidate env dirs and pick the one where `venv/bin/python3 -c "import <sdk>"` succeeds. Install hashes are volatile — a reinstall recreates the env with a fresh id, so a hardcoded path goes stale (exit 127). Never trust a path copied from an earlier session. For a CLI backend, check the binary and version.
2. **Verify auth READ-ONLY** (no spawn, no billing) — e.g. Cursor `me(api_key=KEY)` returns an SDKUser, a dead key raises `AuthenticationError`; Claude `claude auth status`. Exact calls are in the backend skill.
3. **Confirm the target repo and PR path.** Coders open PRs via the backend's GitHub identity, which can only reach repos where it is a collaborator. On a fork under `GITHUB_ORG`, a coder may push its branch but FAIL to open the PR (`must be a collaborator`); the parent then opens the PR itself. Some backends never open PRs (Claude `-p`), which makes "parent opens the PR" the default.
4. **Fix the brief contract.** Every brief (planner, coder, reviewer) ends with the `agent-dispatch` final-line contract: either the role's result (`VERDICT:` line for reviewers) or exactly one `NEEDS_INPUT: {json}` line and stop. Start each dispatch's watcher before or as you send it (see agent-dispatch's notification contract).

## The loop (per issue)

Every step that writes code or reads the repo is a sub-agent dispatch through `agent-dispatch`. The PARENT only: classifies design decisions, surfaces them to the user, verifies, and applies the merge (via `ship-pr`, `REVIEW_APP` identity — self-approve is blocked). Never self-code or self-review.

1. **Plan** — dispatch ONE planner (planning model, no code changes, no repo writes). Prompt = PRD context + the single issue (title, body, acceptance criteria). It explores the repo (or proposes the module layout for greenfield) and emits an implementation PLAN: concrete steps, files/modules to touch, the seams to test, the TDD sequence (which failing test FIRST), any invariants to hold, and any design decision it cannot settle. Output = plan markdown.
2. **Check the plan** (parent) — if the plan flags a design decision, CLASSIFY it before dispatching the coder; not every flagged decision needs the user. Two kinds:
   - (a) **HARD/irreversible** — a license/legal question, a likeness/fidelity tradeoff, an architecture or schema choice the PRD never settled, anything costly to reverse → surface to the user with a recommendation.
   - (b) **Alpha-acceptable technical defaults** — fail-closed policy choices (dependency-fail → raise vs silent fallback), engine/enum probing, tuning constants (default sizes, thresholds, scene/layout numbers), retry/preemption policy, object-discovery strictness ("exactly one X") → resolve yourself; the plan usually already recommends the sound default.

   Most planner-emitted "DESIGN DECISIONS" lists are type (b) — do NOT burn a clarify call on every technical default. When you resolve a decision yourself, prepend a **"RESOLVED DESIGN DECISIONS (do not re-litigate)"** block to the coder prompt naming each decision + the chosen default, so the coder implements it instead of re-opening it.
3. **Implement** — dispatch ONE coder (coding model). Prompt = PRD context + the issue + THE PLAN (+ the RESOLVED block). Require TDD: write the failing test first, then the fix, then green. Commit + push a branch, open a PR (or push only and let the parent open it, per backend — e.g. Cursor `auto_create_pr=True`; Claude: parent runs `gh pr create`). Keep isolation: a fresh agent/session per issue, no session reuse across issues (Claude: `--no-session-persistence`) — context bleed between slices is worse than the cold-start latency.
4. **Verify implementation** (parent) — self-reports are claims, not facts:
   - Confirm the delegation actually ran: look for `DELEGATION_PROOF` (e.g. a Cursor `bc-` id). A long chain of the worker's own model calls (`conversation_loop: API call #N provider=...`) means the worker did it itself.
   - Confirm the PR EXISTS (`gh pr view <branch>`) and the diff matches the issue scope + plan (`gh pr diff <n>`).
   - Resolve the branch SHA yourself (`git ls-remote origin <branch>`), never from the report.
   - An EMPTY summary is not a failure — check the branch/PR state before re-dispatching.
   - Re-run the suite yourself in a clean `VERIFY_ENV` (`git worktree add` the branch, fresh env with only the declared deps, run the tests) — the self-reported pass count is not proof.
5. **Review** — dispatch ONE reviewer (review model, read-only, pointed at the PR — e.g. Cursor `auto_create_pr=False` + `pr_url`; Claude `Read,Bash` tools). Prompt = the issue's acceptance criteria + the plan + the PR + "find every OTHER path the issue should have touched". It must also hunt VACUOUS tests — for each guard, would deleting the guard's code fail its test? — a test that passes even when the code it claims to cover is removed is a bug, not coverage. It must end with `VERDICT: APPROVE|REQUEST_CHANGES|REJECT`.
6. **Apply the verdict** (parent only):
   - **APPROVE** → hand to `ship-pr`: approve as `REVIEW_APP` + merge (squash). If the PR is a DRAFT, `gh pr ready <n>` first. Any commit pushed to the branch resets `reviewDecision` — re-approve before merging.
   - **REQUEST_CHANGES** → send the SAME coder back to the EXISTING branch (no new PR; `git checkout <branch>`), fix, push to the same branch — never a new PR. Tell the fix coder to REBASE the branch onto latest `origin/main` FIRST — the branch drifts stale while other issues merge between review rounds (a fix branch can sit 2+ commits behind and the reviewer will flag it); a stale fix branch also re-introduces already-merged code.
   - **REJECT** → parent decides (re-scope the issue, or surface to the user).
7. **Complete the issue** — mark it done ONLY when `gh pr view <n> --json state` reports `MERGED` (never on the coder/reviewer self-report). `gh issue close <n>`; if it has sub-issues, close them too.
8. **Next issue** — re-fetch the issue list; anything whose blockers are now MERGED becomes ready. Continue until no `ready-for-agent` issues remain open.

## Parallelism

- Independent issues (no shared files, no `Blocked by`) may be dispatched together, each in its own branch/worktree off the same `origin/main` base.
- **Same files ⇒ sequential.** If two issues touch the same files, run them SEQUENTIALLY — a last-writer-wins cherry-pick silently drops work. If parallel branches must be folded into one PR, follow `agent-dispatch/references/consolidation.md`.
- **Shared data seam ⇒ lock the contract first.** Two issues that touch DIFFERENT modules but share a DATA SEAM (one stage's output artifact is another stage's input) may run in parallel ONLY after the parent reconciles that seam: dispatch both planners first, then diff the two plans for the shared contract BEFORE dispatching either coder. Planners WILL diverge on the format — field/component order, a flat precomputed artifact vs a structured one plus a schedule, which side owns a behavior (e.g. looping, retries), absolute vs delta values. Lock the reconciled contract verbatim into BOTH coder prompts; never let each coder infer the shared format independently — the branches merge cleanly but the seam doesn't connect. (Observed seven-3d divergences: `references/seven-3d-examples.md`.)
- **Transport drops:** when ONE child of a parallel batch dies on a transport error, re-dispatch ONLY that child with the SAME prompt — do not re-run the whole batch. A 5xx at send time (before any work runs) is transient infra: re-dispatch the same dispatch unchanged. Never re-`send` a run that may still be alive — check its state first (agent-dispatch contract §7). Cursor signatures: `Bridge request failed: ReadError [Errno 104]` mid-run; `502` at `agent.send`.

## Stale-clone guard

Backends that reuse a cached repo clone (Cursor cloud VMs) can review or code against an old `main`. Before every review (and every coder dispatch on such a backend), inject: "run `git fetch origin && git reset --hard origin/main`; state the HEAD SHA you reviewed on line one." Discard any report whose self-stated SHA ≠ current `origin/main`. On a LOCAL backend never blind-reset — follow agent-dispatch's local pull rule (`git status`, then fetch + merge).

## Stop conditions

- **Design decision** (architecture, a schema choice, anything the issue didn't settle — type (a) above) → surface to the user with a recommendation; do NOT loop a coder on it. A `NEEDS_INPUT` from a sub-agent is routed the same way; on deadline, hold that issue and continue with the rest.
- **Hard block** (missing dependency, a model that won't run, an ambiguous acceptance criterion) → report and stop.
- **Code bug** → fix (this is the loop's normal work).
- **Accepted risk** → label in the issue, don't fix.

## Reporting

After EVERY issue merges, emit a one-line-per-issue report to the user: issue number + title → MERGED, PR link, one line on what changed, and any residual or surfaced design decision. When the loop ends (or stops), emit a roll-up listing every issue with its final state (done/merged, blocked, design-decision-pending) — never report an issue as merged without `gh pr view --json state` confirming it.

## Context hygiene

Clear context BETWEEN issues: each issue starts a fresh session given the PRD + that single issue + accumulated state (merged branches, known residuals, locked seam contracts). Don't compact mid-issue. If a session approaches its smart zone before the issue is merged, hand off and continue in a fresh thread.

## Pitfalls (transferable)

1. **Delegation that silently didn't happen** is the #1 failure — verify the `DELEGATION_PROOF` (Cursor: the `bc-` cloud-agent id), not the profile's model field (a thin dispatcher still reports the model that orchestrated it).
2. **Coders cannot open PRs on repos where the backend's identity isn't a collaborator** — they push the branch and report `finished` anyway. Open the PR yourself: `gh pr create --base main --head <branch>`, then read the diff before approving.
3. **A coder's automatic PR creation can fail to create any PR** (Cursor `auto_create_pr=True` → "manual confirmation required", only the branch pushed). Verify with `gh pr view <branch>`; if absent, open it yourself.
4. **Draft PRs don't merge** — `gh pr ready <n>` before approve/merge; a draft has no settled `reviewDecision`.
5. **Self-approval is blocked** — the coder opens the PR as the repo token; approve with the distinct `REVIEW_APP` identity (installation token, see `ship-pr`).
6. **Re-verifying a re-pushed branch: `git fetch` + `git checkout <branch>` checks out the STALE local tracking ref, not the new remote SHA** — you run the suite against the old commit and the coder's fix looks unapplied (stale pass count, old SHA in `git log`). Use `git reset --hard origin/<branch>` (or `git checkout origin/<branch>`) in your verify worktree, then confirm `git log --oneline -1` equals the coder's reported SHA before running the suite.
7. **Regression tests must fail pre-fix** — construct the fixture so the offending input actually REACHES the code the fix guards; a test that filters the bad input before the guard passes on the old code and proves nothing. The reviewer's highest-value check is hunting VACUOUS tests (stay green when the guarded code is deleted). Generic tells, each with one short example (seven-3d originals in `references/seven-3d-examples.md`):
   - **Fixture already in the asserted state** — asserting "nothing moves" on a fixture built static, so the property holds whether or not the code works.
   - **Broad error match** — "any `ValueError` containing 'config'" instead of the specific reason string.
   - **Judge-only "sampler" test** — a test that only re-runs the judge/scorer, never the thing being judged.
   - **Suffix/substring or key-presence gates** — a license allowlist matched by suffix; a payload "valid" because a dict KEY exists (`{"images": []}` key present, no actual entries).
   - **No-op stub that swallows its argument** (`_ = call_id` then return) — the test passes while the real side effect (blocking on the call, the actual upload) never happens, so assert the EFFECT, not the call's existence.
   - **Getter tested only at its DEFAULT value** (every config in the suite is the one smoke fixture) — a getter hardcoding the default stays green, so also assert non-default values.
   - **Leaf helper asserted IN ISOLATION while its CALLER is what must use it** — the test calls `build_argv()` directly but never the function that should invoke it, so repointing the caller at a hardcoded wrong argv stays green. Test the composition point's DEFAULT path, not the leaf helper.
   - **Non-discriminating fixture** — an "orders by list A, not list B" test fed data where A == B (e.g. `[0,1]` in both), so both implementations yield the same result. REVERSE the fixture (`[1,0]`) so the wrong impl produces a DIFFERENT result.

   Require exact/normalized match and verify the referenced object actually exists.
8. **Do not trust a review that mirrors the coder's scope** — the review prompt must add "list every OTHER path performing the same operation". Fix by INVARIANT, not by location.
9. **A reviewer that flip-flops on the same detail across passes** is the convergence signal to CLASSIFY (accepted residual / design decision), not to dispatch another fix round.
10. **Tool-dependent stubs are accepted residuals, not loop-forever targets.** When acceptance criteria depend on tools absent from the build env (a GPU, a licensed binary, a heavyweight desktop app), the coder leaves honest fail-closed `NotImplementedError` stubs and the tests gate/skip on tool absence. Tell the REVIEWER explicitly which items are deferred, or it re-flags them forever. The review tail converges the same way: once the remaining STILL-OPEN findings drop to LOW-severity test coverage on CORRECT code (not bugs), fold them into ONE final coder pass or merge — classify (parent authority), do not dispatch another full review round.
11. **Issues that bootstrap the same package skeleton conflict in parallel** — two issues that both write the package manifest (`pyproject.toml`, `package.json`) + the package dir must run SEQUENTIALLY (first merges, then the second builds on the same skeleton). Pin the package LAYOUT (e.g. flat vs `src/`) ONCE in the PRD or a shared decision BEFORE the planners run, and give that same rule to every planner and coder — two planners left to decide independently will disagree, and the second issue's coder will otherwise re-create what the first already built.
12. **Ground external-tool assumptions against the real binary — a plan's shell-out step is a hypothesis, not a fact.** The planner writes a command and ASSUMES its output shape; the reviewer (or parent) must RUN the real tool and confirm it. A wrong assumption is an architectural break the coder faithfully implements, not a small bug. Three variants:
    - **Tool side:** a flag assumed to emit structured output exits 0 with EMPTY output on the real install (e.g. a CLI option that needs an optional data pack/voice that isn't installed). Run it.
    - **Test side:** the coder's VM carries runtime deps the clean verify env does NOT (a heavy dep pulled transitively by another package), so a test importing a runtime-only dep passes on the coder's box and fails clean — the self-reported pass count hides a dependency leak into the default suite; only the clean-env re-run exposes it. Verify in an env with ONLY the declared unit-test deps, not the coder's full runtime env.
    - **Library side:** a call with a wrong argument TYPE that only fails at real runtime (a plain tuple where the API demands a typed object). The reviewer catches this by reading the real API signature, not by running the tool. Engine/enum identifiers drift across versions too — probe the enum, never hardcode it.

    Concrete instances of all three (plus the enum-drift case) are in `references/seven-3d-examples.md`.
