#!/usr/bin/env python3
"""Triage open PRs via local `claude -p` (Claude Code CLI, runs on this host).

Usage: claude-triage.py <config.json> [max_concurrent]

config.json:
{
  "workdir": "/abs/path/to/repo",
  "out_dir": "/abs/path/for/reports",
  "model": "sonnet",
  "max_turns": 15,
  "prs": [ {"number": 268, "branch": "fix/flaky-e2e-round2",
            "title": "...", "merge_state": "DIRTY"}, ... ]
}

Each PR gets its own `claude -p` process. Bounded concurrency via
ThreadPoolExecutor; a monitor thread samples loadavg and warns when the
host is saturated so the operator can step the cap down.
"""
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

MODEL = "sonnet"
MAX_TURNS = 15
TIMEOUT = 1800  # 30 min per PR (large diffs take a while)


def prompt(pr):
    return (
        "You are triaging an OPEN pull request on a git repo to decide MERGE vs CLOSE vs REBASE. "
        "You work in the already-cloned repo checkout (the current directory).\n\n"
        f"PR #{pr['number']} — branch `origin/{pr['branch']}` — title: {pr['title']}\n"
        f"GitHub merge state: {pr['merge_state']}.\n\n"
        "STEP 1: `git fetch origin main` and `git fetch origin "
        f"{pr['branch']}`. Verify `git rev-parse origin/main` is current; state the "
        "origin/main SHA you used on your first output line.\n\n"
        "STEP 2: read the full diff with `git diff origin/main...origin/"
        f"{pr['branch']}` (three-dot = branch changes since its merge-base with main). "
        "If it is large, run `git diff --stat origin/main...origin/"
        f"{pr['branch']}` first, then read every hunk.\n\n"
        "STEP 3: decide whether this change is still needed by comparing against current "
        "origin/main. Check specifically:\n"
        "  - Is this change ALREADY in main (superseded)? grep the touched files/symbols on main.\n"
        "  - Do the files it touches still exist in the same form on main?\n"
        "  - Does the problem it fixes (a test, a config, an i18n key) still exist on main?\n"
        "  - For i18n/translation PRs: do the added keys already exist in app/locales/{en,fr}/common.json on main?\n\n"
        "Be decisive. A ~5-month-old PR whose changes are already in main, or whose target "
        "files were rewritten since, is CLOSE. MERGE only if the change is genuinely still "
        "missing AND correct. REBASE if still needed but conflicts must be manually resolved.\n\n"
        "REPORT (no prose beyond the SHA line):\n"
        "VERDICT: MERGE | CLOSE | REBASE\n"
        "SUMMARY: <1-2 sentences>\n"
        "REASON: <why — cite specific files/symbols you checked on main>\n"
        "CONFLICTS: <list, or 'none'>\n"
    )


def run_one(pr, workdir, model, max_turns):
    cmd = [
        "claude", "-p", prompt(pr),
        "--allowedTools", "Read,Grep,Bash",
        "--max-turns", str(max_turns),
        "--model", model,
        "--no-session-persistence",
        "--output-format", "text",
    ]
    try:
        r = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=TIMEOUT)
        return {"pr": pr["number"], "branch": pr["branch"], "rc": r.returncode,
                "stdout": r.stdout, "stderr": r.stderr}
    except subprocess.TimeoutExpired:
        return {"pr": pr["number"], "branch": pr["branch"], "rc": -1,
                "stdout": "", "stderr": "TIMEOUT"}


def monitor(nproc, stop):
    while not stop.wait(5):
        la = os.getloadavg()[0]
        if la > nproc * 1.0:
            print(f"[load-warn] loadavg={la:.2f} > nproc={nproc}", file=sys.stderr)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    cfg = json.load(open(sys.argv[1]))
    workdir = cfg["workdir"]
    out_dir = cfg["out_dir"]
    model = cfg.get("model", MODEL)
    max_turns = cfg.get("max_turns", MAX_TURNS)
    prs = cfg["prs"]
    max_workers = int(sys.argv[2]) if len(sys.argv) > 2 else cfg.get("max_concurrent", 3)
    os.makedirs(out_dir, exist_ok=True)

    nproc = os.cpu_count() or 4
    stop = threading.Event()
    mon = threading.Thread(target=monitor, args=(nproc, stop), daemon=True)
    mon.start()

    print(f"dispatching {len(prs)} PRs, max_concurrent={max_workers}, model={model}", file=sys.stderr)
    results = {}
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(run_one, p, workdir, model, max_turns): p for p in prs}
        for fut in as_completed(futs):
            r = fut.result()
            results[r["pr"]] = r
            with open(os.path.join(out_dir, f"pr-{r['pr']}.md"), "w") as f:
                f.write(f"# PR {r['pr']} ({r['branch']}) triage\n\nrc={r['rc']}\n\n{r['stdout']}\n")
                if r["stderr"]:
                    f.write(f"\n--- stderr ---\n{r['stderr']}\n")
            print(f"[done] PR {r['pr']} rc={r['rc']}", file=sys.stderr)

    stop.set()
    mon.join(timeout=1)
    ok = sum(1 for r in results.values() if r["rc"] == 0)
    print(json.dumps({"ok": ok, "total": len(prs), "out_dir": out_dir}))
    return 0 if ok == len(prs) else 1


if __name__ == "__main__":
    sys.exit(main())
