# Consolidation: N parallel branches → ONE PR

This reference is the single owner of the keep-both cherry-pick procedure. For the conflict
resolution itself, load **`resolving-merge-conflicts`**: preserve both intents, read the primary
sources for each hunk, never `--abort`, run the project's checks, then finish.

Claude worktree mechanics (shared venv, merge from the main checkout, max-turns) live in
`implement-loop/references/claude-worktrees.md`. Do not copy this procedure back into a backend skill.

## Procedure

1. **Precondition:** N coders ran in parallel on **disjoint** file sets. Each pushed a branch with no PR.
   If two slices touch the same files, they should have run sequentially (see `implement-loop`, Parallelism).
2. Dispatch ONE consolidation agent (consolidate row of the `agent-dispatch` model table). Its brief:
   - `git checkout -b consolidate/<round> origin/main`.
   - Cherry-pick each branch's commits in dependency-safe order: isolated slices first, the wide refactor last.
   - **Keep both on conflict.** Every branch's intended change must survive. Example: one branch
     extracted a helper and removed an import, while another renamed a different import in the same file.
     Resolve to both: keep the new import, drop the one the first branch already made stale, then grep
     the resolved file for the removed symbol.
   - **List every guard and every intended change** from every branch in the brief, and mark every file
     touched by more than one branch as keep-ALL. Two branches editing the same function cherry-pick into
     last-writer-wins and silently drop the first guard.
   - **Complementary pairs** (two helpers implementing one invariant) look like alternatives. Name the invariant and keep both.
   - **A "remove dead code" branch goes stale** once a sibling makes that symbol live. Keep the symbol, drop only the removal, and check the net diff.
   - **Hooks:** `git cherry-pick --continue` hangs on pre-commit hooks. Use
     `GIT_EDITOR=true git -c core.hooksPath=/dev/null cherry-pick --continue`; `--no-verify` is not
     valid on `cherry-pick --continue` in every git version.
   - Run the full suite, then push ONE branch.
3. The parent opens ONE PR and dispatches ONE review. The review prompt lists every branch's intended change.
4. **Verify that every branch's full file set landed.** A dropped branch can still pass the suite if nothing imports it yet.
   Also check for duplicate identifiers after a "clean" auto-merge, and for a dropped closing brace from a
   keep-both resolution.
5. Merge once via `ship-pr`.
