from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from jira_manager.config import Config
from jira_manager.db import connect, init_db
from jira_manager.repository import upsert_issue_snapshot
from jira_manager.web_viewer import create_app


def _config(db_path: Path) -> Config:
    return Config(
        jira_base_url="https://jira.example.test",
        auth_mode="bearer",
        token="token",
        username=None,
        web_cookie=None,
        web_username=None,
        web_password=None,
        web_login_url="https://jira.example.test/login.jsp",
        web_storage_state_path=db_path.parent / "state.json",
        web_headless=True,
        web_username_selector=None,
        web_password_selector=None,
        web_submit_selector=None,
        web_success_selector=None,
        request_type_rules_path=db_path.parent / "rules.json",
        default_jql="project = HD",
        db_path=db_path,
    )


def _issue() -> dict:
    return {
        "id": "1",
        "key": "HD-1",
        "fields": {
            "project": {"key": "HD"},
            "status": {"name": "Ожидание обработки"},
            "summary": "Viewer issue",
            "assignee": None,
            "reporter": {"displayName": "Operator"},
            "updated": "2026-05-01T10:00:00.000+0300",
        },
    }


def test_web_viewer_issues_and_strategy_api(tmp_path) -> None:
    config = _config(tmp_path / "db.sqlite3")
    with connect(config.db_path) as conn:
        init_db(conn)
        upsert_issue_snapshot(conn, _issue())

    client = TestClient(create_app(config))

    issues = client.get("/api/issues").json()
    strategies = client.get("/api/automation/strategies").json()
    enabled = client.post(
        "/api/automation/strategies/duplicate-title-proposal",
        json={"enabled": True, "mode": "suggest"},
    ).json()
    task = client.post("/api/automation/agent-tasks/codex-classify/1").json()
    local_response = client.post(f"/api/automation/agent-tasks/{task['id']}/run-local").json()
    task = client.post("/api/automation/agent-tasks/codex-classify/1").json()
    response = client.post(
        f"/api/automation/agent-tasks/{task['id']}/response",
        json={
            "response": {
                "confidence": 0.6,
                "action": "ask_operator",
                "reason": "No durable rule matched.",
                "requires_operator_approval": True,
            }
        },
    ).json()
    proposed_actions = client.get("/api/automation/proposed-actions").json()

    assert issues["items"][0]["current_issue_key"] == "HD-1"
    assert {item["id"] for item in strategies["items"]} >= {
        "duplicate-title-proposal",
        "codex-classify-unknown",
    }
    assert enabled["enabled"] is True
    assert task["issue_key"] == "HD-1"
    assert local_response["task"]["status"] == "completed"
    assert local_response["proposed_action"]["action_type"] == "ask_operator"
    assert response["task"]["status"] == "completed"
    assert proposed_actions["items"][0]["action_type"] == "ask_operator"
