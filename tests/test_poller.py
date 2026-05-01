from __future__ import annotations

import sqlite3

import httpx

from jira_manager.db import init_db
from jira_manager.poller import refresh_known_issues
from jira_manager.repository import upsert_issue_snapshot


def make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


class FakeClient:
    def get_issue(self, issue_id_or_key: str) -> dict:
        if issue_id_or_key == "10001":
            request = httpx.Request("GET", "https://jira.example/rest/api/2/issue/10001")
            response = httpx.Response(404, request=request)
            raise httpx.HTTPStatusError("not found", request=request, response=response)
        return {
            "id": issue_id_or_key,
            "key": "HD-2",
            "fields": {
                "project": {"key": "HD"},
                "status": {"name": "В очереди"},
                "summary": "Still exists",
                "assignee": None,
                "reporter": {"displayName": "Reporter"},
                "updated": "2026-04-30T12:30:00.000+0300",
            },
        }


def test_refresh_known_marks_404_and_continues() -> None:
    conn = make_conn()
    init_db(conn)
    upsert_issue_snapshot(
        conn,
        {
            "id": "10001",
            "key": "HD-1",
            "fields": {
                "project": {"key": "HD"},
                "status": {"name": "Ожидание обработки"},
                "summary": "Deleted later",
                "assignee": None,
                "reporter": {"displayName": "Reporter"},
                "updated": "2026-04-30T12:00:00.000+0300",
            },
        },
    )
    upsert_issue_snapshot(
        conn,
        {
            "id": "10002",
            "key": "HD-2",
            "fields": {
                "project": {"key": "HD"},
                "status": {"name": "Ожидание обработки"},
                "summary": "Still exists",
                "assignee": None,
                "reporter": {"displayName": "Reporter"},
                "updated": "2026-04-30T12:00:00.000+0300",
            },
        },
    )

    result = refresh_known_issues(conn, FakeClient())  # type: ignore[arg-type]

    assert result.fetched == 1
    assert result.new_snapshots == 1
    assert result.not_found == 1
    assert result.forbidden == 0
    assert result.failed == 0

    deleted = conn.execute("SELECT * FROM issues WHERE jira_issue_id = '10001'").fetchone()
    assert deleted["current_availability"] == "not_found"
    assert deleted["current_status"] == "Ожидание обработки"

    active = conn.execute("SELECT * FROM issues WHERE jira_issue_id = '10002'").fetchone()
    assert active["current_availability"] == "active"
    assert active["current_status"] == "В очереди"
