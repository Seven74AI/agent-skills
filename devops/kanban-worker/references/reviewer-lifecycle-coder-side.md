# Reviewer Task Lifecycle — Coder Side

## After rejection: create a NEW reviewer task, don't expect re-dispatch

When a reviewer task completes with `REJECT` (or `kanban_complete(approved: false)`),
the task is **done** — it won't be re-dispatched by the kanban dispatcher. If the coder
pushes fixes after the reviewer finished, the coder MUST create a **fresh** review ticket.

The sequence:
1. Reviewer reviews PR → finds CI failures / code issues → completes with REJECT
2. Coder pushes fixes (commits land on branch, CI re-runs)
3. Coder creates a **new** `kanban_create` reviewer task (not re-use the old one)
4. New reviewer task runs against the latest commit, sees green CI → approves

**❌ Wrong**: expecting the old reviewer task to notice new commits or re-spawn.
**✅ Right**: `kanban_create` a fresh review ticket with updated body referencing
the latest commit SHA and CI run URL.

### Real case (music-library 2026-07-20)

PR #232 had 3 CI failures. Reviewer ran 3 times (runs #1224, #1225, #1226) against
commit `9fc4775`, all found CI red, and completed with REJECT. The coder pushed
3 more fix commits (`e5d7921`, `c89e8d1`, `257c830`) after the reviewer finished.
Ticketed `t_e3cfde25` was `done` — dispatcher would never re-dispatch it even if
the coder unblocked it. Solution: create `t_23de405e` as a fresh reviewer task,
which ran against `257c830` (all green) and approved.

### How to detect this

```bash
hermes kanban --board <board> show <reviewer_task_id> | grep "status:"
# status: done → need new ticket
# status: blocked → may be awaiting re-review, check comments
```

### Prevention

When creating a reviewer ticket for fixes applied after rejection:
- Include the latest commit SHA in the body: `(commit \`abc123\`)`
- Include the CI run URL so the reviewer can verify green without guessing
- Note "Previous review (t_XXXX) REJECTED — all issues now fixed"

## After approval: verify mergeability before completing

Even when the reviewer approves, the PR might not auto-merge due to:
- `mergeStateStatus: BEHIND` (branch out of date)
- `mergeStateStatus: DIRTY` (merge conflicts)
- `mergeable: CONFLICTING`
- GitHub auto-merge silently failing

Always verify: `gh pr view <N> --json mergeStateStatus,mergeable,reviewDecision`
before `kanban_complete`.
