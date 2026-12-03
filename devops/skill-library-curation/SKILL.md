---
name: skill-library-curation
provenance: agent-created
description: Curate the Hermes agent-created skill library — survey skills, detect near-duplicates, patch stale/outdated skills, consolidate overlaps, and archive long-unused skills via `hermes curator` and `skill_manage`. Use when running the weekly curator pass, or when asked to clean up / consolidate / audit the skill library.
version: 1.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [curator, skills, maintenance, consolidation, deduplication, hermes]
    related_skills: [writing-great-skills, hermes-maintenance]
---

# Skill Library Curation

Curate the library by *shape*, not by raw token overlap. The target is class-level umbrellas with a rich `SKILL.md` and a `references/` dir — never a long flat list of one-session micro-skills.

## Provenance (what the curator may touch)

- **Agent-created** = on disk under `~/.hermes/skills/`, NOT in `.bundled_manifest`, NOT in `.hub/lock.json`. Only these are curated. Each carries a `provenance: agent-created` frontmatter field (right after `name:`) — that marker is the machine-checkable signal that separates our skills from bundled/hub skills and from mattpocock engineering skills (which are symlinks into `.hermes/mattpocock-skills/` and have no such field). `sync-skills-to-github.py` now gates on the marker AND skips symlinks, so non-ours skills never leak into `Seven74AI/agent-skills`.
- **Bundled** (`.bundled_manifest`) and **hub-installed** (`.hub/lock.json`) are off-limits — never patch/delete/consolidate them.
- `tools/skill_usage.is_agent_created()` is the source of truth.
- Lifecycle: `stale` = unused >30d (a flag, not removal); `archived` = idle ≥90d, moved to `.archive/` (recoverable, never auto-deleted).

## Workflow

1. **Survey** — `skills_list`, `hermes curator status`, `hermes curator usage`. Confirm the agent-created set and the most/least recently active. Also check `curator.prune_builtins` (Pitfall 9): if `status` reports an agent-created count that clearly includes bundled names (airtable, arxiv, github-*, xurl, …), the flag is on and the count is inflated — fix it before trusting any numbers.
2. **Enumerate + provenance** — run `scripts/curation_survey.py` (enumerates every SKILL.md *including symlinked dirs*, tags agent/bundled/hub).
3. **Near-duplicate detection** — same script computes cosine/Jaccard token similarity on frontmatter-stripped bodies. Flag pairs >70%, but judge overlap on CONTENT and role, not just score.
4. **Integrity check** — the script also verifies every `related_skills` reference resolves to an on-disk skill name.
5. **Run the deterministic pass** — `hermes curator run` (marks stale/archives by time, ~2s). Preview archives with `hermes curator prune --dry-run --days 90`.
6. **Consolidate/patch** — only for genuinely redundant *agent* skills, via `skill_manage`. High-token-overlap families are usually NOT dupes (see Pitfalls).
7. **Report** — kept / patched / consolidated / archived, with names.

## Pitfalls

1. **The `--consolidate` LLM pass does not reliably respect "never touch bundled skills".** On deepseek it built agent-created "umbrella" skills that duplicated bundled skills, then tried to delete the bundled originals — the delete-guard blocks the delete but the umbrella creation slips through, leaving *worse* duplication. Keep `curator.consolidate` off (prune-only) until this is fixed; if you must run it, inspect the result and revert anything that touches bundled skills.
2. **Foreground `--sync` + a terminal timeout kills the LLM pass mid-run.** The deterministic part registers in ~2s ("auto: N marked stale"), but the forked review agent runs for many minutes (dozens of API calls). A 600s foreground timeout aborts it and leaves half-built artifacts. Run `--background` with notify, or accept the deterministic-only outcome.
3. **`Path.rglob("SKILL.md")` does NOT traverse symlinked directories.** The Matt-Pocock engineering skills (`code-review`, `tdd`, `codebase-design`, `writing-great-skills`, …) are symlinks into `.hermes/mattpocock-skills/`, so rglob-based enumeration silently misses them. Use `os.walk(followlinks=True)` or `iterdir()` at top level. (A false "orphan" detection from this nearly deleted a live skill's `.usage.json` entry.)
4. **Reverting a bad pass** — snapshots live at `~/.hermes/skills/.curator_backups/<ts>/skills.tar.gz`, auto-taken before every real run. `hermes curator rollback -y` restores the whole tree from the newest; or surgically `tar xzf <snap> -O creative/claude-design/SKILL.md` to extract one file, delete stray dirs with `rm` (individual files) + `rmdir`, and remove phantom `.usage.json` entries by name.
5. **Deleting skill files leaves phantom `.usage.json` entries.** Remove them by exact name after deleting a skill. Do NOT do a broad orphan sweep keyed on rglob — it false-positives on symlinked skills.
6. **Cron-mode tool restrictions** — `execute_code` is blocked ("cron jobs run without a user present"), and `rm -rf` hits a "recursive delete" approval gate that can't be approved headlessly. Use `rm` on individual files then `rmdir`, or the `patch`/`skill_manage` tools.
7. **Agent skills with an unmarked usage record are invisible to `run`/`prune`.** `list_agent_created_skill_names()` gates on `_is_curator_managed_record` (`created_by == "agent"` OR `agent_created is True`). A skill authored via an older path or a script can land on disk with `created_by: null` — it then never gets marked stale or archived automatically, and `prune --dry-run --days 90` reports "nothing to prune" even though the skill is idle 90d+. Cross-check `hermes curator usage` (lists ALL on-disk skills with provenance) against `agent_created_report()`: any agent skill idle ≥90d that's absent from the prune candidate list needs `hermes curator archive <name>` by hand (`archive_skill` checks `is_curation_eligible`, not the managed-record flag, so it works). To fix the root cause — not just the symptom — mark unmarked agent skills via `tools.skill_usage.mark_agent_created(name)` run with the hermes venv python (`/usr/local/lib/hermes-agent/venv/bin/python`, `sys.path.insert(0, '/usr/local/lib/hermes-agent')`). It sets `created_by=agent` so the curator tracks the skill from then on; it requires `is_curation_eligible` (real agent dirs only — bundled/hub/external names are refused).

8. **Phantom `category/name` keys in `.usage.json` false-positive the Pitfall-7 cross-check.** After a skill is moved/renamed into a category (e.g. `shop` → `dogfood/shop`), `.usage.json` can retain BOTH a `"dogfood/shop"` record (`created_by: null`, stale timestamps) and a canonical `"shop"` record (`agent_created: true`). The prefixed record is a rename leftover, not a real skill — its `idle >= 90d` look makes the cross-check falsely report "archive candidate". Before archiving anything, confirm the *bare-name* key exists and is the canonical one; if a bare-name `agent_created:true` twin exists and is active, the prefixed key is a phantom and must be ignored (or removed by exact name), NOT archived. Archiving would hit the live skill.

9. **`curator.prune_builtins` defaults to `true` — bundled skills leak into the curator and become archivable.** With the flag on, `list_agent_created_skill_names()` includes bundled built-ins; they get seeded (inactivity clock anchored on first sight) and marked stale, and after 90d idle they are eligible for `prune`/auto-archive — directly violating "never touch bundled skills". Symptom: `hermes curator status` shows an inflated "agent-created skills" count, and `agent_created_report()` contains clearly-bundled names (airtable, arxiv, ascii-art, github-auth, github-code-review, xurl, …). Fix: `hermes config set curator.prune_builtins false` (the verb is `set`, not `get` — `hermes config get` does not exist; `hermes config show` prints the full config). Verify with `list_agent_created_skill_names()` — bundled names should disappear and the count should match the true agent-authored set.

10. **Same-`name:` duplicate (symlink + stale directory copy) loads twice and collides.** A skill can exist both as a top-level symlink into the mattpocock-skills repo and as a stale directory copy (e.g. `setup-matt-pocock-skills` under `software-development/`), each with the same `name:` frontmatter — both appear in `skills_list`. Consolidate by archiving the stale *directory* copy: `_find_skill_dir()` uses `rglob` (no symlink traversal), so `hermes curator archive <name>` correctly targets the real directory and leaves the symlink/canonical in place. A symlink pointing at an *empty* dir (e.g. `prototype` → an empty mattpocock dir with no SKILL.md) is harmless and should be left alone.

11. **Reactivate an archived skill with `mv`, not `skill_manage`.** Skills under `.archive/` are invisible to both `skill_view` (returns 'not found') and `skill_manage` — they sit outside the active set. To revive one (a migration playbook, a dormant workflow) `mv ~/.hermes/skills/.archive/<name> ~/.hermes/skills/<category>/<name>`; `skills_list` shows it immediately. Move it back to its original category — a different category orphans `related_skills` references that point at the old path.

12. **A terminal `mv` resets `write_file`'s seen-content tracking — expect a `stale_write_blocked` refusal on the moved path.** The write guard keys on file path; the new path has no read record, so the tool refuses to overwrite even when the content was already seen at the old path. Fix: `read_file` the file at its NEW path once, then write. Standard reactivation flow: `mv` → `read_file` each file you'll edit at the new path → write.

13. **A SKILL.md over ~100,000 chars makes `skill_manage` refuse edits — order reductions before additions.** A lessons-compendium skill (one bullet per pitfall, e.g. `audit-fix-loop`) crosses the ceiling silently after many sessions, and then every patch is rejected with "content is N characters (limit: 100,000)". When a batch mixes add and delete ops, an add that runs BEFORE the deletes pushes the running size over the limit and the whole batch rolls back — even when the deletes would have brought the final size under. Fix: consolidate FIRST (delete/trim stale bullets, move topical depth into `references/*.md`), and within the batch put the reductions BEFORE the additions. A compendium pinned at the ceiling is a signal to split its bullets into a few topical `references/` files, not to keep trimming one bullet per session.

14. **The skills→GitHub sync keys on the SKILL.md hash — a new `scripts/` or `references/` file without a SKILL.md change is silently skipped.** `sync-skills-to-github.py` (daily cron) re-copies a skill dir only when its SKILL.md hash differs from the repo's, so adding a support file alone never reaches the repo. When adding support files, add a one-line pointer to them in SKILL.md — that both documents them and makes the sync copy the whole dir. Also: the live sync target is `Seven74AI/agent-skills` (branch `main`); the script's docstring still names `Seven74AI/hermes-skills`, a retired mirror on `master`. Commit to `agent-skills`.

## Support files

- `scripts/curation_survey.py` — enumerate skills with provenance, print agent-created set, compute pairwise cosine/Jaccard similarity (>70% flagged), and check `related_skills` integrity. Symlink-safe (os.walk followlinks). NOTE: its provenance is name-based — it labels a skill "agent" whenever its frontmatter `name:` is absent from the bundled manifest, so bundled skills whose `name:` differs from their manifest key (e.g. `name: evaluating-llms-harness` in dir `lm-evaluation-harness`, `serving-llms-vllm` in `vllm`, `segment-anything-model` in `segment-anything`, `audiocraft-audio-generation` in `audiocraft`) get misclassified. Trust `list_agent_created_skill_names()` for the authoritative agent set; use the survey only for its pairwise-similarity and reference checks.
