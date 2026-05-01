# Web Viewer

- Audience: `assistant`, `Hermes`, `operator`
- Read when: `web viewer`, `automation panel`, `agent task workflow`
- Canonical for: `viewer architecture`, `automation UI boundary`, `Codex task contract`

## Purpose

The web viewer is a local operational console for the SQLite database and future Hermes workflows.

It is not a public web application. It is intended to run locally through:

```bash
./uv/uv run jira-manager web-viewer --host 127.0.0.1 --port 8765
```

## Current Shape

- Backend: FastAPI served by Uvicorn.
- Frontend: static HTML/CSS/vanilla JS from `src/jira_manager/static/`.
- Live updates: Server-Sent Events from `/api/stream`.
- Database: existing SQLite file, initialized with the normal migrations.
- Default safety: viewer reads Jira-derived data and writes only local automation metadata.
- Accessibility baseline: native controls carry explicit accessible names, and the hidden automation drawer is inert until opened.

## Implemented API

- `GET /`
  Viewer page.
- `GET /api/issues?limit=200`
  Latest issue rows for the live table.
- `GET /api/issues/{jira_issue_id}`
  Current local issue state and raw payload.
- `GET /api/issues/{jira_issue_id}/keys`
  Visible key alias chain.
- `GET /api/issues/{jira_issue_id}/snapshots`
  Snapshot history.
- `GET /api/issues/{jira_issue_id}/events`
  Technical event history.
- `GET /api/stats`
  Database counters and grouped issue counts.
- `GET /api/revision`
  Lightweight database revision marker.
- `GET /api/stream`
  SSE stream that emits revision changes.
- `GET /api/automation/strategies`
  Registered automation strategies with enabled/mode state.
- `POST /api/automation/strategies/{strategy_id}`
  Enable/disable a strategy and set mode.
- `POST /api/automation/strategies/duplicate-title-proposal/dry-run`
  Create local proposed actions for repeated active issue summaries.
- `GET /api/automation/proposed-actions`
  Local proposed actions.
- `POST /api/automation/agent-tasks/codex-classify/{jira_issue_id}`
  Create a local Codex classification task with a strict JSON response schema.
- `GET /api/automation/agent-tasks`
  Local agent tasks.
- `POST /api/automation/agent-tasks/{task_id}/response`
  Save a Codex JSON response, validate it against the classification contract, mark the task `completed` or `failed`, and create a local `proposed_actions` row for actionable responses.
- `POST /api/automation/agent-tasks/{task_id}/run-local`
  Run the safe deterministic local Hermes classifier for a pending task and save the generated JSON response through the same validation path.
- `POST /api/automation/agent-tasks/{task_id}/run-codex`
  Run real Codex CLI through `codex exec` in read-only sandbox, read its strict JSON result from the configured output file, validate it, and save it through the same response path.

## Automation Model

Automation is code-owned, not UI-owned.

The UI may enable a registered strategy, request dry-run output, or create a Codex task. It must not contain ad hoc business logic that changes Jira directly.

Current strategy types:

- `code`
  Python code analyzes local issue state and creates `proposed_actions`.
- `codex_task`
  Python code creates an `agent_tasks` row with a prompt and required JSON schema for a console Codex agent.

Current agent execution:

- `Ask Codex` creates a task and immediately runs real Codex CLI through the backend.
- The backend uses `codex exec --sandbox read-only --output-schema ... --output-last-message ...` and ignores noisy CLI stdout/stderr when the output JSON file is valid.
- Completed tasks show their runner source, currently `codex_cli` for real Codex and `local_classifier` for the fallback.
- The local classifier returns `no_action` for closed or unavailable issues.
- For active issues without a confident durable rule, it returns `ask_operator` and creates a local proposed action.
- Older pending tasks for the same issue and strategy are marked `superseded` after a newer task is completed or failed.
- Agent task cards show a human-readable decision summary first; raw JSON is available under `JSON`.
- Operator-facing prompts, local classifier reasons, and decision labels are displayed in Russian.
- Expanded `Промпт` and `JSON` blocks keep their open/closed state across live refreshes.
- Manual JSON submission remains available for debugging and external handoff.
- Neither path writes to Jira.

Current tables:

- `automation_strategy_states`
  Enabled state and mode for code-registered strategies.
- `proposed_actions`
  Machine-readable pending actions that can later be approved, rejected, or executed by trusted Python code.
- `agent_tasks`
  Tasks prepared for Codex, including prompt, expected JSON schema, response, status, runner source, and errors.

## Safety Boundary

The first web viewer implementation must not write to Jira.

Allowed:

- read local database,
- update local strategy state,
- create local proposed actions,
- create local Codex tasks.

Not allowed yet:

- transition Jira issues,
- move Jira issues,
- edit Jira fields,
- comment in Jira,
- run arbitrary code from browser input.

Any future Jira-writing web action must go through:

1. registered Python strategy or explicit operator action,
2. structured `proposed_actions` payload,
3. policy validation,
4. dry-run where Jira supports it,
5. operator approval unless an active durable rule permits auto execution.

## Codex Task Contract

Codex-facing tasks should request a strict JSON-only answer. The first classification task expects:

```json
{
  "confidence": 0.82,
  "action": "move_issue",
  "target_project": "LOG",
  "request_type": "WMS",
  "reason": "Short explanation.",
  "requires_operator_approval": true
}
```

The backend must validate the JSON before converting it into a proposed action. Invalid or partial responses must not trigger Jira writes.
The Codex CLI output schema is strict: every key in the schema is required by the schema, and intentionally empty fields must be returned as `null`.

Validation behavior:

- `confidence` must be a number from `0` to `1`.
- `action` must be `no_action`, `move_issue`, `set_request_type`, or `ask_operator`.
- `reason` must be non-empty.
- `requires_operator_approval` must be boolean.
- `move_issue` requires `target_project`.
- `set_request_type` requires `request_type`.
- Valid actionable responses create local `proposed_actions`; `no_action` only completes the task.
- Invalid responses mark the task `failed` with an error and do not create a proposed action.
