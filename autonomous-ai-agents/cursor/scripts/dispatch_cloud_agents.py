#!/usr/bin/env python3
"""Dispatch a Cursor cloud agent and wake the orchestrator the moment it finishes.

The on_did_change_status -> DONE_STATUS marker + terminal(notify=["DONE_STATUS"]) pattern
is ALREADY APPLIED here. Use this script instead of hand-writing a dispatch — a
notification fix that lives only in SKILL.md but not in the script you actually run
is a fix that never happens.

Usage:
  python3 dispatch_cloud_agents.py --prompt-file /tmp/brief.md [--repo URL] [--model composer-2.5] [--pr]
  echo "prompt..." | python3 dispatch_cloud_agents.py   # prompt on stdin

Flags:
  --pr          auto_create_pr=True (coding tasks). Omit for research/review (no PR).
  --model       composer-2.5 (coding) or grok-4.7 (research/review). Confirm against Cursor.models.list().
  --repo        default Seven74AI/emberfall.git.

Run with `terminal(background=True, notify=["DONE_STATUS"])` so you wake on the
terminal status, not at process exit.
"""
import os
import sys
import argparse

KEY = os.environ.get("CURSOR_API_KEY") or open("/root/.hermes/.env").read().split("CURSOR_API_KEY=")[1].split("\n")[0].strip().strip('"').strip("'")
TERMINAL = {"finished", "error", "cancelled", "expired"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt-file", "-p", help="file with the prompt text (or read stdin)")
    ap.add_argument("--repo", default="https://github.com/Seven74AI/emberfall.git")
    ap.add_argument("--model", default="composer-2.5")
    ap.add_argument("--pr", action="store_true", help="auto_create_pr=True (coding); omit for research/review")
    args = ap.parse_args()

    prompt = open(args.prompt_file).read() if args.prompt_file else sys.stdin.read()
    if not prompt.strip():
        sys.exit("no prompt given (--prompt-file or stdin)")

    from cursor_sdk import Agent, AgentOptions, CloudAgentOptions, CloudRepository

    opts = AgentOptions(
        api_key=KEY,
        model=args.model,
        cloud=CloudAgentOptions(
            repos=[CloudRepository(url=args.repo)],
            auto_create_pr=args.pr,
            open_as_cursor_github_app=args.pr,  # open as Cursor's App so a fork PR actually opens
            skip_reviewer_request=True,
        ),
    )
    with Agent.create(opts) as agent:
        run = agent.send(prompt)
        run.on_did_change_status(lambda s: (sys.stdout.write(f"\nDONE_STATUS {s}\n") or sys.stdout.flush())
            if s in TERMINAL else None)
        result = run.wait()
        print("STATUS:", result.status)
        print("RESULT:", (result.result or "")[:1500])
        if result.git and result.git.branches:
            for b in result.git.branches:
                print("BRANCH:", getattr(b, "branch", None), "PR:", getattr(b, "pr_url", None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
