# Roadmap

- Audience: `operator`, `assistant`, `Hermes`
- Read when: `planning`, `prioritization`, `remembering intended features`
- Canonical for: `intermediate goals`, `future ideas`, `implementation backlog`

## Purpose

This file stores project goals that are not implemented yet, but should not be lost between sessions.

## Backlog

### GOAL-001: Interactive database viewer

- Status: partially implemented
- Motivation: visually inspect the current SQLite database state from the terminal.
- Shape: console UI with interactive navigation, filtering, and issue detail views.
- Candidate dependencies: `textual` or `rich`.
- Expected users: operator and AI agents investigating collected Jira data.
- Notes:
  - The viewer should show latest issues, issue snapshots, status changes, and raw payload details.
  - It should be read-only at first.
  - It can become an agent analysis tool before any web UI is needed.
  - First implementation: `collect-auto` renders a live Rich table with latest issue states.
  - Still missing: interactive navigation, issue detail view, snapshot history view, filtering.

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
