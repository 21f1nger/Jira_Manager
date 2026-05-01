# Decisions

- Audience: `assistant`, `Hermes`
- Read when: `architecture`, `policy`, `automation changes`
- Canonical for: `durable decisions`

## Product Decisions

- Hermes learns through repo files, not hidden chat context.
- Python tooling is responsible for factual collection and repeatable operations.
- Markdown documents are responsible for agent methodology, safety rules, and ticket handling knowledge.
- SQLite is the first storage backend because it is local, auditable, portable, and enough for early history analysis.
- Jira issue history should be append-only at the snapshot level.
- The latest issue row may be updated for convenience, but raw observed snapshots must remain available.
- Jira `issue.id` is the canonical issue identity because visible issue keys can change when tickets move between projects.
- Visible keys like `HD-1107772` are aliases, not identities; all observed aliases must be preserved.
- Snapshots should store both stable `jira_issue_id` and the observed visible key, so project/key movement remains reconstructable.
- Snapshot deduplication is based on normalized issue state, not raw JSON, because Jira search and issue-detail endpoints can return different payload shapes for the same state.
- Known issues should be refreshable by stable Jira id independently of the intake queue JQL.
- Known issue availability is separate from Jira issue state. A `404`, `403`, or refresh transport error should update availability metadata and event history, not invent a synthetic Jira status.
- Project moves between supported Jira projects can be exposed as a console operation because Jira `issue.id` lets the local database keep one continuous history across changing visible keys.
- Jira project ids should be discovered from `/rest/api/2/project` instead of hardcoded in Python.
- Jira issue type ids should be discovered from target project metadata instead of hardcoded in Python.
- Per-project Customer Request Type selection should be editable through `config/request_type_rules.json`, with Python enforcing the safety order and Jira-valid value checks.
- The web viewer should use the existing Python runtime, FastAPI, Uvicorn, SQLite, and static vanilla JS instead of adding a separate Node frontend stack at this stage.
- Web viewer automation must be code-registered in Python; UI can toggle and request strategies but must not define arbitrary Jira-writing behavior.
- Codex-facing work should be represented as local `agent_tasks` with prompt and response schema before any response becomes executable.
- Codex agent responses must be validated and stored before becoming `proposed_actions`; invalid responses only mark the task failed and must not trigger Jira writes.
- `Ask Codex` should use the local authenticated Codex CLI through `codex exec` with `--sandbox read-only`, `--output-schema`, and `--output-last-message`; the deterministic local Hermes classifier remains a visible fallback, not the default.
- Agent task rows should record the runner source, such as `codex_cli` or `local_classifier`, so operator-facing UI never hides whether a real LLM request happened.

## Safety Decisions

- Routine collection remains read-only toward Jira.
- Project moves are permitted only through the explicit operator command `jira-manager move-issue`.
- `move-issue` must be dry-run by default and must require `--confirm` for the final Jira write.
- Project move automation must preserve or set Customer Request Type when Jira exposes that field. If no confident contextual type is supplied, use the configured target-project fallback.
- Project move automation must not leave Customer Request Type empty or `Нет соответствия`. If the move wizard does not expose the field, automation must verify the moved issue and set a valid request type afterward or fail loudly.
- Contextual Customer Request Type rules are advisory until checked against Jira's valid request-type list; if the exact name is unavailable, the code may use a contained-name match or safe fallback.
- Automated Jira writes outside explicit operator commands require a separate implementation step and explicit safety policy.
- An agent may propose a new rule, but durable rules should be written only after operator confirmation or repeated validated examples.
- Web viewer actions are local-only until a separate approval/execution layer validates `proposed_actions` against durable rules.

## Runtime Decisions

- Use project-local `./uv/uv` on macOS.
- Avoid depending on globally installed Python tools.
- Database initialization may perform local schema migrations when early project schemas are detected.
- Operator-facing macOS launch should use a root `.command` file that delegates to project-local `./uv/uv`.
- Use `rich` for the first live console collector UI; reserve heavier TUI frameworks until navigation/editing requirements become clear.
- Use `issue_events` for technical collector facts that are not Jira issue states.
- Use Playwright only for Jira web-session acquisition and refresh. Do not use it for the project move workflow itself while authenticated HTTP web-actions remain enough.
- Store web-session cookies as Playwright storage state in a gitignored local file instead of writing generated cookie headers into project docs or logs.
- Do not rely on Jira REST `PUT /rest/api/2/issue/{key}` for project moves. It returned HTTP 204 in testing without changing the issue project.
