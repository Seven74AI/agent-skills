#!/usr/bin/env python3
"""Review-request poller: turns a `needs-review` PR label into a Hermes reviewer task.

Any agent (Claude Code, Cursor, a Hermes coder) asks for a review by adding the
`needs-review` label to its PR. This script, run by a Hermes cron with
--no-agent, finds those PRs, creates one reviewer kanban task per PR head
commit, then swaps the label for `review-pending`.

The poller does NOT detect when the review is done — it can't observe the
reviewer's kanban state from GitHub. The reviewer is the only actor that knows
it finished, so the reviewer owns the done signal: it posts the GitHub review
(approve, request changes, or a comment when blocked) and then removes
`review-pending` itself. The review event is how the requesting agent learns
the review is done.

The hermes-sevenai-reviewer App key never leaves this host (ADR 0009): agents
only need permission to add a label.

Deploy:
  hermes cron create "every 2m" --name review-request-poller \
    --script review-request-poller.py --no-agent --deliver local

Silent when idle: stdout is delivered verbatim by --no-agent crons, so it prints
only when it created a task or hit an error.
"""

import json
import subprocess
import sys

LABEL = "needs-review"  # an agent adds this to ask for a review
PENDING = "review-pending"  # poller swaps to this once a task exists; reviewer removes it when done

# repo -> kanban board and the reviewer's project skills. Add a repo with one line.
REPOS = {
    "Seven74AI/music-library": {
        "board": "music-library",
        "skills": ["music-library", "kanban-project-workflow", "github-code-review"],
    },
}


def gh_json(*args):
    out = subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout
    return json.loads(out) if out.strip() else None


def labelled_prs(repo):
    issues = gh_json(f"repos/{repo}/issues?state=open&labels={LABEL}&per_page=100")
    return [i["number"] for i in issues or [] if "pull_request" in i]


def task_body(repo, pr):
    checks = gh_json(f"repos/{repo}/commits/{pr['head']['sha']}/check-runs?per_page=100")
    rollup = sorted(
        f"{c['name']}={c['conclusion'] or c['status']}" for c in (checks or {}).get("check_runs", [])
    )
    # No raw PR URL: the dispatcher's active_pr guard blocks respawn on PR URLs in task text.
    return "\n".join(
        [
            "## Context",
            f"PR #{pr['number']} at {repo} — {pr['title']}",
            f"Branch {pr['head']['ref']}, head {pr['head']['sha'][:12]}, base {pr['base']['ref']}.",
            f"Requested by {pr['user']['login']} via the `{LABEL}` label.",
            "Read the PR body and the issues it links; feature docs in docs/ win over older tickets.",
            "## Review axes: Correctness, Completeness, Standards, Test coverage",
            f"## CI at request time: {', '.join(rollup) or 'no checks yet'}",
            "## Verdict",
            "Approve: post the APPROVE review as hermes-sevenai-reviewer[bot] (App identity, "
            "post-github-review.py) — never as the PR author. Do not merge.",
            "Request changes: post a REQUEST_CHANGES review with concrete asks; the author "
            f"re-adds `{LABEL}` after fixing.",
            "Blocked or unable to finish: post a COMMENT review saying why.",
            "## Final step (all verdicts)",
            f"After posting your review, remove the `{PENDING}` label from the PR. Your GitHub "
            "review is the ONLY signal the requesting agent receives — a kanban completion "
            "without a review leaves the author waiting forever.",
        ]
    )


def create_task(cfg, repo, pr):
    sha = pr["head"]["sha"]
    cmd = [
        "hermes", "kanban", "--board", cfg["board"], "create",
        "--assignee", "reviewer",
        "--priority", "3",
        "--max-runtime", "3600s",
        # One task per PR head: a re-request after a new push gets a new task,
        # a re-run of this tick after a crash does not duplicate.
        "--idempotency-key", f"review:{repo}#{pr['number']}@{sha}",
        "--body", task_body(repo, pr),
    ]
    for skill in cfg["skills"]:
        cmd += ["--skill", skill]
    cmd.append(f"Review: PR #{pr['number']} — {pr['title']}"[:120])
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def process(repo, cfg):
    for number in labelled_prs(repo):
        try:
            pr = gh_json(f"repos/{repo}/pulls/{number}")
            create_task(cfg, repo, pr)
            gh_json("-X", "POST", f"repos/{repo}/issues/{number}/labels", "-f", f"labels[]={PENDING}")
            gh_json("-X", "DELETE", f"repos/{repo}/issues/{number}/labels/{LABEL}")
            print(f"review-request-poller: reviewer task created for {repo} PR #{number} @ {pr['head']['sha'][:7]}")
        except subprocess.CalledProcessError as e:
            # Keep the label so the next tick retries.
            err = (e.stderr or "").strip().splitlines()[-1:] or [str(e)]
            print(f"review-request-poller: {repo} PR #{number} failed, label kept: {err[0]}")


def main():
    for repo, cfg in REPOS.items():
        try:
            process(repo, cfg)
        except subprocess.CalledProcessError as e:
            print(f"review-request-poller: cannot list {repo}: {(e.stderr or str(e)).strip()[:200]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
