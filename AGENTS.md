# AGENTS

- Audience: `assistant`, `Hermes`, local AI agents
- Read when: `every task`
- Canonical for: `read order`, `safety policy`, `learning workflow`

## Required Read Order

1. Read [docs/AI_STATE.md](docs/AI_STATE.md).
2. Read [docs/AI_CODE_MAP.md](docs/AI_CODE_MAP.md).
3. Read [docs/DECISIONS.md](docs/DECISIONS.md).
4. Read [docs/agent/HERMES_METHOD.md](docs/agent/HERMES_METHOD.md).
5. Read [docs/agent/TICKET_RULES.md](docs/agent/TICKET_RULES.md).
6. Read [docs/ROADMAP.md](docs/ROADMAP.md) when planning or choosing next implementation work.
7. Read [docs/WEB_VIEWER.md](docs/WEB_VIEWER.md) for web viewer, automation panel, or Codex task workflow.
8. Open [docs/CHANGELOG.md](docs/CHANGELOG.md) only when history matters.

## Operating Policy

- Use project-local `./uv/uv` for all Python commands.
- Treat Jira as a live production system.
- Do not change issue status, assignee, comments, fields, or project unless the user explicitly asks or a durable rule in `docs/agent/TICKET_RULES.md` permits it.
- Record new durable handling knowledge in `docs/agent/TICKET_RULES.md`.
- Record durable architecture decisions in `docs/DECISIONS.md`.
- Record intermediate goals and future ideas in `docs/ROADMAP.md`.
- Record volatile blockers and next steps in `docs/AI_STATE.md`.
- Record meaningful changes in `docs/CHANGELOG.md`.

## Current Automation Boundary

Python automation may read Jira and write the local SQLite database.
Project moves are available only through the explicit operator command `jira-manager move-issue`.
The move command is dry-run by default and performs a live Jira write only with `--confirm`.
