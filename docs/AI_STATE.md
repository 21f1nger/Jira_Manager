# AI State

- Audience: `assistant`, `Hermes`
- Read when: `every task`
- Canonical for: `current runtime state`, `current blocker`, `next step`

## Current State

- Project initialized as a local Python + Markdown knowledge project.
- Runtime target: macOS with project-local `./uv/uv`.
- Storage target: SQLite at `data/jira_manager.sqlite3` by default.
- Initial scope: read Jira issues by JQL, save current issue row and append observed snapshots.
- Issue identity is now based on stable Jira `issue.id`, not mutable visible keys like `HD-1107772`.
- Visible Jira keys are tracked as aliases in `issue_keys`; snapshots store the observed key at that moment.
- Known issues can be refreshed directly by stable id with `./uv/uv run jira-manager refresh-known`.
- Known issue refresh now records Jira availability separately from issue state: `active`, `not_found`, `forbidden`, or `refresh_failed`.
- Technical availability events are stored in `issue_events`; deleted or inaccessible issues do not create fake Jira state snapshots.
- Snapshot deduplication is based on a normalized state fingerprint, not on raw Jira JSON shape.
- macOS launcher exists at `Jira_manager.command`; it opens `jira-manager menu` through project-local `./uv/uv`.
- Collector commands exist:
  `collect-once`, `collect-auto --interval 60 --limit 50`, `menu`.
- `collect-auto` renders a live Rich table with the latest issue states while collecting queue and known-issue updates.
- `move-issue` exists for explicit operator-requested project moves. It is dry-run by default and writes to Jira only with `--confirm`.
- `move-issue` uses Jira web-actions through `httpx`; Playwright is used only to create or refresh Jira web cookies.
- Jira web cookies can come from saved Playwright storage state, `JIRA_WEB_COOKIE`, or `--web-cookie`; bearer REST auth is still used for reads and verification.
- `login-web` exists to refresh Jira web cookies through headless Playwright using `.env` credentials.
- Saved Playwright storage state path defaults to `data/jira_web_state.json` and is gitignored.
- If `move-issue` detects an expired/missing web session and no explicit `--web-cookie` was supplied, it refreshes the web session through Playwright and retries once.
- Official REST `PUT /issue` is not trusted for project moves because it can return success without actually moving the issue.
- When Jira exposes Customer Request Type during a move, `move-issue` sets the requested type or a target-project fallback so the issue does not disappear from service-desk queues because of `Нет соответствия`.
- `move-issue` now verifies Customer Request Type after the move; if it is empty or invalid, it sets a valid request type through the Jira edit form or fails loudly.
- Customer Request Type selection now uses `config/request_type_rules.json`: explicit CLI override, contextual keyword rule by target project, then target-project fallback.
- `move-issue` dry-run prints the request-type decision source, reason, and matched rule when applicable.
- Jira project ids are discovered dynamically through `/rest/api/2/project`; `move-issue --to KEY` no longer requires hardcoded project ids.
- `list-projects` prints Jira projects currently visible to the configured token.
- Jira issue type ids are discovered dynamically from `/rest/api/2/project/{KEY}` `issueTypes`; `move-issue --issue-type NAME` no longer requires hardcoded issue type ids.
- `list-issue-types --project KEY` prints issue types currently available in the project.
- `web-viewer` is implemented on branch `feature/web-viewer-automation` as a local FastAPI + static JS dashboard.
- Web viewer live table reads SQLite through `/api/issues` and refreshes through SSE `/api/stream`.
- Web viewer automation drawer can enable registered strategies, create local proposed actions, and create local Codex tasks; it does not write to Jira.
- Web viewer can now accept a strict JSON response for a Codex agent task, validate it, mark the task completed or failed, and create a local proposed action for actionable responses.
- `Ask Codex` now creates an agent task and runs real `codex exec` in read-only sandbox through the backend. The command writes structured JSON to a temp output file and the backend validates it before storing the response.
- Agent tasks now store `runner`, so the viewer can distinguish `codex_cli` responses from `local_classifier` fallback responses.
- The safe local Hermes classifier remains available from the drawer as a fallback button and only writes task/proposed-action metadata.
- Latest real Codex verification: `BUH-801636` created Task #16, completed with `runner = codex_cli`, `confidence = 0.86`, and a Russian `ask_operator` reason.
- Older unanswered agent tasks for the same issue and strategy are marked `superseded` once a newer task has a completed or failed response, reducing UI confusion.
- The web viewer labels Codex CLI and local fallback responses separately; Jira-writing execution is still not wired into the web UI.
- Web viewer architecture and safety boundary are documented in `docs/WEB_VIEWER.md`.
- Latest auto-login/request-type test: saved Jira web storage state was deleted, `move-issue` refreshed cookies through Playwright automatically, and a test issue moved between `HD` and `LOG` with Customer Request Type ending as `Консультация`.
- Live move tests confirmed that one stable Jira issue id keeps one local history across moves between projects; older concrete test issues may be deleted and must not be treated as live references.
- Latest `refresh-known` result after availability migration: 130 active issues refreshed, 1 known issue marked `not_found`, 0 forbidden, 0 failed.
- Jira token is configured locally in `.env`; do not copy it into docs or logs.
- `poll-once` succeeded against Jira and saved the first observed issue snapshot.
- Intermediate project goals are tracked in `docs/ROADMAP.md`.

## Next Step

1. Use `Jira_manager.command` for operator launch on macOS.
2. Use `collect-auto --interval 60 --limit 50` for continuous data collection and live database visibility.
3. For project moves, run `move-issue` without `--confirm` first, inspect the plan, Customer Request Type, and rule decision, then repeat with `--confirm` only after operator approval.
4. Continue web viewer work from `docs/WEB_VIEWER.md` before adding Jira-writing web actions.

## Active Blocker

- No active runtime blocker.
