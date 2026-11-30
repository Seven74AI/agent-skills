---
name: cursor
description: Delegate coding, review, audit, or research to Cursor cloud agents.
version: 1.1.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Coding-Agent, Cursor, Cloud-Agents, Code-Review, delegation]
    related_skills: [codex, opencode, claude-code, claude-code-agents, audit-fix-loop, github-auth]
---

# Cursor SDK — Cloud Agents

Delegate coding/review tasks to Cursor cloud agents via the Cursor SDK (`cursor-sdk` Python / `@cursor/sdk` TS). The cloud runtime is a Cursor-hosted VM that clones the repo, runs the agent, and can open real PRs. Local runtime runs on the caller's machine against `cwd`.

Spawn a coder (`auto_create_pr=True`) or reviewer (`auto_create_pr=False`) via the SDK, then apply the result — open the PR yourself if needed, approve as the App, merge. For the multi-round audit→fix→review→merge loop that ORCHESTRATES these agents, see the audit-fix-loop skill.

The Hermes kanban thin-dispatcher wiring (`cursor-coder` / `cursor-reviewer` executor profiles) is LEGACY — see `references/kanban-executor.md`.

## When to use

- Building features or refactoring
- PR reviews
- Batch issue fixing
- Audit / discovery sweeps (findings-only) — see the Audit section below
- Pure web research (model/product/service discovery) — see Research section below
- Any coding task where the Cursor cloud VM/sandbox is wanted instead of a local CLI

Requires the Cursor SDK, a `CURSOR_API_KEY`, and repo access (see Pitfalls).

## Hard rule — pull latest before ANY work

Every coding brief MUST begin with `git fetch origin <base> && git reset --hard origin/<base>` and a SHA check (`git log --oneline -1`) before the agent touches anything. Cloud VMs reuse cached checkouts, so even a fresh dispatch can land on a pre-merge base. This is step one of every dispatch prompt, no exceptions. `reset --hard` is safe HERE only because the cloud VM is isolated — a LOCAL agent (Claude `-p` headless, Codex, OpenCode local) must `git status` first and use `fetch`+`merge`, never `reset --hard` (see claude-code-agents). Claude `--cloud` is also an isolated sandbox, but it is interactive-only (cannot combine with `-p`), so headless Claude dispatch is always local.

## Dispatch location — prefer cloud, local only for VPS-only work

Cursor runs BOTH cloud (Cursor-hosted VM) and local (on this VPS via the subscription, against `cwd`). DEFAULT TO CLOUD — it offloads the host and isolates git state. Run LOCAL only when the task needs VPS-only access: files OUTSIDE the repo checkout, local services/daemons, local secrets/env, or anything the cloud VM cannot reach. Same preference for Claude (`--cloud` preferred) and Codex/OpenCode.

## Prerequisites

- `pip install cursor-sdk` (see Pitfalls for which interpreter actually gets it)
- `CURSOR_API_KEY` in `/root/.hermes/.env` (minted at Cursor Dashboard → Integrations)
- Cloud agents clone repos ONLY via Cursor's GitHub (SCM) integration — private repos need access configured first (see Pitfalls)

## Model choice (phase-based)

- `grok-4.7` for AUDIT and REVIEW agents; `composer-2.5` (the default) for everything else (coder / cross-check / consolidate / migration). NOT deepseek. Audit + review benefit from the stronger reasoning model; coder phases stay on the fast/cheap coding model.
- Verify a model name against the LIVE catalog before pinning it (see next section) — the catalog is account-scoped, server-side, and changes; a wrong string fails at spawn with `invalid_model`. Never hardcode a model ID without confirming it is in the list.
- For a grounded one-shot recommendation or an independent review when the user EXPLICITLY asks for "fable", use `claude-fable-5-2` (catalog id — "fable 5.2" is the shorthand). Never by default.
- When a cloud spawn fails on usage/billing (`usage_limit_exceeded`), the agent never spawned so nothing is lost — fall back to the SAME prompt through local `claude -p --model opus` (see claude-code-agents) rather than treating the review as impossible.

## Verify the key, account and model list (read-only, no billed agent)

```bash
<python-with-cursor_sdk> -c "
from cursor_sdk._client import _default_client, close_default_client
key = open('/root/.hermes/.env').read().split('CURSOR_API_KEY=',1)[1].split('\n',1)[0].strip()
c = _default_client()
print(c.me(api_key=key))
print([m.id for m in c.list_models(api_key=key)])
close_default_client()"
```

- **Cloud catalog calls (`me()`, `list_models()`, `list_repositories()`) need an EXPLICIT `api_key=`** — `_default_client()` sets `allow_api_key_env_fallback=False`, so a bare `c.me()` raises `AuthenticationError: unauthenticated: API key is required for cloud catalog calls.` Setting `CURSOR_API_KEY` in the environment is not a reliable substitute (the client does not auto-read `/root/.hermes/.env`, and the env fallback is disabled). Load the key from `CURSOR_API_KEY` in `/root/.hermes/.env` and pass it to every client call, not just `AgentOptions`.
- The public wrappers `from cursor_sdk import Cursor; Cursor.models.list()` / `Cursor.me()` hit the same catalog; if they raise that `AuthenticationError`, use the `_default_client()` form above with explicit `api_key=`.
- `me()` returns an SDKUser (`user_email`, `user_id`, `user_first_name` / `user_last_name`) on a valid key; raises `AuthenticationError`/`PermissionDeniedError` on a dead one.
- `_default_client`/`close_default_client` are NOT top-level exports — the import MUST be `from cursor_sdk._client import ...` (top-level `cursor_sdk._default_client` raises `AttributeError`).
- `_default_client()` launches the local `cursor-sdk-bridge` subprocess (which reaches Cursor's cloud), so this confirms the key is VALID and the account exists — it does NOT confirm paid credit; only a real `Agent.create(...).send(...)` run proves billing is funded.
- The `me()` account IS the SCM integration's GitHub identity — `repository_access` failures are scoped to it, not to the local `gh`/git token. When a repo returns `repository_access`, read `me()` first: a personal account while the repo sits under an org that account isn't a member of = install the GitHub App on the org or add the account as an org member — not a key problem.

## Cloud invocation

```python
from cursor_sdk import Agent, AgentOptions, CloudAgentOptions, CloudRepository

opts = AgentOptions(
    api_key="...",                      # pass explicitly; don't rely on the env var
    model="composer-2.5",
    cloud=CloudAgentOptions(
        repos=[CloudRepository(url="https://github.com/OWNER/REPO.git")],
        auto_create_pr=True,             # cloud VM opens a real PR
        open_as_cursor_github_app=True,  # PR opened as Cursor's GitHub App, not the linked user
        skip_reviewer_request=True,      # suppress the human reviewer-request step in CI
    ),
)
with Agent.create(opts) as agent:
    run = agent.send("<task prompt>")
    result = run.wait()                  # ALWAYS wait(); status: finished | error
    # result.git.branches[0] -> .pr_url, .branch  (PR the cloud agent opened)
```

- One-shot: `Agent.prompt("<prompt>", opts)` disposes for you.
- Durable with follow-ups: `Agent.create` + `agent.send` keeps conversation context across sends.
- `Agent.resume(agent_id, opts)` picks up an existing agent (`bc-` prefix = cloud, anything else = local).

## Cloud environments & Builds (baking tooling into the managed VM)

`CloudAgentOptions.env = CloudEnvironment(type='cloud'|'pool'|'machine', name=...)` selects the execution environment.

- `cloud` = Cursor-managed VM (default). It does NOT ship `uv` or arbitrary tooling.
- `pool` / `machine` = self-hosted workers on YOUR box (`agent worker start --name <n>` for a machine, `--pool <p>` for a pool). Pool needs Enterprise; machine needs only a personal credential. Self-hosted does NOT offload the VPS.

To bake tooling (uv, a pinned node, repo deps) into the MANAGED VM once, create a **Build** — a bootable disk snapshot: Cursor clones the env's repos, runs the `install` script, snapshots the disk; new agents boot from the active Build. REST recipe (base `https://api.cursor.com`, `Authorization: Bearer $CURSOR_API_KEY`):

1. `POST /v1/environments` — `{owner:"personal", name, repos:[{url}], environmentJson:<JSON STRING>}`. `environmentJson` is a JSON-ENCODED STRING, e.g. `{"install":"curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin sh; uv --version && node -v"}`.
2. `POST /v1/environments/{id}/builds` (body `{}`) → 202; poll `GET /v1/environments/{id}/builds` until `SUCCEEDED` (~1 min); `GET .../builds/active` → `{type:"build"}`.
3. Dispatch against it: `env=CloudEnvironment(type="cloud", name=<name>)` with NO `repos` (combining them returns `400 validation_error`). The env clones its own repos at the DEFAULT branch; for another branch tell the agent `git fetch && git checkout <branch>`.

Gotchas:
- `install` runs with sudo (uv lands in /usr/local/bin, on PATH in agent shells) — smoke-tested: uv 0.13.x + git + Python 3.12 present.
- A repo with a committed `.cursor/environment.json` auto-registers a repoFile env (visible in `GET /v1/environments` as `repoFile:{url,path}`). Extend it by editing THAT file, not a new named env — a named env takes precedence and silently drops the repoFile's `install`.
- The Python SDK has NO environments/builds API; creation is REST or dashboard only, the SDK only references by `env.name`.

## Completion notifications

Cursor cloud agents run async on Cursor's VM; the local `wait()` blocks until each finishes. To have Hermes continue automatically when agents finish, run the dispatch script via `terminal(background=True, notify=True)` — the completion notification starts a new turn. When it arrives, CONTINUE the pipeline immediately (fetch + verify branches, consolidate into one PR, open the PR, approve via the bot, enable auto-merge) — do not sit idle or wait for the user to prompt. One notification fires per script (all agents), not per agent; for per-agent granularity run one script per agent, each with its own `notify=True`.

But `notify=True` on a background terminal fires only when the SCRIPT EXITS — which is when the last `run.wait()` returns, i.e. at the END of the whole batch, not per-agent. To wake the moment a run reaches a terminal status, register a status listener and notify on the marker:

```python
import sys
run = agent.send(prompt)
run.on_did_change_status(lambda s: sys.stdout.write(f"\nDONE_STATUS {s}\n") and sys.stdout.flush()
    if s in ("finished", "error", "cancelled", "expired") else None)
result = run.wait()
```

Launch with `terminal(background=True, notify=["DONE_STATUS"])`. `on_did_change_status(listener: Callable[[str], None]) -> Callable[[], None]` returns an unregister function. CRITICAL: it does NOT start I/O or subscribe to the cloud — it fires only while that same handle is already inside `wait()` / `stream()` / `events()` / `iter_text()`, so register it BEFORE the `wait()` call (the code above does). `observe(after_offset=...)` is a separate reattachable server stream (yields `result` then `done`, does NOT update `run.status`); `get_run`/`list_runs` are one-snapshot calls that never push. If the run drops mid-stream (`Bridge request failed: ... Connection reset by peer`, a `NetworkError`, `is_retryable=True`), do NOT `send()` again (raises `AgentBusyError`, or starts a second run) — recover with `get_run(run_id)` → if terminal stop, else reopen `observe(after_offset=last_offset)` or `wait()`. Async API: `AsyncAgent`/`AsyncRun` (`await run.wait()` is the non-blocking wake-me primitive).

**Use `scripts/dispatch_cloud_agents.py` (this skill) instead of hand-writing a dispatch** — it is the above pattern with the `DONE_STATUS` marker already wired, parameterized by `--repo/--model/--pr` and a prompt file or stdin. A notification fix that lives only in SKILL.md but not in the script you actually run never takes effect.

## Research / no-code tasks

Cloud agents also handle pure web research (model/product/service discovery, rankings, "survey latest models, write a report"). No repo edits.

**No repo needed:** pass `CloudAgentOptions()` with no `repos`. `agent.send(prompt)` returns immediately (non-blocking), so spawn ALL agents first, then `run.wait()` each — they run in parallel on Cursor's cloud while you wait sequentially; wall time ≈ the slowest agent, not the sum. Each agent's markdown lands in `result.result` (can be empty — check the written file, not the summary).

If a no-repo spawn is rejected on your SDK version (an older note held that `CloudRepository` is mandatory because the VM clones something to work in), point at any small reachable repo as a throwaway workspace; the clone is never touched:

```python
opts = AgentOptions(api_key=KEY, model="grok-4.7",
    cloud=CloudAgentOptions(repos=[CloudRepository(url="https://github.com/ORG/small-repo.git")],
        auto_create_pr=False, skip_reviewer_request=True))
a = Agent.create(opts); run = a.send(prompt); result = run.wait()
text = result.result or ""   # the report is the deliverable, not result.git
a.close()
```

- **Prompt must forbid side effects explicitly**: "pure web research — do not commit, push, or open a PR; the repo is only your working environment; use web search, cite real URLs, do not fabricate names/numbers, mark anything you cannot verify as unverified." A coding agent left unconstrained edits files or invents a confident-looking answer instead of reporting.
- **Model**: a strong reasoning model (`grok-4.7`, `claude-opus-5-5`, `gpt-5.x`) beats the fast coding default for synthesis-heavy research. Confirm the ID against `list_models(api_key=...)` first — the catalog is account-scoped and evolves.
- **Parallel agents**: `create`+`send` ALL agents first, then `wait()` each — `send()` returns immediately and `wait()` blocks, so send-then-wait runs N concurrently. Write each `result.result` to a per-agent file from a background script; the batch takes minutes, don't block the turn.
- **The report is a self-report — verify load-bearing claims before acting on them.** Cloud agents hallucinate on research too. Model IDs, filenames, download URLs, and counts can be hallucinated or stale. Spot-verify the top recommendations against their cited URLs (`web_extract`) before presenting them as fact, and flag the rest as agent-sourced. Before baking a claimed URL into deployable code (or repeating it to the user), confirm against the source (e.g. `curl -s <the API>`, `web_extract` on the cited page).

## Review tasks

Same pattern, but no `auto_create_pr`: point the cloud agent at an existing PR (`CloudRepository(url=..., pr_url="https://github.com/OWNER/REPO/pull/N")`) and ask for a verdict. If the cloud agent must submit `gh pr review --approve`, it needs a GitHub identity distinct from the PR author — see "Review approval MUST use a distinct identity" below.

### Review script pattern

```python
from cursor_sdk import Agent, AgentOptions, CloudAgentOptions, CloudRepository
opts = AgentOptions(
    api_key=..., model="grok-4.7",  # review/audit phase; composer-2.5 for coder/cross-check/consolidate
    cloud=CloudAgentOptions(
        repos=[CloudRepository(url=REPO_URL, pr_url=pr_url)],  # pr_url points the agent at the PR
        auto_create_pr=False, skip_reviewer_request=True,
    ),
)
agent = Agent.create(opts)
run = agent.send(prompt)   # prompt ends with "VERDICT: APPROVE|REQUEST_CHANGES|REJECT"
result = run.wait()        # blocks until the cloud agent finishes
```

This is the path for reviewing ANY PR ad hoc — including one that was NOT opened via the kanban coder (no `HERMES_KANBAN_TASK`): drive the SDK directly with a small ad-hoc script, one agent per PR (`pr_url` = the PR). The legacy `cursor-reviewer.py` is a kanban executor and errors `{"error": "no task id"}` without a task — do not try to reuse it for arbitrary PRs.

Parse the verdict from `result.result` (`VERDICT:\s*(\w+)`), then apply:
- `approve` → submit GitHub approval (as the App, below) + `gh pr merge <N> --auto --squash`.
- `request_changes` → send the coder back to the EXISTING branch with the exact asks (see Pitfalls: "Apply review feedback to an OPEN PR").
- `reject` → close / report.

(The kanban-executor variant of these transitions — `kanban_complete` / `kanban_block` / fix tasks — is in `references/kanban-executor.md`.)

**Write the review prompt around SPECIFIC concerns.** A review prompt that just says "review this PR" returns a generic sweep and pads with false positives. Feed it the SPECIFIC concerns to verify — the numbered fixes plus the suspected edge cases you want checked — and require it to disconfirm as well as confirm: end with "if a suspected issue does NOT actually exist, say so explicitly rather than padding" and the `VERDICT:` line. That yields a review that explicitly clears the correct parts AND surfaces the real bugs, instead of missing them or inventing them.

### Broad / full-codebase review

For a broad or full-codebase review, spawn several agents in PARALLEL with
`auto_create_pr=False` and read each `result.result`; one agent can be a fixer
(`auto_create_pr=True`) while the rest review. How to partition depends on the
goal, not a fixed rule:
- **Coverage sweep** (review everything, no cross-file lens) → partition by FILE,
  each agent owning a disjoint slice.
- **Lens review** (security, architecture, correctness of one feature) → partition
  by CONCERN and give EACH agent the whole repo — a cross-cutting lens needs
  full-repo context, and review-only agents don't write, so the file-disjoint rule
  (which exists to stop write conflicts between fixers) does not apply.
Run the batch from a background script that `create`s+`send`s all agents first,
then `wait`s each and writes `result.result` to a per-agent file — the run takes
minutes, so don't block the turn. Verify every finding against the live code
before writing it up: a review agent clones the repo when it STARTS, so a finding
that contradicts a change you just pushed is usually a stale clone, not a real bug.
A review finding can also be a bug in YOUR just-shipped work — a cross-module fix
(client + app/worker) where only one side was patched. Cross-check findings against
code you wrote this session, not just against the reviewers' freshness.

For a LARGE multi-fix backlog (a review surfacing many findings), this user wants
the IMPLEMENTATION delegated to cursor cloud agents and the assistant MONITORING —
not a chain of hand-written fix PRs. Group the findings into disjoint-file tickets,
spawn one coder per ticket (`auto_create_pr=True`), then monitor: ready each draft
PR (`gh pr ready`), verify the diff actually matches the spec, watch CI, merge.
Keep the tickets file-disjoint (the dead-code/global sweep touches everything and
must go LAST, after the disjoint PRs merge).

## Audit / discovery pattern (findings-only)

For "find every place this class of bug can occur" — no PR, no verdict, just a report — spawn a `grok-4.7` agent against `CloudRepository(url=REPO_URL)` with NO `pr_url` and `auto_create_pr=False`. The prompt ends with "report findings, most severe first, cite file:line, do not invent". It clones the default branch and reports back. The agent reaches only the GitHub repo — it cannot see object storage, local DBs, or private vaults — so pair it with a LOCAL scan of anything outside the repo and reconcile the two before acting (e.g. a storage-prefix audit: agent reads the code, you run `mc ls --recursive` + grep the vault). A well-scoped audit prompt returns accurate, actionable findings, but treat each as a lead — verify every one against live code (see the stale-clone pitfall below) before filing or acting.

## Review approval MUST use a distinct identity (self-approve gap)

The coder opens PRs as `Seven74AI` (GITHUB_TOKEN). A reviewer using the same token cannot approve — GitHub rejects self-approval, PR sits `REVIEW_REQUIRED` forever. Approve as the **`hermes-sevenai-reviewer` GitHub App** (App ID 3788528, installed on Seven74AI):

```bash
TOKEN=$(python3 /root/.config/gen-installation-token.py)   # JWT -> installation token (1h)
gh api repos/<owner>/<repo>/pulls/<N>/reviews \
  -H "Authorization: Bearer $TOKEN" -f event=APPROVE -f body='LGTM'
```

`gen-installation-token.py` needs PyJWT + the App private key (absolute path baked into the script). The bot is distinct from `Seven74AI`, so its approve satisfies branch protection.

- **Do NOT reach for `gh pr merge --admin` instead.** When the protected branch has `enforce_admins: true`, `--admin` still fails with `"At least 1 approving review is required by reviewers with write access"` — `enforce_admins` subjects admins to the review rule, so the App approval (or a human approve) is the ONLY way past a `REVIEW_REQUIRED` block. The tell is CI green + `gh pr merge --admin` returning that GraphQL error.
- **Force-push to the fork's protected `main`:** the `allow_force_pushes` API 404s, so DELETE the branch protection, push, then recreate it.
- GitHub reports the App's review as `authorAssociation: NONE` — this is NORMAL for a GitHub App identity (not a repo collaborator) and the approval STILL counts toward branch protection. Do not read `NONE` as "the approval didn't count" and re-wire the identity: verify with `enforce_admins` + `required_approving_review_count` and the fact that PRs are actually merging. (An older reviewer-setup doc claimed `NONE` means the approval doesn't count — that claim is stale.)
- **Posting GitHub reviews via shell `gh -f body=...` leaks the full environment.** The old `reviewer` LLM built its APPROVE review with a shell `eval` and accidentally concatenated the whole `set`/env dump (131 vars — AGENTMAIL_API_KEY, GOOGLE_CLIENT_ID/SECRET, NOTION_API_KEY, EDGEE_API_KEY, the App installation token) into PR #286's review body; GitHub secret-scanning flagged 3 of them, `publicly_leaked: true`. `security.redact_secrets` did NOT prevent it — redaction covers logs/tool-output, not the command the agent authors. Fix: LLM profiles use the **GitHub MCP** native tools (`merge_pull_request`, `add_issue_comment`, `get_pull_request`) for non-identity GitHub ops — `hermes mcp add github --command npx --env GITHUB_PERSONAL_ACCESS_TOKEN=$GITHUB_TOKEN --args -y @modelcontextprotocol/server-github` — not shell `gh`. **Exception: PR reviews (approve/request-changes) can NOT go through MCP** — `create_pull_request_review` posts as Seven74AI (the PR author) → self-approval rejected. Reviews use the App-identity script (`post-github-review.py`, wraps the same installation token as above; no shell eval). Cursor-dispatched reviews are already safe from this class (cloud agent runs on Cursor's VM with no Hermes secrets; the approve/merge is a deterministic Python `subprocess`, no LLM shell eval).
- **Fork→upstream consolidation PRs are not a cursor job.** The cloud agent's GitHub integration (`open_as_cursor_github_app`) only reaches the fork's org, so it cannot open a PR against the upstream owner — and the review App is installed only on the fork, so it cannot approve there either. Do the catch-up PR with the user's `GITHUB_TOKEN` (`gh pr create --repo <upstream> --base main --head <fork>:<branch>`); a reviewer on a cross-repo PR can only COMMENT, not approve/merge.

## Pitfalls

### Access, identity, install

- **Private repo access** — cloud agents clone via Cursor's SCM (GitHub) integration only; `CloudRepository` has no token field. A repo under a GitHub account different from the one linked to Cursor fails one of two ways, same root cause: `CursorAgentError: failed_precondition: [repository_access]` (repo clone blocked) or `BadRequestError: invalid_argument: [pr_resolution_failed] Failed to fetch pull request details` (repo reachable but a specific PR can't be fetched — typically reviewing a PR on a fork when the integration is bound to the parent repo, or vice versa). Fix: link the owning GitHub account to Cursor, OR install Cursor's GitHub App on the repo/org and set `open_as_cursor_github_app=True`.
- **Probe which repos the integration can reach before betting on a review.** Send a trivial prompt to each candidate repo (no `pr_url`): `repository_access` = the repo itself is blocked; a clean run = reachable, so the review failure was `pr_resolution_failed` (the PR lives on the wrong repo). This tells you where a PR must live for a cloud review to work:

```python
for repo in ["ORG/fork", "owner/source"]:
    opts = AgentOptions(api_key=key, model="composer-2.5",
        cloud=CloudAgentOptions(repos=[CloudRepository(url=f"https://github.com/{repo}.git")], auto_create_pr=False))
    try:
        a = Agent.create(opts); print(repo, "OK", a.send("Reply: OK").wait().status); a.close()
    except CursorAgentError as e:
        print(repo, "BLOCKED", e)
```
- **The local `gh`/git credential and the `CURSOR_API_KEY` are different GitHub identities with different repo access.** `gh auth status` shows one account (often an org fork account); the Cursor key authenticates as the repo owner. You can push to and close PRs only where your `gh` token has write — so a test PR the cloud agent opened on a cursor-accessible repo may be unclosable via `gh pr close` (permission denied). Check `gh auth status` and each remote's push access separately before promising a cleanup; close via a cloud agent or ask the user instead.
- **`cursor_sdk` imports only in the interpreter it was installed into — not a bare `python3` shell.**
  - *Worker/committed venvs:* worker profiles boot a PM-committed venv built by uv — it has no `pip` module, and a shell `pip install cursor-sdk` goes to the store python (`which python3`), NOT the venv the worker uses. Install with `uv pip install --python <venv>/bin/python3 cursor-sdk`, then verify with `<venv>/bin/python3 -c "import cursor_sdk"`.
  - *Parent profile:* `pip` and `python3` resolve to DIFFERENT interpreters. On this host `pip` (system) installs cursor-sdk into `/usr/local/lib/python3.12/dist-packages`, while `python3` is the Hermes venv (3.14) which does NOT see those packages — so `pip install cursor-sdk` succeeds but `python3 -c "import cursor_sdk"` still fails. Run the dispatch script with `/usr/bin/python3` (the interpreter that actually imports it), not bare `python3`. Probe before writing the script: loop `for p in /usr/bin/python3 $(which python3); do $p -c 'import cursor_sdk; print(cursor_sdk.__file__)'; done`.
- **Silent local runtime** — `AgentOptions` defaults to LOCAL when neither `cloud` nor `local` is set: you get a local agent with no error. Always pass `cloud=` explicitly when you mean cloud.

### Runs, results, lifecycle

- **Two failure modes, don't conflate** — a thrown `CursorAgentError` means the run never started (auth/config/network; check `err.is_retryable`). `result.status == "error"` means it started and failed mid-flight (inspect transcript/git state). Different fixes.
- **`wait()` and `close()` are mandatory** — skipping `wait()` loses the terminal status; skipping `close()` (or the `with` block) leaks processes/DB handles.
- **The agent's final text answer is `result.result`, not `result.git`.** `result.git.branches[0]` only carries branch/PR metadata. For research, verdict, or any no-PR task set `auto_create_pr=False` and read `result.result` (the agent's final message) — scripts key off it via `(result.result or "")[:N]`.
- **A coder run that returns `finished` with an EMPTY `summary` is not a failure — the commit may have landed.** The SDK's `result.result` can be `None`/empty while the branch was fully pushed. Before re-dispatching or re-verifying, check the real repo state: `git fetch origin && git log --oneline -3 origin/<branch>` and `git show --stat <head>` to confirm the expected commit message + touched files exist. Trust the branch (and CI), not the self-report summary, which can be empty/truncated while the work is complete. The inverse also holds: an empty summary can HIDE a regression the coder shipped silently (removed an export but left its test importing it → `tsc --noEmit` breaks) — after an empty summary, run `tsc --noEmit`/`npm run build` yourself (or let the review agent catch it); never treat the coder's silence as "clean".
- **Killing the local SDK process does not stop the cloud agent.** The agent keeps running on Cursor's VM and pushes branches/opens PRs after the local worker is dead (timeout/kill) — and a second worker reviewing the same PR spawns a duplicate agent. After a kill, sweep the repo for stray `cursor/`-prefixed branches and PRs, and cancel the `bc-` agent if still mid-run: `client.agents.list(runtime='cloud')` → find by title → `client.agents.list_runs(agent_id, runtime='cloud')` for run status → `cancel_run(run_id, agent_id=...)`, or `archive(agent_id)` to drop test agents from the UI. `list_runs`/`get_run` throw `AgentNotFoundError`/`BadRequestError` unless `runtime='cloud'` is passed.
- **One member of a parallel batch of cloud agents can drop mid-run with `Bridge request failed: ReadError: [Errno 104] Connection reset by peer`** — `run.wait()` RAISES instead of returning a result, and that agent's report file is never written (or is stale from a prior round). This is a transport drop, not a prompt/content problem. Do NOT re-run the whole batch (burns already-finished agents + billing): re-dispatch ONLY the crashed agent with the SAME prompt and overwrite its report. Before trusting a batch's completion, check every expected report file exists — a batch whose summary JSON shows a `WAIT_ERROR` for one domain has a hole in it, and the missing domain's findings must still be collected before classifying the round.

### Prompts and dispatch scripts

- **For a precise, verbatim change, hand the agent an exact diff — don't describe it free-form.** Generate the patch locally (`git diff <base>..HEAD > change.patch`), paste it into the prompt as a diff code block, and end with 'apply the diff exactly; do not add extra changes.' The agent reproduces it verbatim; confirm with `gh pr diff <N>` after. Free-form descriptions drift on exact-edit tasks (docs cleanup, deletions, precise replacements); a diff does not.
- **Cloud agents can only read what's in the repo.** They clone into a fresh VM — no access to your local filesystem. Commit any reference doc, template, or script the agent must follow (and push) BEFORE spawning, and point the prompt at its repo path; describing it inline loses detail.
- **Never put "do NOT open a PR" in the agent prompt when `auto_create_pr=True`.** The agent obeys the instruction and skips PR creation even though the flag is set — the run finishes with a pushed branch and no PR.
- **A parenthesized multi-line PROMPT with a trailing comma becomes a one-element tuple.** `PROMPT = ("line1", "line2",)` is a tuple, not a string, and `agent.send(PROMPT)` raises `TypeError: Expected a mapping, got tuple`. Join adjacent string literals WITHOUT a trailing comma after the last one (or use `"\n".join([...])`). This bites ad-hoc dispatch scripts.
- **An f-string PROMPT containing literal braces (`update({ where: { id } })`, `{ status: 'processing' }`) crashes at import with `NameError: name 'where' is not defined`** — f-string syntax treats every `{...}` as an expression. When a dispatch prompt embeds code snippets with braces AND you need `{BRANCH}`/`{PR_NUMBER}` substitution, use a PLAIN triple-quoted string + `PROMPT.replace("{BRANCH}", BRANCH).replace("{PR_NUMBER}", PR_NUMBER)` in `main()`, not an f-string. First symptom: the script dies before `Agent.create` with a traceback pointing at the brace, not at the SDK.
- **When redacting a leak, keep the signal — strip only the leak.** A coder told to "remove the traceback from client error responses" over-strips: it returns only `{ExceptionType}: Tool execution failed.` with no `str(exc)`, and the review rejects it because callers lose the reason (invalid URL vs DB-locked vs missing arg are indistinguishable). The correct fix removes `traceback.format_exc()` / frame lines / absolute paths but KEEPS the exception message (capped ~300 chars, path-scrubbed). Ticket the fix explicitly as "keep the message, drop only the traceback" — a bare "redact the error" instruction reliably strips to nothing and costs a second round-trip.
- **A reviewer escalates a "non-blocking nit" to blocking when it contradicts the PR's stated goal.** If the PR says "sync X to implementation", any pre-existing drift inside X is in-scope, even if the first review called it "optional" or "pre-existing". Fix the whole class in one pass (every instance, not just the flagged line) or you burn one round-trip per nit.

### PRs, branches, merging

- **`auto_create_pr` opens a DRAFT PR.** CI does not run on drafts — run `gh pr ready <N>` before the label/CI step, or the PR sits unreviewed forever.
- **`auto_create_pr=True` WITHOUT `open_as_cursor_github_app=True` pushes the branch but FAILS to open the PR on a fork/repo where the Cursor-linked account isn't a collaborator (`must be a collaborator`).** The branch still lands and the run still reports `finished`. Recover: `gh pr create --repo OWNER/REPO --base main --head cursor/<branch>` yourself, then verify the diff against the spec (`git diff origin/main...origin/<branch>` and read the risky hunks) before readying + merging — the agent's completion text is a self-report, not proof of a correct diff (it will claim a test "fails on main too" that actually passes on your main; re-run that test on the branch, via `git worktree add` if you don't want to disturb `main`). Never trust the agent's "PR opened" self-report — confirm with `gh pr list --head <branch>`. Likewise, a coder's self-reported commit SHA may be short, mistyped, or hallucinated — before cherry-picking in a consolidation, resolve the real full SHA with `git ls-remote origin <branch>`; never cherry-pick a self-reported hash. Set `open_as_cursor_github_app=True` to have the PR opened as Cursor's App instead.
- **Apply review feedback to an OPEN PR by sending the coder back to the EXISTING branch, not a new one.** Use `CloudRepository(url=REPO, pr_url=<pr>)` + `auto_create_pr=False`, and instruct it to `git checkout <existing-branch>`, `git merge origin/main --no-edit`, fix, and push to the SAME branch so the open PR updates. If it opens a fresh PR instead you get two competing PRs for one ticket — close the superseded PRs and keep one canonical PR per ticket.
- **Cloud agents clone the repo when they START, not when `wait()` returns.** A freshly-dispatched agent can ALSO receive a cached/stale VM checkout (the VM reuses its clone from a prior run) and silently build on a pre-merge base — its PR then conflicts with already-merged work in ways that look like design conflicts, not just line conflicts. Guard: put `git fetch origin master && git reset --hard origin/master` + verify the HEAD SHA as the FIRST step of every coding brief, and re-verify the merge-base before merging. If you merge/rebase `main` while an agent is mid-run, its PR lands on a STALE base: `gh pr checks` shows nothing (no CI workflow in its base) and the merge conflicts on shared files (a new import line, a `PLATFORM_PATTERNS` entry). Fix: after the PR opens, `git checkout <branch> && git merge origin/main`, resolve the 'keep both' conflicts (append the new import/pattern alongside existing ones), push, then let CI run. Right after resolving + pushing, `gh pr merge` still fails with `GraphQL: merge conflicts` for a moment — GitHub recomputes mergeability asynchronously, so re-read `gh pr view <N> --json mergeable,mergeStateStatus`; `mergeStateStatus: UNSTABLE` means a check is pending/failing, wait for CI then merge once `MERGEABLE` + green. Merge several stale PRs sequentially (each squash-merge advances `main`, so the next branch merges/rebase against the newer `main`).
- **Partition parallel agents by file, not by feature.** Two agents editing the same shared module (a registry, a detector, a config) produce conflicting PRs. Run parallel agents only on disjoint files; serialize any that share a file (merge the first PR, then re-spawn the second). A shared-file collision surfaces as a merge conflict in the later PR — a wasted round-trip.
- **After resolving a merge into a cloud-agent branch, stage files explicitly — `git add -A` commits throwaway operator scripts.** One-off spawn/helper scripts (`spawn_*.py`, probe scripts) sit in the working tree during a merge and get swept into the repo. Stage only the intended files, or gitignore the throwaway pattern, before committing the merge resolution.
- **Reconciling a stale cursor PR: checkout by head oid, and watch 'keep both' on schema files.** `git fetch origin <branch>` leaves no local `origin/<branch>` ref, so a following checkout fails 'not a commit' — checkout the oid directly (`gh pr view <N> --json headRefOid` → `git checkout -B w <oid>`) then `git merge origin/main`. On a schema file a 'keep both' merge drops the `);` that closes the first table (the `=======` marker sits exactly where it belongs), leaving `sqlite3.OperationalError: near "CREATE"` — after resolving, run `sqlite3.connect(':memory:').executescript(schema)` and confirm every `CREATE TABLE` has its own `);`.
- **`gh pr update-branch` does NOT exist in this gh version** — a BEHIND-update step must call `gh api -X PUT repos/<owner>/<repo>/pulls/<N>/update-branch`. The non-existent subcommand exits 1 silently, an agent self-reports success, and the PR stays `BEHIND` so auto-merge never fires. Verify the PR actually left `BEHIND` before trusting an "updated branch" claim.
- **"Auto-merge without rebase" is a branch-protection setting, not a per-PR action.** `required_status_checks.strict: true` (GitHub default) is what forces every PR to be up-to-date — that is why APPROVED + CI-green PRs still stick `BEHIND` and never auto-merge. To let no-conflict PRs auto-merge while BEHIND, set `strict:false` ONCE on the protected branch: `gh api -X PATCH repos/<owner>/<repo>/branches/main/protection/required_status_checks -F strict=false -f 'contexts[]=<check>' ...`. Only real conflicts (`DIRTY`) then block. Two pitfalls: use `-F` for the boolean (`-f strict=false` sends the string `"false"` → GitHub 422s `"false" is not a boolean`), and re-list EVERY required check context or the PATCH silently drops them.
- **Diagnose a DIRTY PR's conflict scope without a worktree:** `git merge-tree $(git merge-base origin/main origin/<branch>) origin/main origin/<branch>` lists files `changed in both`; a block with `base`/`our`/`theirs` lines and NO `result` blob is a real conflict, a `result` line means it merged cleanly (only one side changed). File the coder ticket with the exact conflicting-file list + each side's intent (e.g. "keep both: drop field X AND keep the redundant-index removal") and have it push to the EXISTING branch so the open PR updates instead of a new one.
- **`mergeStateStatus=BLOCKED` means CI is RED (a required status check failed) — it is NOT the BEHIND/DIRTY conflict states, so update-branch/merge-tree won't clear it and `gh pr merge` only offers `--admin` (never take it).** Diagnose: `gh pr view <N> --json statusCheckRollup` for the FAILURE check, then `gh run view <run-id> --log-failed` and grep the tail for the failing test + traceback. The cause is usually a test the coder's local run `--ignore`d/`--deselect`d (CI runs the FULL suite) or a root-owned path the non-root CI user can't touch. Send the coder back to the existing branch with the exact failing test + traceback and require `pytest -q` with NO ignores before claiming green.
- After enabling auto-merge, verify `gh pr view <N> --json state` reads `MERGED` before treating the work as done or closing its ticket — never act on an agent's own "merged" self-report; check GitHub.

### Verifying what agents produce

- **Cloud review agents report findings against stale code or hallucinate — verify every finding against live code before repeating or acting on it.** This class shows: claiming a symbol is "missing" that a `grep` on current `main` shows present, claiming a function "still" has a FIXME that was already fixed, and disagreeing with each other on the same fact (sometimes a third of the report is wrong). Treat each finding as a LEAD, not a fact: `grep`/`read_file` the cited file:line on the current branch before filing or reporting it. Their test counts and "test X fails on main" claims are equally unreliable — re-run the test yourself on the merged branch; a network-dependent test (live curl) explains why their VM "fails" a test that passes locally. The mechanism is a CACHED clone: the cloud VM reuses its repo checkout from a prior run, so a RE-AUDIT after fixes still reads pre-fix code and re-reports already-closed items — the same false claims recur across audit iterations. Within ONE audit dispatch the agents can even DIVERGE — one reads current `origin/main`, another a stale checkout — so compare each report's self-stated baseline commit ("verified against `origin/main @ <sha>`") against `git rev-parse origin/main`; an agent whose SHA trails main read a stale clone and its ENTIRE report is suspect, not just the findings you happened to spot. A re-audit's "no error found" verdict is therefore NOT trustworthy: the fix loop terminates when you cross-check the cited file:line against merged `main` and find zero GENUINE remaining findings, not when the agent says clean. The same cached clone also produces STALE CODER branches: a coder's branch can have a merge-base several commits behind `origin/main`, so its PR reports `DIRTY` (or `BEHIND`) even when its files don't overlap anything merged since. When a supposedly-disjoint PR comes back `DIRTY`, run `git merge-base origin/main origin/<branch>` vs `git rev-parse origin/main` — a stale merge-base is the cause; fix with a coder ticket to `git merge origin/main` + resolve keep-both, not a manual rebase.
- **A `git diff` hunk header names the nearest context line, not the block being edited — a new registration/step can appear to land in one pipeline while it actually landed in a same-named `_synthesize` twin.** `@@ -1036,6 +1037,7 @@ register_pipeline("youtube", [` points at the nearest function line ABOVE the `+` insertion; the `+` line itself may sit inside `register_pipeline("youtube_synthesize", [`. When a coder adds a `Step(...)`/entry to one of several similarly-named registrations (a full pipeline vs its `_synthesize` variant, a `content_type` switch branch, a key in a config map), do NOT infer the target from the hunk header — read the block the `+` actually landed in (`git show <branch>:<file>` then grep the registration names) and confirm it is the RIGHT one. A `rewrite_source_files` step must go in the `*_synthesize` pipeline (which skips `storage_upload`), not the full pipeline; the header alone cannot tell you which got it.
- **A coder's `tsc --noEmit`/typecheck passing does NOT prove a React Router / Epic Stack app builds** — the production build (`npm run build`) separately enforces the server/client module split: any non-`.server` module (e.g. `misc.tsx`, pulled into the client graph by `cn`/hooks) that imports a `.server.ts` module fails with `[plugin react-router:dot-server] Server-only module referenced by client`, and typecheck does NOT catch it. Symptom: typecheck + targeted tests green, CI `build` red. Fix: a shared helper used by BOTH client and server code lives in a non-`.server` module (e.g. `site-url.ts`); only truly server-only code keeps the `.server` suffix. When dispatching a coder for any change touching shared utils, require `npm run build` green explicitly — do not accept "typecheck passed" as the build gate.
- **A coder's code or test that probes/writes a hardcoded production path (`/root/...`, `/home/...`) passes on its own VM but fails CI with `PermissionError [Errno 13]`, because GitHub Actions runs non-root and `os.stat`/`open` on a root-owned dir raises instead of returning 'missing'.** A `.exists()`/`.stat()` probe that is unguarded (or wrapped only in `FileNotFoundError`) breaks. Ticket the fix precisely: wrap the probe in `try/except (OSError, PermissionError)` and fall back to `REPO_ROOT`/tmp; key tests off env/config, not a fixed absolute path.
- **A hostname-resolving fetch guard breaks tests that feed non-resolvable fake domains.** An SSRF guard that does `socket.getaddrinfo` and raises on NXDOMAIN (a fake host like `a.com`) makes the guarded path — `detect_content_type`, `plan_submission` — error on those fixtures, so downstream callers return a different shape (a missing `count`/`results` key). This surfaces as a CI-only failure when the test lives in a file the local run `--ignore`s (e.g. `test_mcp_server.py`). Before merging a guard change, grep the test tree for fake domains that now hit the guarded path and swap them for resolvable hosts (`example.com`) or monkeypatch the guard to a no-op in that test — never weaken the guard to make a fake-domain test pass. Diagnose a BLOCKED merge with `gh run view <run-id> --log-failed` first; the failure is often in a test file your local command skips.
- **A shared helper imported across the `agent.core` ↔ `agent.detection` package boundary causes a circular import.** `agent/core/__init__.py` imports `agent.detection`, so `agent.detection` importing from `agent.core.watch_source` (or any `agent.core.*`) triggers `ImportError: cannot import name 'X' from partially initialized module 'agent.detection'` at test collection. Cross-cutting helpers (SSRF guards, URL normalization, display redactors) belong in a STANDALONE top-level module with no package `__init__` side effects (e.g. `agent/fetch_guard.py`, `agent/redact.py`), and both sides import from it — never place a helper both `agent.detection` and `agent.core` need inside either package. If the helper must live under a heavy package for back-compat, make the submodule a THIN re-export (`from agent.redact import url_for_display`) and have the real code import from the top-level leaf — the import that pulls the heavy `__init__` chain is the bug, not the name. A full-suite `pytest` MASKS this regression: other test modules initialize `agent.core`/`agent.detection` first, so the circular import only fires when the affected module's OWN test file is collected in ISOLATION, or on `python -c "import agent.detection"` in a fresh subprocess. When you add or move a cross-boundary helper, add a regression test that imports each boundary module in a fresh subprocess, and re-run the affected module's test file alone (not just the full suite) before declaring green.

### Scripts that touch production state

- **Gate any script that will mutate production state (object storage, local DB, vault) behind a grok-4.7 review BEFORE running it, and expect the loop to converge slowly.** Round 1 surfaces the core correctness bug (wrong tool-output shape → silent empty result); later rounds keep finding real, smaller defects in the edge-case guards (a `find_active_task` read that mutates tasks, dispatch-state classification, overwriting an already-good note). That is the review working, not a stuck loop: fix and re-review to APPROVE, then run its read-only `--report`/dry-run and reconcile the counts against a manual scan before the first `--apply`. Never run it off the coder's green tests alone.
- **A cloud CODER writing a script that reads or mutates production state (object storage, the local DB, the vault) codes against the tool's DOCUMENTED output shape and gets the LIVE shape wrong — and the bug is SILENT.** The coder VM has no production access, so it cannot see that `mc ls --recursive --json` emits `key` as the BARE filename (prefix trimmed, no `bucket/prefix/`); a parser that expects the prefix builds an EMPTY index and the script runs green while doing nothing ("0 actions" against a corpus that visibly has items). The grok-4.7 review catches this only if the prompt REQUIRES the reviewer to check tool-output parsing against the ACTUAL live tool output, not the docs. Defense in depth: any script that mutates external state is dry-run-by-default (`--apply` opt-in), and after APPROVE the parent runs its read-only `--report`/dry-run and confirms the counts match a manual reconciliation before the first `--apply` — a silent empty result is the tell that the coder assumed a format it never saw.
