---
name: agent-dispatch
provenance: agent-created
description: "Route coding/review/research to the right sub-agent (cursor/claude/codex/opencode) and never miss a needs-input signal. Use when dispatching sub-agents from a loop."
version: 1.1.0
author: Hermes Agent
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [delegation, dispatch, router, sub-agents, notifications, needs-input, cursor, claude, codex, opencode]
    category: autonomous-ai-agents
    related_skills: [cursor, claude-code-agents, claude-code, codex, opencode, implement-loop, audit-fix-loop, ship-pr, resolving-merge-conflicts]
---

# Agent Dispatch (L1 router)

## Purpose

The single entry point for dispatching a coding, review, audit or research sub-agent from any loop. It owns the decisions that every backend shares:
- which backend to use,
- which model to use for each phase,
- the rules every parent follows,
- how the parent hears "done" and "I need input".

It deliberately does NOT hold backend mechanics. Those live one layer down:

| Layer | Skills | Holds |
|---|---|---|
| **L1** (this skill) | `agent-dispatch` | Backend choice, per-phase model table, parent rules, notification contract, `references/consolidation.md` |
| **L2** (mechanics) | `cursor`, `claude-code-agents`, `codex`, `opencode` | How to spawn, scope tools, parse results, backend pitfalls |
| **L3** (bundled manuals, never edit) | `claude-code`, `codex`, `opencode` | Upstream CLI reference |

Loops that call this router:
- PRD/issues → `implement-loop`.
- Existing repo → `audit-fix-loop`.
- Merging the result → `ship-pr`, which owns distinct-identity approval and auto-merge.

## Backend choice

| Backend | Use when | Route to |
|---|---|---|
| **Cursor cloud** (default) | Any repo-scoped coding, review, audit or research. It offloads the VPS, gives each agent an isolated VM, and the `cursor_sdk` gives a programmatic done signal. | `cursor` |
| **Claude Code, local** (`claude -p` / Agent SDK) | (a) The task needs **VPS-only access**: files outside the repo checkout, local services or daemons, local secrets or env. (b) **Cursor quota is exhausted** (`usage_limit_exceeded` / on-demand limit). (c) A step needs a real blocking ask; see the notification table. | `claude-code-agents` |
| **Codex CLI** | Not used in loops. Use it only on explicit request. If you do, use `codex app-server` for anything that might need a decision. | `codex` |
| **OpenCode** | Not used in loops. Use it only on explicit request, via `opencode serve` for anything that might need a decision. | `opencode` |

Notes:
- Claude `--cloud` is interactive-only. It cannot be combined with `-p`, and it has no programmatic completion or question signal, so it is **not orchestratable** from a loop. Local `-p` is the Claude loop path.
- Record the choice as `DISPATCH_BACKEND=cursor|claude` for the run. A repo skill that pins a backend or model (e.g. `music-library` pins `--model sonnet`) overrides this table for that repo.

## Per-phase model table (backend × phase)

| Phase | Cursor cloud | Claude Code (`--effort`) | Notes |
|---|---|---|---|
| **Coding** (coder, fix coder) | `composer-2.5` | `sonnet` / `claude-sonnet-5-5` (`medium`) | Tickets are already precise |
| **Planning** | `grok-4.7` | `opus` / `claude-opus-5-5` (`high`) | Design reasoning; must surface undecided design decisions |
| **Review** | `grok-4.7` | `opus` / `claude-opus-5-5` (`high`) | Highest-signal gate. Its REQUEST_CHANGES are worth acting on |
| **Audit**, full sweep | `grok-4.7` | `opus` (`high`) | Recall matters most |
| **Audit**, delta (round 2+) | `grok-4.7` | `sonnet` (`high`) | Small diff. Claude drops to sonnet; no Cursor downgrade is documented |
| **Cross-check** | `composer-2.5` | `sonnet` (`medium`) | Needs guard-logic reasoning. Not haiku: literal-grep cross-checks give false positives |
| **Consolidate** | `composer-2.5` (script first) | `sonnet` (`medium`), only on conflict | Mostly deterministic |
| **Research** | `grok-4.7`, no repo | `opus`, `WebSearch,WebFetch` | Demand a URL per claim; spot-check cited URLs |
| Convergence / plateau diagnosis, migration review | `grok-4.7` | `opus` (`high`) | |

Rules:
- **Fable never by default.** `claude-fable-5-2` costs about 2× opus. Use it only when the user EXPLICITLY asks for it on one specific high-stakes decision. An explicit request overrides the default; nothing else does.
- **Avoid `claude-opus-4-8`.** It is pricier than opus-5-5 on every line.
- **Haiku only for mechanical summary or dedupe,** with prompts under 100k tokens.
- **Never dispatch a bare, unpinned model.**
- **Verify the model string against the live catalog before pinning.**
  - Cursor: `list_models(api_key=...)`. The env fallback is disabled, so pass `api_key=` explicitly. A wrong string fails at spawn with `invalid_model`.
  - Claude: versioned IDs need the `claude-` prefix (`claude-opus-5-5`, not `opus-5-5`). List them with `grep -oE '"claude-[a-z0-9-]+"' ~/.claude.json`.
- **Known discrepancy:** `scripts/cursor-reviewer.py` defaults the reviewer to `composer-2.5`, and `CURSOR_MODEL` is unset everywhere. This table says `grok-4.7`. Until the script default is fixed, pass the model explicitly.
- **Cursor quota fallback:** on `usage_limit_exceeded`, nothing spawned. Re-dispatch the same prompt on Claude with the matching row.

## Parent rules (every loop, every backend)

1. **Pull latest first, without destroying local work.**
   - **Isolated cloud sandbox** (Cursor VM): its clone is cached and may be stale, so the brief must say `git fetch origin && git reset --hard origin/main`, and the agent must state the HEAD SHA it worked on, on line one. Discard any report whose SHA ≠ current `origin/main`.
   - **Local** (`claude -p`, codex, opencode): the agent runs in a real tree. First run `git status --short` and confirm there is no uncommitted or unmerged work. Then `git fetch origin <base> && git merge origin/<base>` (or rebase). **Never `reset --hard` locally.**
2. **Never self-code.** The parent plans, classifies, briefs, verifies and merges. Feature work, fixes and reviews are always dispatched, one agent per slice or issue. The only exception is a trivial, already-diagnosed one-line pin (a version pin or a typo), which the parent may hand-edit.
3. **Verify every self-report.** A sub-agent's summary is a claim. Before accepting `done`:
   - **Delegation really happened.** Cursor: a `bc-` agent id. Claude: a `session_id` plus the child process. A long chain of the worker's own model calls means it did the work itself.
   - **Resolve the branch SHA yourself** with `git ls-remote origin <branch>`, never from the report.
   - **The PR exists and the diff matches the scope:** `gh pr view <branch>`, `gh pr diff <n>`.
   - **Re-run the tests yourself** in a clean worktree and env that has only the declared deps.
   - **Classify `done`** with contract point 5 below (denials, `NEEDS_INPUT`, empty output).
   - **An empty summary is not a failure.** Check the branch and PR state before re-dispatching.
4. **Isolation.** Use a fresh agent or session per slice (Claude: `--no-session-persistence`, and no resuming a per-role session across slices). Give parallel local agents separate worktrees. Run slices that touch the same files sequentially.
5. **Capture output to a file, not `| tail`.** Write it outside the repo (in `/tmp` or the scratch dir), because a file in the workdir fails clean-tree gates.
6. **A bare `terminal(background=True, notify=True)` dispatch is not a watcher.** It fires only at process exit, so a sub-agent that stops on `NEEDS_INPUT` looks like a clean finish, and the exit notice may not arrive as its own turn. Outside a loop that already has a queue, stream the output and print a distinct `NEEDS_INPUT` versus `done` marker, or poll the process. Do not treat exit-notify alone as the wake-up.
7. **Pre-stage approval-gated operations before dispatch.** A child `claude -p` or Cursor cloud agent that needs `git clone`, `git push`, `rm -rf`, a destructive reset, or a permission prompt stops on `NEEDS_INPUT` and cannot approve itself. Clone the repo in the parent and hand over the local path, run the destructive command yourself, or scope the child's tools so it never asks.

## Brief contract (put this in every brief)

End every planner, coder, reviewer and auditor brief with:

> When you finish, your final line must be exactly one of:
> - the role's result line (reviewers: `VERDICT: APPROVE|REQUEST_CHANGES|REJECT`; coders: `PUSHED: <branch> <sha>`), or
> - `NEEDS_INPUT: {"question": "...", "options": ["...", "..."]}`, after which you stop **without guessing**.

This final line is the **only** needs-input channel for Cursor cloud. On the other backends it is a backstop for the native mechanisms.

## The orchestrator notification contract

1. **One event type, one queue.** Every provider adapter emits `Event{agent_id, kind ∈ started|needs_input|progress|done, payload, reply?}` into one `asyncio.Queue`. The orchestrator only ever reads that queue, never a single agent.
2. **Subscribe before you dispatch.** Start the watcher (stream, SSE, stdout reader or SDK iterator) before or at the same moment as the `send` / `prompt` / `turn/start`. Never register a listener after a blocking call. Never `wait()` on agents one after another.
3. **Keep reading until a terminal event.** Never stop at the first useful line. Partial reads cause both the Cursor `wait()` hang and the dropped Codex requests.
4. **Each `needs_input` carries a reply handle and a deadline.** The reply handle is:
   - Cursor: `agent.send()`.
   - Claude: resolving the `canUseTool` future, or `--resume`.
   - Codex app-server: the JSON-RPC response.
   - OpenCode: the reply POST.

   On timeout, apply the audit-fix-loop rule: hold that item as a separate PR and continue with the rest of the round. Don't stall, and don't pick an answer silently.
5. **"Done" is a claim; classify it before accepting it.** Turn a `done` into `needs_input` if any of these is true:
   - the final text has a `NEEDS_INPUT: {json}` line (required in every brief, and the only channel for Cursor cloud);
   - Claude's `permission_denials` is non-empty, or `stop_reason == "tool_deferred"`;
   - Codex has a failed or cancelled approval item;
   - an OpenCode tool was rejected, or the final output is empty.
6. **Exit code 0 means nothing on its own.** All four backends can report success while the work was blocked.
7. **Liveness check plus snapshot.** Keep a last-event timestamp for each agent. On a dropped connection or silence, check the authoritative state (`get_run`, the session file, `GET /session/:id`) and reattach (`observe(after_offset)`, `--resume`). **Never call `send` / dispatch again.**
8. **Durable backup.** The watcher also appends each event to `.hermes/loop/<agent_id>.events.jsonl`. After an orchestrator restart, replay undelivered `needs_input` events from there.

> ⚠️ **Headless one-shot modes DENY permission requests silently and can exit 0.**
> - `claude -p` denies any call that needs approval when nothing approves it (the Manual-mode default since v2.1.302).
> - `codex exec` fails or auto-cancels approvals and MCP elicitations.
> - `opencode run` auto-rejects `ask`.
>
> All three can then report success (exit 0, `is_error: false`, sometimes empty output) even though the edit or test never ran. This is the main way loops lose a needs-input signal. `-p` "skips permission confirmations" **by denying them, not by approving them.**

### Per-provider table

| | Cursor cloud (`cursor-sdk`) | Claude Code `-p` / `--cloud` | Codex CLI | OpenCode |
|---|---|---|---|---|
| **Done signal** | `result` envelope in `events()`/`observe()`; `run.wait()` → `RunResult.status` ∈ `finished\|error\|cancelled\|expired` (only `running` is non-terminal) | Final `{"type":"result"}` (stream-json), or one JSON object at exit; exit 0 / non-zero / 143 on SIGTERM. `--cloud`: no programmatic signal | `exec --json`: `turn.completed` / `turn.failed`, then exit. app-server: `turn/completed` with `status` ∈ `completed\|interrupted\|failed` | `run --format json`: `step_finish` with `reason:"stop"`, then exit. Server: `session.idle` / `session.status` over SSE (`session.idle` alone is unreliable; use it as a fallback after `step_finish` with `stop`) |
| **Can it block for input?** | **No** (cloud). Local runtime only: a `custom_tools` callback | **Yes, with a host:** SDK `canUseTool`, `--permission-prompt-tool`, `PermissionRequest` hook (policy only), or `PreToolUse` `"defer"` then resume | **app-server only:** `item/commandExecution/requestApproval`, `item/tool/requestUserInput` (experimental). `exec`: no | **Server mode only:** `permission.asked` / `question.asked`, answered by POST. `run`: no, it auto-rejects |
| **Default headless behavior** | n/a: the agent never asks; it finishes with the question in `result.result` | Calls that need approval are **denied**, and exit 0 is still possible. Denials appear in `permission_denials` / `system/permission_denied` | Approvals fail or are auto-cancelled (even with `approval_policy="never"`, issue #24135) | `ask` is **auto-rejected**. Exit 0, sometimes with empty stdout |
| **Main miss-mode** | Listener registered when nothing is consuming the stream; sequential `wait()` delays later agents; `notify` fires only at script exit | Exit 0 with no error flag while a tool call was denied; JSON written only at exit; `AskUserQuestion` not offered without a host | The ask is never sent in `exec`; pending app-server requests are dropped when the turn ends | `permission.asked` / `question.asked` are never written to `run` stdout |

### Per-provider blocking mechanisms

Shared shape used by all the adapters below: `Event(agent_id, kind, payload, reply=None)`, all put on one `q: asyncio.Queue`.

#### Cursor cloud: NEEDS_INPUT final-line contract plus follow-up

Cursor cloud has no awaiting-input status and no ask-question tool. `CustomTool` exists only in `LocalAgentOptionsDict`, its callback server is same-host only, and `send` rejects it. A cloud agent that wants a decision just finishes (`status == "finished"`) with the question in `result.result`.

- **Asking:** the brief contract makes it end with `NEEDS_INPUT: {...}` and stop.
- **Answering:** `agent.send(answer)` on the **same** `Agent`, which keeps the conversation context. The v0 REST equivalent is `POST /v0/agents/{id}/followup`.
- **Local runtime only:** `custom_tools={"ask_parent": CustomTool(execute=..., input_schema=...)}`, with an `execute` that waits on the parent's answer queue. That is a real blocking request.

Ways the parent misses it:
- **`on_did_change_status` subscribes to nothing.** It fires only while that same handle is inside `events()`, `stream()`, `iter_text()` or `wait()`. It does not replay the current status, and it stays silent during `observe()`.
- **"Send all, then `wait()` each" notices fast agents late.** Use one watcher per run instead.
- **`terminal(background=True, notify=True)` fires only when the script exits,** after the whole batch.
- **`wait()` after a partial read of `run.messages()` can hang.** A Stop hook can also block the run from ever reaching a terminal status.
- **Connection reset mid-stream** (`NetworkError("Bridge request failed: …")`). Don't `send()` again: that raises `AgentBusyError` or starts a second run. Call `get_run()` and reattach with `observe(after_offset=last_offset)`.
- **The 60s unary timeout** (`DEFAULT_UNARY_TIMEOUT_SECONDS`) ends a detached `wait()` early. Set `unary_timeout=None` or a large value.
- **v0 webhooks fire only for `ERROR` and `FINISHED`.** The v1 SSE stream is `GET /v1/agents/{id}/runs/{runId}/stream`.

```python
TERMINAL = {"finished","error","cancelled","expired"}
async def watch_cursor(client, agent, run, q):
    last = None
    while True:
        try:
            async for ev in run.observe(after_offset=last):
                last = ev.offset or last
                if ev.kind == "result":
                    st = str(ev.result.get("status","error")).removeprefix("RUN_LIFECYCLE_STATUS_").lower()
                    snap = await client.get_run(run.id)           # authoritative
                    text = (getattr(snap, "result", None) or "")
                    m = re.search(r"^NEEDS_INPUT:\s*(\{.*\})\s*$", text, re.M)
                    if st == "finished" and m:
                        await q.put(Event(agent.agent_id, "needs_input", json.loads(m[1]),
                                          reply=lambda a: agent.send(a)))   # follow-up = answer
                    else:
                        await q.put(Event(agent.agent_id, "done", {"status": st, "text": text}))
                    return
        except NetworkError:
            snap = await client.get_run(run.id)
            if snap.status in TERMINAL: ...; return
            await asyncio.sleep(1)
```
Start `asyncio.create_task(watch_cursor(...))` right after each `send()`, before any other `await`.

#### Claude Code: `canUseTool`, `PreToolUse` defer, or `--permission-prompt-tool`

- **Agent SDK `canUseTool` (best).**
  - **Asking:** the callback receives `tool_name == "AskUserQuestion"` with `input.questions[]` (`question`, `header`, `options[]`, `multiSelect`). Permission requests arrive through the same callback.
  - **Answering:** return `allow` with `updatedInput: {questions, answers: {"<question>": "<label>"}}` (Python: `PermissionResultAllow(updated_input=...)`), or `deny`.
  - **Python needs streaming input mode;** a dummy hook keeps the stream open.
  - **Limits:** `AskUserQuestion` is never auto-approved, is denied in `dontAsk`, and is not available inside sub-agents.
- **`PreToolUse` hook returning `permissionDecision: "defer"`.** This is the cleanest park-and-resume for plain `-p`.
  - **Parking:** the run ends with `stop_reason: "tool_deferred"` and `deferred_tool_use: {id, name, input}`.
  - **Answering:** run `claude -p --resume <session_id>`, with the hook now returning `allow` and the answer in `updatedInput`.
- **`--permission-prompt-tool mcp__<server>__<tool>`.** The CLI waits for your MCP tool to answer allow or deny, and that tool can block on the orchestrator. The exact return JSON is *(verify)* against the errors doc.
- **`PermissionRequest` hook:** returns `hookSpecificOutput.decision.behavior` = `allow` / `deny`. It applies a policy and cannot ask a question.
- **Not channels:**
  - The `Notification` `permission_prompt` hook fires after about 6s and can't block, so it is an alert only.
  - `--permission-prompts none` silently removes `AskUserQuestion`, so the model never asks.
  - `AskUserQuestion` and `ExitPlanMode` are offered only when a permission host exists.
- **Output:**
  - `--output-format json` writes nothing until exit, so a killed run leaves a 0-byte file. Use `--output-format stream-json --verbose` for live events (`system/init` … `system/permission_denied` … `result`).
  - A `Read` deny-rule refusal can be missing from `permission_denials` (open issue).

```python
async def can_use_tool(tool, inp, ctx, *, aid, q):
    if tool == "AskUserQuestion" or tool not in AUTO_OK:
        fut = asyncio.get_running_loop().create_future()
        await q.put(Event(aid, "needs_input", {"tool": tool, "input": inp}, reply=fut.set_result))
        ans = await asyncio.wait_for(fut, timeout=DECISION_TIMEOUT)   # parent answers
        return (PermissionResultAllow(updated_input={**inp, "answers": ans}) if tool=="AskUserQuestion"
                else PermissionResultAllow() if ans=="allow" else PermissionResultDeny(message=str(ans)))
    return PermissionResultAllow()
# done: the ResultMessage in the async iterator → q.put(Event(aid,"done",{...,"denials":msg.permission_denials}))
```
If you stay on CLI `-p`, add `--output-format stream-json --verbose` plus a `PreToolUse` defer hook. Treat `stop_reason == "tool_deferred"` and a non-empty `permission_denials` as `needs_input`, never as `done`.

#### Codex: `codex app-server` JSON-RPC

- **`codex exec` cannot ask.** Approval requests fail unless the policy auto-approves them, and MCP elicitations are auto-cancelled. Driving the TUI with `pty=true` plus `process(action="submit", data="yes")` is fragile, and `exec` won't ask anyway.
- **`codex app-server` (JSON-RPC over stdio) can ask.** The server sends these requests to the client, which answers with a decision:
  - `item/commandExecution/requestApproval`
  - a file-change approval (`item/fileChange/requestApproval` *(verify)*)
  - `item/tool/requestUserInput` (experimental): 1–3 questions, with an `isBlocking` flag
- **Pending requests are dropped when the turn ends** (`TurnComplete` / `TurnAborted`), so pump stdout continuously. There was also a bug where `serverRequest/resolved` was never sent.
- **`notify` in `config.toml` fires only on `agent-turn-complete`,** never for approvals.

```python
async def watch_codex(proc, aid, q):
    async for line in proc.stdout:                       # never stop reading
        msg = json.loads(line)
        if "id" in msg and msg.get("method","").endswith(("requestApproval","requestUserInput")):
            await q.put(Event(aid, "needs_input", msg["params"],
                reply=lambda result, rid=msg["id"]: write_jsonrpc(proc, {"id": rid, "result": result})))
        elif msg.get("method") == "turn/completed":
            await q.put(Event(aid, "done", msg["params"]["turn"]))   # status: completed|interrupted|failed
```
If you must use `exec`:
- run it with `--json`;
- treat any failed or cancelled approval item as `needs_input`;
- add the `NEEDS_INPUT:` final-line contract;
- resume with `codex exec resume <id>`.

#### OpenCode: `opencode serve` SSE (`permission.asked` / `question.asked`)

- **`opencode run` cannot ask.** An `ask` permission is auto-rejected unless you pass `--auto` (alias `--dangerously-skip-permissions`). Permission rules are last-match-wins. `run --format json` never writes `permission.asked`, `question.asked` or `session.compacted` to stdout, and an auto-rejected run can exit 0 with empty stdout. "Respond via `process submit`" does not work with `run`.
- **Server mode can ask.**
  - **Permissions:** they arrive as `permission.asked` (renamed from `permission.updated` in v1.1.1), carrying `{id, permission, patterns, tool}`. Answer with `POST /permission/:requestID/reply {"reply":"once"|"always"|"reject","message"?}`. The older route is `POST /session/:id/permissions/:permissionID`, and v2 uses `/api/session/{sid}/permission/{rid}/reply`.
  - **Questions:** they arrive as `question.asked`. Answer with `POST /question/:id/reply {"answers": [[...]]}`.
  - **Child sessions:** sub-agent sessions carry `parentID`, so map each one to its root *(verify)*.
  - **Gotchas:** replying to an already-resolved id returns 404, and a listener that subscribes after `session.prompt` can miss the first ask.

```python
async for ev in sse(f"{base}/event"):                    # opened BEFORE any prompt
    sid = ev.props.get("sessionID"); root = roots.get(sid, sid)   # map child→root via parentID
    if ev.type in ("permission.asked", "question.asked"):
        url = f"{base}/{'permission' if ev.type[0]=='p' else 'question'}/{ev.props['id']}/reply"
        await q.put(Event(root, "needs_input", ev.props, reply=lambda body, u=url: http_post(u, body)))
    elif ev.type == "session.idle" and sid == root:
        await q.put(Event(root, "done", await get_last_message(root)))
```

*(verify)* marks names that came from search results rather than the official docs. Check them against the installed version before relying on them. Source notes: `/root/.hermes/notes/skill-reorg/notify_report.md`, and `/root/emberfall/docs/research/cursor-sdk-notification.md` for Cursor.

## Consolidating parallel branches

When N parallel coders on disjoint file sets each push a branch, fold them into ONE PR rather than merging N PRs. Merging N PRs one by one forces each remaining PR to go through `update-branch`, re-approval and re-CI. See `references/consolidation.md`.

