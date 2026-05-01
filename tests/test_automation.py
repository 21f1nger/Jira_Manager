from __future__ import annotations

from jira_manager.automation import (
    create_codex_classification_task,
    create_duplicate_title_proposals,
    list_agent_tasks,
    list_proposed_actions,
    list_strategy_states,
    run_local_agent_task,
    set_strategy_enabled,
    submit_agent_task_response,
    supersede_stale_pending_agent_tasks,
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


def _issue_with_status(issue_id: str, key: str, summary: str, status: str) -> dict:
    issue = _issue(issue_id, key, summary)
    issue["fields"]["status"]["name"] = status
    return issue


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


def test_agent_response_creates_proposed_action(tmp_path) -> None:
    with connect(tmp_path / "db.sqlite3") as conn:
        init_db(conn)
        upsert_issue_snapshot(conn, _issue("1", "HD-1", "Move me"))
        task = create_codex_classification_task(conn, jira_issue_id="1")

        result = submit_agent_task_response(
            conn,
            task_id=task["id"],
            response={
                "confidence": 0.82,
                "action": "move_issue",
                "target_project": "LOG",
                "request_type": "Консультация",
                "reason": "Looks like a logistics request.",
                "requires_operator_approval": True,
            },
        )
        actions = list_proposed_actions(conn)
        tasks = list_agent_tasks(conn)

        assert result["task"]["status"] == "completed"
        assert result["proposed_action"]["action_type"] == "move_issue"
        assert actions[0]["payload"]["target_project"] == "LOG"
        assert tasks[0]["response"]["confidence"] == 0.82


def test_invalid_agent_response_marks_task_failed(tmp_path) -> None:
    with connect(tmp_path / "db.sqlite3") as conn:
        init_db(conn)
        upsert_issue_snapshot(conn, _issue("1", "HD-1", "Unknown"))
        task = create_codex_classification_task(conn, jira_issue_id="1")

        try:
            submit_agent_task_response(
                conn,
                task_id=task["id"],
                response={"confidence": 2, "action": "move_issue", "reason": "", "requires_operator_approval": True},
            )
        except ValueError as exc:
            assert "confidence" in str(exc)
        else:
            raise AssertionError("invalid response must fail")

        tasks = list_agent_tasks(conn)
        assert tasks[0]["status"] == "failed"
        assert "confidence" in tasks[0]["error"]


def test_local_agent_completes_closed_issue_without_action(tmp_path) -> None:
    with connect(tmp_path / "db.sqlite3") as conn:
        init_db(conn)
        upsert_issue_snapshot(conn, _issue_with_status("1", "HD-1", "Done", "Закрыто"))
        task = create_codex_classification_task(conn, jira_issue_id="1")

        result = run_local_agent_task(conn, task_id=task["id"])
        actions = list_proposed_actions(conn)

        assert result["task"]["status"] == "completed"
        assert result["task"]["response"]["action"] == "no_action"
        assert result["proposed_action"] is None
        assert actions == []


def test_local_agent_asks_operator_for_unknown_active_issue(tmp_path) -> None:
    with connect(tmp_path / "db.sqlite3") as conn:
        init_db(conn)
        upsert_issue_snapshot(conn, _issue("1", "HD-1", "Unknown active issue"))
        task = create_codex_classification_task(conn, jira_issue_id="1")

        result = run_local_agent_task(conn, task_id=task["id"])
        actions = list_proposed_actions(conn)

        assert result["task"]["status"] == "completed"
        assert result["task"]["response"]["action"] == "ask_operator"
        assert actions[0]["action_type"] == "ask_operator"


def test_newer_completed_task_supersedes_older_pending_task(tmp_path) -> None:
    with connect(tmp_path / "db.sqlite3") as conn:
        init_db(conn)
        upsert_issue_snapshot(conn, _issue("1", "HD-1", "Unknown active issue"))
        old_task = create_codex_classification_task(conn, jira_issue_id="1")
        new_task = create_codex_classification_task(conn, jira_issue_id="1")
        run_local_agent_task(conn, task_id=new_task["id"])

        changed = supersede_stale_pending_agent_tasks(conn)
        tasks = {task["id"]: task for task in list_agent_tasks(conn)}

        assert changed == 1
        assert tasks[old_task["id"]]["status"] == "superseded"
        assert tasks[new_task["id"]]["status"] == "completed"
