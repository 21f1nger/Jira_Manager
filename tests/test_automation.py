from __future__ import annotations

from jira_manager.automation import (
    create_codex_classification_task,
    create_duplicate_title_proposals,
    list_agent_tasks,
    list_proposed_actions,
    list_strategy_states,
    set_strategy_enabled,
)
from jira_manager.db import connect, init_db
from jira_manager.repository import upsert_issue_snapshot


def _issue(issue_id: str, key: str, summary: str) -> dict:
    return {
        "id": issue_id,
        "key": key,
        "fields": {
            "project": {"key": "HD"},
            "status": {"name": "Ожидание обработки"},
            "summary": summary,
            "assignee": None,
            "reporter": {"displayName": "Operator"},
            "updated": "2026-05-01T10:00:00.000+0300",
        },
    }


def test_strategy_state_can_be_enabled(tmp_path) -> None:
    with connect(tmp_path / "db.sqlite3") as conn:
        init_db(conn)

        states = list_strategy_states(conn)
        updated = set_strategy_enabled(conn, strategy_id="duplicate-title-proposal", enabled=True)

        assert {state["id"] for state in states} >= {"duplicate-title-proposal", "codex-classify-unknown"}
        assert updated["enabled"] is True
        assert updated["mode"] == "suggest"


def test_duplicate_title_strategy_creates_proposed_actions(tmp_path) -> None:
    with connect(tmp_path / "db.sqlite3") as conn:
        init_db(conn)
        upsert_issue_snapshot(conn, _issue("1", "HD-1", "Same title"))
        upsert_issue_snapshot(conn, _issue("2", "HD-2", "Same title"))

        proposals = create_duplicate_title_proposals(conn)
        stored = list_proposed_actions(conn)

        assert len(proposals) == 2
        assert len(stored) == 2
        assert stored[0]["action_type"] == "review_duplicate_title"


def test_codex_classification_task_has_schema(tmp_path) -> None:
    with connect(tmp_path / "db.sqlite3") as conn:
        init_db(conn)
        upsert_issue_snapshot(conn, _issue("1", "HD-1", "Unknown title"))

        task = create_codex_classification_task(conn, jira_issue_id="1")
        tasks = list_agent_tasks(conn)

        assert task["status"] == "pending"
        assert task["response_schema"]["required"] == [
            "confidence",
            "action",
            "reason",
            "requires_operator_approval",
        ]
        assert tasks[0]["issue_key"] == "HD-1"
