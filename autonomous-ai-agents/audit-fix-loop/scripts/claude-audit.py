#!/usr/bin/env python3
"""Dispatch N audit agents via local `claude -p` (one per lens), findings-only.

Usage: claude-audit.py <config.json> [max_concurrent]

config.json:
{
  "workdir": "/abs/path/to/repo",
  "out_dir": "/abs/path/for/reports",
  "model": "opus",
  "max_turns": 60,
  "expected_sha": "<full 40-char sha of origin/main>",
  "boundaries": "STANDING BOUNDARIES text (shared PRE, injected into every prompt)",
  "lenses": { "lens-name": "LENS + FOCUS text", ... },
  "max_concurrent": 3
}

Every agent: read CONTEXT.md + ADRs (intended design). This dispatcher is local
`claude -p`, so the brief must NOT `git reset --hard`. If `git status --short`
is non-empty, stop. Otherwise `git fetch origin && git merge --ff-only origin/main`,
verify HEAD == expected_sha, state audited SHA on line one, loop internally until
exhausted, report findings pipe-delimited:
`file:line-range | severity | what | why | fix | confidence`.
Reports written to <out_dir>/<lens>.md.
"""
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

TIMEOUT = 3600  # 60 min per lens (whole-repo audit is large)


def build_prompt(lens, focus, boundaries, expected_sha):
    return (
        "You are auditing a repository against a pinned commit. FINDINGS ONLY — do NOT edit "
        "code, do NOT open PRs, do NOT run fixes, do NOT run the test suite.\n\n"
        "STEP 0 (design): read CONTEXT.md and docs/decisions/*.md (ADRs) to learn the intended "
        "design, invariants, and terminology. Audit the code AGAINST the documented design, not "
        "against cold code reading.\n\n"
        "STEP 1 (mandatory, local tree): if `git status --short` is not empty, stop and "
        "report DIRTY — do not `git reset --hard`. Otherwise run "
        "`git fetch origin && git merge --ff-only origin/main`, then verify "
        f"`git rev-parse HEAD == {expected_sha}`. If it differs, re-fetch and retry — do NOT audit "
        "a stale checkout. State the HEAD sha you audited on your first output line.\n\n"
        f"YOUR LENS AND FOCUS:\n{focus}\n\n"
        f"STANDING BOUNDARIES (the repo's invariant checklist — report WHICH boundary a finding "
        f"breaks, not just the local bug):\n{boundaries}\n\n"
        "METHOD: audit the WHOLE repo through your lens. Loop internally until exhausted: "
        "audit -> verify every lead against live code (drop fixed/false leads) -> for each "
        "confirmed finding, grep its symbol + call sites to chase adjacent/sibling surfaces -> "
        "re-scan until a full pass adds nothing. State your pass count.\n\n"
        "REPORT FORMAT (findings only, no prose beyond the SHA line + pass count). One line per "
        "finding, pipe-delimited: `file:line-range | severity | what-is-wrong | why-it-matters | "
        "suggested-fix | confidence`. severity in {critical, high, medium, low}; confidence in "
        "{high, medium, low}. Zero findings -> output `NO FINDINGS`. Uncertain leads go in a "
        "trailing `LOW-CONFIDENCE` section, not counted as findings."
    )


def run_one(lens, focus, boundaries, expected_sha, workdir, model, max_turns):
    cmd = [
        "claude", "-p", build_prompt(lens, focus, boundaries, expected_sha),
        "--allowedTools", "Read,Grep,Glob,Bash",
        "--max-turns", str(max_turns),
        "--model", model,
        "--no-session-persistence",
        "--output-format", "text",
    ]
    try:
        r = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=TIMEOUT)
        return {"lens": lens, "rc": r.returncode, "stdout": r.stdout, "stderr": r.stderr}
    except subprocess.TimeoutExpired:
        return {"lens": lens, "rc": -1, "stdout": "", "stderr": "TIMEOUT"}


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
    model = cfg.get("model", "opus")
    max_turns = cfg.get("max_turns", 60)
    expected_sha = cfg["expected_sha"]
    boundaries = cfg["boundaries"]
    lenses = cfg["lenses"]
    max_workers = int(sys.argv[2]) if len(sys.argv) > 2 else cfg.get("max_concurrent", 3)
    os.makedirs(out_dir, exist_ok=True)

    nproc = os.cpu_count() or 4
    stop = threading.Event()
    mon = threading.Thread(target=monitor, args=(nproc, stop), daemon=True)
    mon.start()

    print(f"dispatching {len(lenses)} lenses, max_concurrent={max_workers}, model={model}",
          file=sys.stderr)
    results = {}
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(run_one, l, f, boundaries, expected_sha, workdir, model, max_turns): l
                for l, f in lenses.items()}
        for fut in as_completed(futs):
            r = fut.result()
            results[r["lens"]] = r
            with open(os.path.join(out_dir, f"{r['lens']}.md"), "w") as f:
                f.write(f"# {r['lens']} audit\n\nExpected SHA: {expected_sha}\nrc={r['rc']}\n\n{r['stdout']}\n")
                if r["stderr"]:
                    f.write(f"\n--- stderr ---\n{r['stderr']}\n")
            print(f"[done] {r['lens']} rc={r['rc']}", file=sys.stderr)

    stop.set()
    mon.join(timeout=1)
    ok = sum(1 for r in results.values() if r["rc"] == 0)
    print(json.dumps({"ok": ok, "total": len(lenses), "out_dir": out_dir}))
    return 0 if ok == len(lenses) else 1


if __name__ == "__main__":
    sys.exit(main())
