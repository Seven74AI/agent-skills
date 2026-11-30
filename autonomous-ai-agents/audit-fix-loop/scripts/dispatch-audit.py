#!/usr/bin/env python3
"""Dispatch N Cursor cloud audit agents (one per lens), findings-only.

Usage: dispatch-audit.py <config.json>

config.json:
{
  "repo_url": "https://github.com/OWNER/REPO.git",
  "expected_sha": "<full 40-char sha of origin/main>",
  "out_dir": "/abs/path/for/reports",
  "boundaries": "STANDING BOUNDARIES text (shared PRE, injected into every prompt)",
  "lenses": { "lens-name": "LENS + FOCUS text", ... }
}

One thread per lens. Every agent: `git fetch && git reset --hard origin/main`, verify
HEAD == expected_sha (re-fetch+retry if not), state the audited SHA on line one, loop
internally until exhausted, then return findings in a pipe-delimited format
(file:line | severity | what | why | fix | confidence). Reports written to
<out_dir>/<lens>.md. Exit 0 = all reports written; 1 = partial (re-dispatch ONLY the
crashed lens with the SAME prompt — a transport drop does not invalidate siblings).

Prereqs: CURSOR_API_KEY (env or /root/.hermes/.env) + cursor_sdk in the interpreter.
Run with the committed venv python (has cursor_sdk), NOT a bare python3.
"""
import json
import os
import sys
import threading

MODEL = os.environ.get("CURSOR_MODEL", "composer-2.5")


def get_api_key():
    k = os.environ.get("CURSOR_API_KEY")
    if k:
        return k.strip()
    for line in open("/root/.hermes/.env"):
        if line.startswith("CURSOR_API_KEY="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("CURSOR_API_KEY not found")


def build_prompt(lens, focus, boundaries, expected_sha):
    return (
        "You are auditing a repository against a pinned commit. FINDINGS ONLY — do not "
        "edit code, do not open PRs, do not run fixes.\n\n"
        f"STEP 1 (mandatory): run `git fetch origin && git reset --hard origin/main`, then "
        f"verify `git rev-parse HEAD == {expected_sha}`. If it differs, re-fetch and retry — "
        f"do NOT audit a stale checkout. State the HEAD sha you audited on your first output "
        f"line.\n\n"
        f"{focus}\n\n"
        f"{boundaries}\n\n"
        "METHOD: audit the WHOLE repo through your lens. Loop internally until exhausted: "
        "audit -> verify every lead against live code (drop fixed/false leads) -> for each "
        "confirmed finding, grep its symbol + call sites to chase adjacent surfaces -> re-scan "
        "until a full pass adds nothing. State your pass count.\n\n"
        "REPORT FORMAT (findings only, no prose beyond the SHA line + pass count). One line "
        "per finding, pipe-delimited: `file:line-range | severity | what-is-wrong | "
        "why-it-matters | suggested-fix | confidence`. severity in {critical, high, medium, "
        "low}; confidence in {high, medium, low}. Zero findings -> output `NO FINDINGS`. "
        "Uncertain leads go in a trailing `LOW-CONFIDENCE` section, not counted as findings."
    )


def dispatch(lens, focus, boundaries, expected_sha, repo_url, api_key):
    from cursor_sdk import (
        Agent,
        AgentOptions,
        CloudAgentOptions,
        CloudRepository,
        CursorAgentError,
    )

    opts = AgentOptions(
        api_key=api_key,
        model=MODEL,
        cloud=CloudAgentOptions(
            repos=[CloudRepository(url=repo_url)],
            auto_create_pr=False,
            open_as_cursor_github_app=True,
            skip_reviewer_request=True,
        ),
    )
    try:
        agent = Agent.create(opts)
    except CursorAgentError as e:
        return {"lens": lens, "status": "startup_failed", "error": str(e)}

    run = agent.send(build_prompt(lens, focus, boundaries, expected_sha))
    result = run.wait()
    out = {"lens": lens, "status": str(result.status), "report": (result.result or "")[:40000]}
    if result.error_code:
        out["error_code"] = result.error_code
    if result.error_message:
        out["error_message"] = result.error_message
    agent.close()
    return out


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    cfg = json.load(open(sys.argv[1]))
    repo_url = cfg["repo_url"]
    expected_sha = cfg["expected_sha"]
    out_dir = cfg["out_dir"]
    boundaries = cfg["boundaries"]
    lenses = cfg["lenses"]
    os.makedirs(out_dir, exist_ok=True)

    api_key = get_api_key()
    results = {}
    threads = [
        threading.Thread(
            target=lambda l=l, f=f: results.setdefault(
                l, dispatch(l, f, boundaries, expected_sha, repo_url, api_key)
            )
        )
        for l, f in lenses.items()
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    ok, errors = 0, {}
    for lens in lenses:
        r = results.get(lens)
        if not r:
            errors[lens] = "no result"
            continue
        if r["status"] != "finished":
            errors[lens] = f"status={r['status']} err={r.get('error') or r.get('error_message')}"
            continue
        with open(os.path.join(out_dir, f"{lens}.md"), "w") as f:
            f.write(f"# {lens} audit\n\nExpected SHA: {expected_sha}\n\n{r['report']}\n")
        ok += 1

    print(json.dumps({"ok": ok, "errors": errors, "out_dir": out_dir}))
    return 0 if ok == len(lenses) else 1


if __name__ == "__main__":
    sys.exit(main())
