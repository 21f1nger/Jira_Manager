# AI Code Map

- Audience: `assistant`, `Hermes`
- Read when: `code changes`, `navigation`
- Canonical for: `module ownership`, `runtime flow`

## Entrypoints

- macOS launcher: `Jira_manager.command`
- CLI script: `jira-manager`
- Python entrypoint: `src/jira_manager/cli.py`

## Runtime Flow

### flow.poll_once

1. `cli.main`
2. `config.load_config`
3. `db.connect`
4. `db.init_db`
5. `jira_client.JiraClient.search_issues`
6. `repository.upsert_issue_snapshot`
   - upserts latest issue state by stable `jira_issue_id`
   - upserts visible key alias in `issue_keys`
   - appends a deduplicated observed snapshot in `issue_snapshots`
7. CLI prints inserted/updated count

### flow.watch

1. Run `flow.poll_once`.
2. Sleep for configured interval.
3. Repeat until interrupted.

### flow.refresh_known

1. `cli.cmd_refresh_known`
2. `poller.refresh_known_issues`
3. `repository.list_known_issue_ids`
4. `jira_client.JiraClient.get_issue`
5. on success:
   `repository.upsert_issue_snapshot`
6. on Jira `404`, `403`, or transport error:
   `repository.mark_issue_availability`
   - updates `issues.current_availability`
   - writes a technical row to `issue_events`
   - does not create a fake Jira state snapshot
7. CLI prints refreshed, new snapshot, not found, forbidden, and failed counts

### flow.collect_auto

1. `Jira_manager.command` or `jira-manager collect-auto`
2. `cli.cmd_collect_auto`
3. `collector_ui.run_auto_collector`
4. every interval:
   `collector_ui.run_collection_cycle`
   - `poll_once` for current queue intake
   - refresh all known issues by stable Jira id
   - count `not_found`, `forbidden`, and `refresh_failed` availability states
5. render latest issue states and availability through Rich live table

### flow.move_issue

1. `cli.cmd_move_issue`
2. `config.load_config`
3. `web_session.JiraWebSessionManager.get_cookie_header`
   - use saved Playwright storage state when available
   - fall back to `JIRA_WEB_COOKIE`
   - run headless Playwright login when forced or when session refresh is needed
4. `move_issue.JiraWebMoveClient.prepare_move`
   - read current issue through Jira REST
   - read visible Jira projects through `/rest/api/2/project`
   - resolve target project id dynamically from `--to` key
   - resolve issue type id dynamically from target project `issueTypes`
   - load `config/request_type_rules.json`
   - choose Customer Request Type by explicit CLI value, contextual rule, or fallback
   - open Jira move wizard through HTTP web-actions
   - choose target project and issue type
   - inspect update-fields form
   - set Customer Request Type when Jira exposes `customfield_10001`
5. if the move wizard reports an expired/missing web session:
   `web_session.JiraWebSessionManager.get_cookie_header(force_refresh=True)`
   and retry planning once
6. CLI prints a dry-run plan by default.
7. With `--confirm`, `move_issue.JiraWebMoveClient.execute_move`
   - posts update-fields form
   - posts move confirmation form
   - verifies the final project through Jira REST
8. `move_issue.JiraWebMoveClient.ensure_issue_request_type`
   - verifies `customfield_10001` after the move
   - if empty or invalid, loads valid request types from Jira edit endpoint
   - selects the planned contextual type, then `Другое`, then `Консультация`
   - posts Jira edit form with a valid Customer Request Type
9. `repository.upsert_issue_snapshot`
   - saves the moved issue under stable Jira `issue.id`
   - preserves old and new visible keys as aliases

### flow.login_web

1. `cli.cmd_login_web`
2. `web_session.JiraWebSessionManager.get_cookie_header`
3. if forced or no saved session exists:
   - launch Chromium through Playwright
   - open `JIRA_WEB_LOGIN_URL`
   - fill `.env` credentials
   - save storage state to `JIRA_WEB_STORAGE_STATE`
4. optionally verify cookies against Jira dashboard with `--check`

### flow.web_viewer

1. `cli.cmd_web_viewer`
2. `config.load_config`
3. `db.connect`
4. `db.init_db`
5. `web_viewer.run_web_viewer`
6. `web_viewer.create_app`
   - serves static viewer files from `src/jira_manager/static/`
   - exposes read APIs for latest issues, issue detail, aliases, snapshots, events, stats, and revision
   - exposes SSE `/api/stream` for live database refresh
   - exposes local automation APIs for strategy state, proposed actions, and Codex tasks
7. Browser renders the live table and automation drawer.
8. `Ask Codex` creates an `agent_tasks` row for the selected issue.
9. `automation.run_codex_agent_task` runs `codex exec` in read-only sandbox and asks it for strict JSON.
10. The Codex output is read from a temp output file, validated, and stored with `runner = codex_cli`.
11. `automation.run_local_agent_task` remains available as a manual fallback and stores `runner = local_classifier`.
12. A Codex JSON response can still be submitted manually through the drawer or API.
13. `automation.submit_agent_task_response` validates the response and creates a local `proposed_actions` row for actionable responses.
14. Automation drawer writes only local automation metadata, not Jira.

## Module Index

- `src/jira_manager/config.py`
  Environment and `.env` loading.
- `src/jira_manager/db.py`
  SQLite connection, schema, and legacy `issue_key` schema migration.
- `src/jira_manager/jira_client.py`
  Jira REST API client, including issue search/detail reads, visible project listing, and per-project issue type listing.
- `src/jira_manager/repository.py`
  Database write/read operations for issues and snapshots.
- `src/jira_manager/poller.py`
  Poll and known-issue refresh orchestration, including Jira availability error handling.
- `src/jira_manager/collector_ui.py`
  Rich-based collection cycle, live table, and menu helpers.
- `src/jira_manager/automation.py`
  Registered automation strategies, local proposed actions, Codex task creation, Codex CLI execution, safe local task fallback, and validated agent-response ingestion.
- `src/jira_manager/move_issue.py`
  HTTP-only Jira project move workflow, move form parsing, Customer Request Type handling, and REST verification.
  Target project ids and issue type ids are resolved dynamically from Jira project metadata.
- `src/jira_manager/request_type_rules.py`
  Configurable Customer Request Type classifier for Jira moves.
- `src/jira_manager/web_viewer.py`
  FastAPI app factory, viewer API endpoints, SSE stream, and Uvicorn runner.
- `src/jira_manager/web_session.py`
  Playwright-based Jira web login, saved storage-state cookie extraction, and cookie validation helpers.
- `src/jira_manager/static/`
  Static web viewer frontend.
- `src/jira_manager/cli.py`
  Console commands.

## Stable Artifacts

- `data/jira_manager.sqlite3`
  Local facts and history database.
- `data/jira_web_state.json`
  Local Playwright storage state for Jira web cookies; secret and gitignored.
- `config/request_type_rules.json`
  Editable Customer Request Type fallbacks and keyword rules.
- `docs/WEB_VIEWER.md`
  Web viewer architecture, automation boundary, and Codex task contract.
- `docs/agent/TICKET_RULES.md`
  Durable ticket handling skills.

## Data Model

- `issues`
  One row per stable Jira `issue.id`; stores the latest known state, current visible key, and current Jira availability.
- `issue_keys`
  All observed visible keys for a stable Jira issue, such as `HD-1107772` and later `LOG-2134524`.
- `issue_snapshots`
  Append-only observed states keyed by stable Jira `issue.id`; each row stores the visible key observed at that moment.
  Deduplication uses `state_fingerprint`, so different raw JSON payload shapes do not create duplicate states.
- `issue_events`
  Append-only technical availability events such as `not_found`, `forbidden`, and `refresh_failed`.
- `automation_strategy_states`
  Local enabled/mode state for registered automation strategies.
- `proposed_actions`
  Local pending actions created by strategies or future validated agent responses.
- `agent_tasks`
  Local Codex task prompts, schemas, responses, statuses, runner source, and errors.
