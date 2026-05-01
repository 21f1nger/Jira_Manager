from __future__ import annotations

from importlib.resources import files
from pathlib import Path
import asyncio
import json
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from jira_manager.automation import (
    create_codex_classification_task,
    create_duplicate_title_proposals,
    list_agent_tasks,
    list_proposed_actions,
    list_strategy_states,
    run_codex_agent_task,
    run_local_agent_task,
    set_strategy_enabled,
    submit_agent_task_response,
)
from jira_manager.config import Config
from jira_manager.db import connect, init_db
from jira_manager.repository import (
    database_revision,
    get_issue_row,
    issue_stats,
    list_issue_events,
    list_issue_keys,
    list_issue_snapshots,
    list_latest_issue_states,
)


class StrategyStatePayload(BaseModel):
    enabled: bool
    mode: str | None = None


class AgentTaskResponsePayload(BaseModel):
    response: dict[str, Any]


def _row_to_dict(row: Any) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


def _json_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def create_app(config: Config) -> FastAPI:
    static_dir = files("jira_manager").joinpath("static")
    app = FastAPI(title="Jira Manager Viewer")
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    def read_db(callback):
        with connect(config.db_path) as conn:
            init_db(conn)
            return callback(conn)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(str(static_dir.joinpath("viewer.html")))

    @app.get("/api/issues")
    def issues(limit: int = 50) -> dict[str, Any]:
        safe_limit = max(1, min(limit, 500))
        return read_db(
            lambda conn: {
                "items": [_row_to_dict(row) for row in list_latest_issue_states(conn, limit=safe_limit)]
            }
        )

    @app.get("/api/issues/{jira_issue_id}")
    def issue(jira_issue_id: str) -> dict[str, Any]:
        def query(conn):
            row = get_issue_row(conn, jira_issue_id)
            if row is None:
                raise HTTPException(status_code=404, detail="Issue not found")
            item = _row_to_dict(row)
            try:
                item["raw"] = json.loads(item.pop("raw_json"))
            except json.JSONDecodeError:
                item["raw"] = {}
            return item

        return read_db(query)

    @app.get("/api/issues/{jira_issue_id}/keys")
    def issue_keys(jira_issue_id: str) -> dict[str, Any]:
        return read_db(
            lambda conn: {"items": [_row_to_dict(row) for row in list_issue_keys(conn, jira_issue_id)]}
        )

    @app.get("/api/issues/{jira_issue_id}/snapshots")
    def snapshots(jira_issue_id: str, limit: int = 100) -> dict[str, Any]:
        safe_limit = max(1, min(limit, 500))
        return read_db(
            lambda conn: {
                "items": [
                    {
                        **{key: row[key] for key in row.keys() if key != "raw_json"},
                        "raw": json.loads(row["raw_json"]),
                    }
                    for row in list_issue_snapshots(conn, jira_issue_id, limit=safe_limit)
                ]
            }
        )

    @app.get("/api/issues/{jira_issue_id}/events")
    def events(jira_issue_id: str, limit: int = 100) -> dict[str, Any]:
        safe_limit = max(1, min(limit, 500))
        return read_db(
            lambda conn: {
                "items": [
                    {
                        **{key: row[key] for key in row.keys() if key != "raw_json"},
                        "raw": json.loads(row["raw_json"]),
                    }
                    for row in list_issue_events(conn, jira_issue_id, limit=safe_limit)
                ]
            }
        )

    @app.get("/api/stats")
    def stats() -> dict[str, Any]:
        return read_db(issue_stats)

    @app.get("/api/revision")
    def revision() -> dict[str, Any]:
        return read_db(database_revision)

    @app.get("/api/automation/strategies")
    def strategies() -> dict[str, Any]:
        return read_db(lambda conn: {"items": list_strategy_states(conn)})

    @app.post("/api/automation/strategies/{strategy_id}")
    def update_strategy(strategy_id: str, payload: StrategyStatePayload) -> dict[str, Any]:
        def update(conn):
            try:
                return set_strategy_enabled(
                    conn,
                    strategy_id=strategy_id,
                    enabled=payload.enabled,
                    mode=payload.mode,
                )
            except KeyError as exc:
                raise HTTPException(status_code=404, detail="Strategy not found") from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        return read_db(update)

    @app.post("/api/automation/strategies/duplicate-title-proposal/dry-run")
    def duplicate_title_dry_run(limit: int = 20) -> dict[str, Any]:
        safe_limit = max(1, min(limit, 100))
        return read_db(
            lambda conn: {
                "items": create_duplicate_title_proposals(conn, limit=safe_limit),
            }
        )

    @app.get("/api/automation/proposed-actions")
    def proposed_actions(limit: int = 50) -> dict[str, Any]:
        safe_limit = max(1, min(limit, 200))
        return read_db(lambda conn: {"items": list_proposed_actions(conn, limit=safe_limit)})

    @app.post("/api/automation/agent-tasks/codex-classify/{jira_issue_id}")
    def create_codex_task(jira_issue_id: str) -> dict[str, Any]:
        def create(conn):
            try:
                return create_codex_classification_task(conn, jira_issue_id=jira_issue_id)
            except KeyError as exc:
                raise HTTPException(status_code=404, detail="Issue not found") from exc

        return read_db(create)

    @app.get("/api/automation/agent-tasks")
    def agent_tasks(limit: int = 50) -> dict[str, Any]:
        safe_limit = max(1, min(limit, 200))
        return read_db(lambda conn: {"items": list_agent_tasks(conn, limit=safe_limit)})

    @app.post("/api/automation/agent-tasks/{task_id}/response")
    def submit_agent_response(task_id: int, payload: AgentTaskResponsePayload) -> dict[str, Any]:
        def submit(conn):
            try:
                return submit_agent_task_response(conn, task_id=task_id, response=payload.response)
            except KeyError as exc:
                raise HTTPException(status_code=404, detail="Agent task not found") from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        return read_db(submit)

    @app.post("/api/automation/agent-tasks/{task_id}/run-local")
    def run_local_agent(task_id: int) -> dict[str, Any]:
        def run(conn):
            try:
                return run_local_agent_task(conn, task_id=task_id)
            except KeyError as exc:
                raise HTTPException(status_code=404, detail="Agent task not found") from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        return read_db(run)

    @app.post("/api/automation/agent-tasks/{task_id}/run-codex")
    def run_codex_agent(task_id: int) -> dict[str, Any]:
        def run(conn):
            try:
                return run_codex_agent_task(conn, task_id=task_id, project_dir=Path.cwd())
            except KeyError as exc:
                raise HTTPException(status_code=404, detail="Agent task not found") from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        return read_db(run)

    @app.get("/api/stream")
    async def stream() -> StreamingResponse:
        async def generator():
            last_revision: dict[str, Any] | None = None
            while True:
                current_revision = read_db(database_revision)
                if current_revision != last_revision:
                    yield _json_sse("revision", current_revision)
                    last_revision = current_revision
                await asyncio.sleep(2)

        return StreamingResponse(generator(), media_type="text/event-stream")

    return app


def run_web_viewer(config: Config, *, host: str, port: int, reload: bool = False) -> None:
    import uvicorn

    if reload:
        # reload requires import string; use factory mode and pass config through module-level fallback is not worth it here.
        raise RuntimeError("Reload mode is not supported yet for the configured app factory.")
    app = create_app(config)
    uvicorn.run(app, host=host, port=port, log_level="info")
