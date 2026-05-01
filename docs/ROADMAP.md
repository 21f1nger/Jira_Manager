# Roadmap

- Audience: `operator`, `assistant`, `Hermes`
- Read when: `planning`, `prioritization`, `remembering intended features`
- Canonical for: `intermediate goals`, `future ideas`, `implementation backlog`

## Purpose

This file stores project goals that are not implemented yet, but should not be lost between sessions.

## Backlog

### GOAL-001: Reactive web database viewer

- Status: partially implemented
- Motivation: visually inspect the current SQLite database state and later operate Hermes workflows from a local browser page.
- Shape: local FastAPI backend with static reactive frontend, live issue table, detail views, filters, and automation drawer.
- Candidate dependencies: `fastapi`, `uvicorn`; keep frontend static until build tooling is clearly needed.
- Expected users: operator and AI agents investigating collected Jira data.
- Notes:
  - The viewer should show latest issues, issue snapshots, status changes, and raw payload details.
  - It should be read-only at first.
  - It can become an agent analysis and workflow control tool.
  - First implementation: `collect-auto` renders a live Rich table with latest issue states.
  - Web implementation: `jira-manager web-viewer` serves a live issue table, issue detail panel, filters, and automation drawer.
  - Automation drawer currently manages local strategy state, proposed actions, and Codex tasks only.
  - Validated agent response ingestion is implemented for Codex classification tasks.
  - `Ask Codex` now runs real Codex CLI in read-only mode and stores validated JSON responses.
  - The conservative local Hermes classifier remains available as a visible fallback.
  - Still missing: async/background agent queue, approval workflow, Jira-writing execution layer, richer detail view, and strategy-specific configuration UI.

### GOAL-002: Agent-oriented structured logging

- Status: planned
- Motivation: preserve enough runtime behavior for debugging and later AI-agent analysis.
- Shape: structured logs written to local files, with events for polling, Jira API calls, database writes, errors, and later agent decisions.
- Candidate dependencies: `structlog` or `loguru`.
- Expected users: operator, assistant, Hermes, troubleshooting agents.
- Notes:
  - Logs must never contain secrets such as `JIRA_TOKEN`.
  - Prefer machine-readable JSON lines for durable logs.
  - Keep logs useful for reconstructing behavior, not only for human console output.
  - Add retention or rotation before running long-lived monitoring.
