# Monitor-gated cron (event-driven automation)

A cron job can carry a `--monitor-script` that runs each tick BEFORE the agent;
if its output (exact-byte hash) is unchanged, the agent run is suppressed
entirely — the script is the gate, not the job. This turns a polling cron into
event-driven automation (fire only when something changed).

## The pattern

1. Write a cheap script emitting a **stable signal** — NO timestamps, counters,
   or random IDs. Output must be byte-identical when the world is unchanged.
2. Emit a **constant when idle** (e.g. `CLEAR`) so normal ticks never fire the
   agent. Change the output ONLY on the event you care about (e.g.
   `RED <repo> <sha> <conclusions>` when a CI check fails).
3. The agent prompt runs only on a change and receives a MONITOR-CHANGE-DETECTED
   diff — tell it to re-verify live state itself before acting.

Create:
`hermes cron create --name "<n>" --monitor-script <script.py> --deliver origin --skill <s> "<schedule>" "<prompt>"`.

## Worked shape — CI-failure responder

Script emits `CLEAR` when every monitored repo's main is green (or has no CI),
and `RED <owner/repo> <sha> <conclusions>` per failing repo. Consequence: a
normal commit → `CLEAR` → agent never fires; a failing check flips the signal →
`RED ...` → agent fires once; a persistent failure is a stable `RED <sha>` → no
re-fire; the fix flips back to `CLEAR` → one cheap all-clear run. Red =
`failure`/`timed_out`/`action_required`, not `skipped`/`neutral`/`running`.

## Gotchas

- `--monitor-script` is mutually exclusive with `--no-agent` and `--monitor-url`.
- The script runs on the cron's own tick — keep it cheap (a few `gh api` reads,
  not a full crawl).
- A stray `date` or an unordered set makes the output unstable and fires the
  agent every tick.
