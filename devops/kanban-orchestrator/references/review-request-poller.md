# Review-request poller — `needs-review` label → reviewer kanban task

## Problem

Branch protection needs one approval from a distinct identity. That approval is
posted by the Hermes reviewer as `hermes-sevenai-reviewer[bot]`, using the App key
that lives only on this host (ADR 0009: agents never hold it). Agents running
elsewhere (Claude Code cloud, Cursor cloud) cannot run `hermes kanban create`,
and GitHub does not let anyone "request review" from an App (the
`requested_reviewers` API answers 200 and adds nobody).

## Contract

| Who | Does | Signal |
|-----|------|--------|
| Requesting agent | Adds label `needs-review` to its PR once CI is green | label |
| Poller (this host, every 2 min) | Creates one reviewer task per PR head commit, swaps `needs-review` → `review-pending` | label |
| Reviewer task | Ends with a GitHub review: APPROVE, REQUEST_CHANGES, or COMMENT when blocked, then removes `review-pending` | PR review event |
| Requesting agent | Wakes on the review event and reads the verdict | — |

The poller never tries to detect reviewer completion — it cannot observe the
reviewer's kanban state from GitHub. The reviewer owns the done signal: posting
the review AND clearing the label. The requesting agent learns the outcome from
its PR subscription: the review event wakes it. Nothing polls the kanban board
from outside this host.

After a push, `dismiss_stale_reviews` drops the approval: the agent re-adds
`needs-review`. The idempotency key includes the head SHA, so the new request
gets a new task and a re-run tick never duplicates one.

## Deploy

```bash
cp devops/kanban-orchestrator/scripts/review-request-poller.py ~/.hermes/scripts/
hermes cron create "every 2m" --name review-request-poller \
  --script review-request-poller.py --no-agent --deliver local
```

Labels `needs-review` and `review-pending` must exist on each repo. Add a repo
with one line in `REPOS` (board + reviewer skills).

## Behaviour notes

- Silent when idle (`--no-agent` delivers stdout verbatim).
- On a failed `hermes kanban create` the label is kept, so the next tick retries.
- Task text carries "PR #N", never a raw PR URL (dispatcher `active_pr` guard).
- Drafts are reviewed too: the approval is what branch protection needs; the
  human still decides when to mark ready and merge.
- The reviewer removes `review-pending` as its final act. If a reviewer dies
  without posting a review, the label lingers and the requester stays pending —
  that is a kanban block-watchdog / crash-recovery concern, not something the
  poller can (or should) resolve from the GitHub side.
