# Claude worktrees for a parallel slice wave

The build loop is `implement-loop`. This note is only the Claude Code mechanics for running one wave of that loop locally. Folding the resulting branches into one PR is `agent-dispatch/references/consolidation.md`.

When a PRD is broken into vertical slices with dependencies, run every slice whose blockers are already merged, each agent in its own git worktree.

## Per-agent setup

```
git worktree add /root/wt/<name> -b <branch>
ln -sfn <repo>/.venv /root/wt/<name>/.venv   # share ONE venv across worktrees
```

Before launching, pre-seed the gitignored env and `unset PYTHONPATH`.

## Launch

- Write the full agent prompt to a file and invoke `claude -p "$(cat prompt.txt)"`.
- Flags: `--model sonnet --allowedTools "Read,Write,Edit,Bash,Glob,Grep" --max-turns 40 --no-session-persistence`. Budget more than 40 turns for a slice that spans backend and web, or split it. Capture output to a file outside the repo.
- The agent commits and pushes its branch. It does not open a PR or merge. The parent opens the PR.

Waves: merge blockers first, then branch each new wave off the freshly merged `main`.

## Parent merge

1. Read the diff yourself: `git fetch origin <branch> && git diff main...<branch>`. Check the captured output for `Reached max turns`, and confirm the branch reached `origin` before opening a PR.
2. `gh pr create --repo <repo> --base main --head <branch> --body "Closes #<issue>"`, then merge through `ship-pr`. Run `gh pr merge` from the main checkout, not from a slice worktree. Verify the issue closed: `gh issue view <n> --json state -q .state`.
3. When parallel branches touch the same file, merge one at a time. If the next PR is behind, rebase it inside its worktree: `git rebase origin/main`, keep both sides, `git add <file> && git rebase --continue`, re-run the suite, `git push --force`, then retry the merge.
4. Between waves: `git worktree remove <wt> --force && git branch -D <branch> && git worktree prune`.

A REQUEST_CHANGES that has blockers goes back to a coder on the same branch. Non-blocking nits can fold into the next slice's coder prompt.

## Pitfalls

- **A stray `PYTHONPATH` pollutes the project venv.** A leftover value pointing at another interpreter's `site-packages` makes `import` resolve compiled modules from the wrong Python (`cannot import name ... from pydantic_core`). `unset PYTHONPATH` before every python or pytest command in the worktree.
- **A `.venv` symlink is not matched by `.venv/` in `.gitignore`.** Add a plain `.venv` line, or the shared-venv symlink gets committed.
- **Pre-seed gitignored env in a fresh worktree before launching.** Install scripts read env at postinstall (Prisma's `env("DATABASE_URL")` hard-fails `prisma generate`), and `.env` is gitignored. Create the env file and run the install yourself first. Set the same dummy `DATABASE_URL` on the CI install job. `prisma generate` only parses the config, so any well-formed URL works.
- **Deleting conflict markers on a keep-both rebase can drop a closing brace.** After every resolution, grep for `<<<<<<<` / `=======` / `>>>>>>>` and run typecheck before continuing the rebase.
- **Two slices that add a same-named helper auto-merge with no conflict markers and then fail typecheck** (`Duplicate identifier`). Grep the merged file for the symbol and rename the narrower one.
- **Parallel worktrees collide on the Playwright dev-server port.** Run e2e with an explicit free `PORT`. A single e2e failure under full-suite load that passes alone is a flake: re-run that test in isolation.
- **A scratch browser script in a pnpm repo must import from `@playwright/test`, not `playwright`.** pnpm does not hoist `playwright` unless it is a direct dependency.
- **A button inside a message bubble breaks another slice's exact `toHaveText`.** The button label joins the listitem's `textContent`. Relax the assertion to a content regex, or keep action controls out of the text bubble.
- **Exit 0 can hide `--max-turns`.** After any agent finishes, grep the captured output for `Reached max turns`, and check `git status --short` and `git log` before reviewing.
- **Run `gh pr merge` from the main checkout.** From a worktree it fails with `fatal: 'main' is already used by worktree`, or prints `failed to delete local branch` while the GitHub merge already succeeded. Verify with `gh pr view <n> --json state,mergedAt`, then remove the worktree and delete the branch yourself.
