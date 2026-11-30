# Agent Skills

Reusable, agent-agnostic skills for orchestrating AI coding agents and maintaining the Seven74AI infrastructure. Not tied to any single agent runtime — usable with Cursor, Claude Code, Codex, OpenCode, or any tool that reads `SKILL.md`-style instructions.

## Structure

Each directory is one skill:
- `SKILL.md` — YAML frontmatter + markdown body
- `references/` — linked reference documents
- `scripts/` — executable scripts
- `templates/` — reusable templates

## Categories

- `autonomous-ai-agents/` — agent dispatch (`agent-dispatch`, `cursor`, `claude-code-agents`) and orchestration loops (`implement-loop`, `audit-fix-loop`)
- `devops/` — infra, maintenance, migrations, curation
- `github/`, `mlops/`, `productivity/`, `social-media/`, `software-development/`

## Sync

Auto-synced from the live skill library by a daily cron (`sync-skills-to-github.py`). Bundled/upstream skills are excluded by leaf-name match against the live library's manifest, so this repo contains only authored skills.
