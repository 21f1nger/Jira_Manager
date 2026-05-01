from __future__ import annotations

from jira_manager.db import init_db
from jira_manager.repository import (
    list_issue_keys,
    list_issues,
    list_known_issue_ids,
    mark_issue_availability,
    upsert_issue_snapshot,
)
import sqlite3


def make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


def test_upsert_issue_snapshot() -> None:
    conn = make_conn()
    init_db(conn)
    issue = {
        "id": "10001",
        "key": "HD-1",
        "fields": {
            "project": {"key": "HD"},
            "status": {"name": "ОЖИДАНИЕ ОБРАБОТКИ"},
            "summary": "Test issue",
            "assignee": {"displayName": "Agent"},
            "reporter": {"displayName": "Reporter"},
            "updated": "2026-04-30T12:00:00.000+0300",
        },
    }

    assert upsert_issue_snapshot(conn, issue) is True
    assert upsert_issue_snapshot(conn, issue) is False

    rows = list_issues(conn, limit=10)
    assert len(rows) == 1
    assert rows[0]["jira_issue_id"] == "10001"
    assert rows[0]["current_issue_key"] == "HD-1"
    assert rows[0]["current_availability"] == "active"

    aliases = list_issue_keys(conn, "10001")
    assert [row["issue_key"] for row in aliases] == ["HD-1"]
    assert list_known_issue_ids(conn) == ["10001"]


def test_issue_key_change_keeps_one_logical_issue() -> None:
    conn = make_conn()
    init_db(conn)
    first_issue = {
        "id": "10001",
        "key": "HD-1",
        "fields": {
            "project": {"key": "HD"},
            "status": {"name": "ОЖИДАНИЕ ОБРАБОТКИ"},
            "summary": "Moved issue",
            "assignee": None,
            "reporter": {"displayName": "Reporter"},
            "updated": "2026-04-30T12:00:00.000+0300",
        },
    }
    moved_issue = {
        "id": "10001",
        "key": "LOG-2",
        "fields": {
            "project": {"key": "LOG"},
            "status": {"name": "В очереди"},
            "summary": "Moved issue",
            "assignee": {"displayName": "Agent"},
            "reporter": {"displayName": "Reporter"},
            "updated": "2026-04-30T12:30:00.000+0300",
        },
    }

    assert upsert_issue_snapshot(conn, first_issue) is True
    assert upsert_issue_snapshot(conn, moved_issue) is True

    rows = list_issues(conn, limit=10)
    assert len(rows) == 1
    assert rows[0]["jira_issue_id"] == "10001"
    assert rows[0]["current_issue_key"] == "LOG-2"
    assert rows[0]["current_project_key"] == "LOG"

    aliases = list_issue_keys(conn, "10001")
    assert [row["issue_key"] for row in aliases] == ["HD-1", "LOG-2"]

    snapshot_count = conn.execute("SELECT count(*) FROM issue_snapshots").fetchone()[0]
    assert snapshot_count == 2


def test_snapshot_dedup_ignores_raw_json_shape_for_same_state() -> None:
    conn = make_conn()
    init_db(conn)
    issue = {
        "id": "10001",
        "key": "HD-1",
        "fields": {
            "project": {"key": "HD"},
            "status": {"name": "Ожидание обработки"},
            "summary": "Same state",
            "assignee": None,
            "reporter": {"displayName": "Reporter"},
            "updated": "2026-04-30T12:00:00.000+0300",
        },
    }
    issue_with_more_raw_data = {
        **issue,
        "expand": "renderedFields,names,schema",
        "fields": {
            **issue["fields"],
            "description": "More detailed payload from get issue.",
        },
    }

    assert upsert_issue_snapshot(conn, issue) is True
    assert upsert_issue_snapshot(conn, issue_with_more_raw_data) is False

    snapshot_count = conn.execute("SELECT count(*) FROM issue_snapshots").fetchone()[0]
    assert snapshot_count == 1


def test_init_db_migrates_legacy_issue_key_schema() -> None:
    conn = make_conn()
    conn.executescript(
        """
        CREATE TABLE issues (
            issue_key TEXT PRIMARY KEY,
            issue_id TEXT,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            current_project_key TEXT,
            current_status TEXT,
            current_summary TEXT,
            current_assignee TEXT,
            current_reporter TEXT,
            current_updated_at TEXT,
            raw_json TEXT NOT NULL
        );
        CREATE TABLE issue_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            issue_key TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            project_key TEXT,
            status_name TEXT,
            summary TEXT,
            assignee TEXT,
            reporter TEXT,
            jira_updated_at TEXT,
            raw_json TEXT NOT NULL,
            UNIQUE(issue_key, project_key, status_name, jira_updated_at, raw_json)
        );
        INSERT INTO issues VALUES (
            'HD-1', '10001', '2026-04-30T10:00:00+00:00',
            '2026-04-30T10:00:00+00:00', 'HD', 'Ожидание обработки',
            'Legacy issue', NULL, 'Reporter',
            '2026-04-30T12:00:00.000+0300', '{}'
        );
        INSERT INTO issue_snapshots (
            issue_key, observed_at, project_key, status_name, summary,
            assignee, reporter, jira_updated_at, raw_json
        )
        VALUES (
            'HD-1', '2026-04-30T10:00:00+00:00', 'HD',
            'Ожидание обработки', 'Legacy issue', NULL, 'Reporter',
            '2026-04-30T12:00:00.000+0300', '{}'
        );
        """
    )

    init_db(conn)

    issue = conn.execute("SELECT * FROM issues").fetchone()
    assert issue["jira_issue_id"] == "10001"
    assert issue["current_issue_key"] == "HD-1"

    aliases = list_issue_keys(conn, "10001")
    assert [row["issue_key"] for row in aliases] == ["HD-1"]

    snapshot = conn.execute("SELECT * FROM issue_snapshots").fetchone()
    assert snapshot["jira_issue_id"] == "10001"
    assert snapshot["observed_issue_key"] == "HD-1"


def test_mark_issue_availability_records_event_without_snapshot() -> None:
    conn = make_conn()
    init_db(conn)
    issue = {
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
    }
    upsert_issue_snapshot(conn, issue)

    assert mark_issue_availability(
        conn,
        jira_issue_id="10001",
        availability="not_found",
        http_status=404,
        message="Jira returned 404 while refreshing known issue.",
    )

    row = list_issues(conn, limit=1)[0]
    assert row["current_availability"] == "not_found"
    assert row["availability_error"] == "Jira returned 404 while refreshing known issue."
    assert conn.execute("SELECT count(*) FROM issue_snapshots").fetchone()[0] == 1

    event = conn.execute("SELECT * FROM issue_events").fetchone()
    assert event["jira_issue_id"] == "10001"
    assert event["event_type"] == "not_found"
    assert event["http_status"] == 404
