from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
import json
import sqlite3


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _display_name(value: dict[str, Any] | None) -> str | None:
    if not value:
        return None
    return value.get("displayName") or value.get("name")


def _issue_parts(issue: dict[str, Any]) -> dict[str, Any]:
    fields = issue.get("fields") or {}
    project = fields.get("project") or {}
    status = fields.get("status") or {}
    parts = {
        "jira_issue_id": issue.get("id"),
        "issue_key": issue.get("key"),
        "project_key": project.get("key"),
        "status_name": status.get("name"),
        "summary": fields.get("summary"),
        "assignee": _display_name(fields.get("assignee")),
        "reporter": _display_name(fields.get("reporter")),
        "jira_updated_at": fields.get("updated"),
        "raw_json": json.dumps(issue, ensure_ascii=False, sort_keys=True),
    }
    parts["state_fingerprint"] = "|".join(
        parts[key] or ""
        for key in (
            "jira_issue_id",
            "issue_key",
            "project_key",
            "status_name",
            "summary",
            "assignee",
            "reporter",
            "jira_updated_at",
        )
    )
    return parts


def upsert_issue_snapshot(conn: sqlite3.Connection, issue: dict[str, Any]) -> bool:
    observed_at = utc_now()
    parts = _issue_parts(issue)
    if not parts["issue_key"]:
        raise ValueError("Jira issue payload has no key.")
    if not parts["jira_issue_id"]:
        raise ValueError("Jira issue payload has no stable id.")

    conn.execute(
        """
        INSERT INTO issues (
            jira_issue_id, current_issue_key, first_seen_at, last_seen_at,
            current_project_key, current_status, current_summary,
            current_assignee, current_reporter, current_updated_at,
            current_availability, availability_checked_at, availability_error,
            raw_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(jira_issue_id) DO UPDATE SET
            current_issue_key = excluded.current_issue_key,
            last_seen_at = excluded.last_seen_at,
            current_project_key = excluded.current_project_key,
            current_status = excluded.current_status,
            current_summary = excluded.current_summary,
            current_assignee = excluded.current_assignee,
            current_reporter = excluded.current_reporter,
            current_updated_at = excluded.current_updated_at,
            current_availability = excluded.current_availability,
            availability_checked_at = excluded.availability_checked_at,
            availability_error = excluded.availability_error,
            raw_json = excluded.raw_json
        """,
        (
            parts["jira_issue_id"],
            parts["issue_key"],
            observed_at,
            observed_at,
            parts["project_key"],
            parts["status_name"],
            parts["summary"],
            parts["assignee"],
            parts["reporter"],
            parts["jira_updated_at"],
            "active",
            observed_at,
            None,
            parts["raw_json"],
        ),
    )
    conn.execute(
        """
        INSERT INTO issue_keys (jira_issue_id, issue_key, first_seen_at, last_seen_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(jira_issue_id, issue_key) DO UPDATE SET
            last_seen_at = excluded.last_seen_at
        """,
        (
            parts["jira_issue_id"],
            parts["issue_key"],
            observed_at,
            observed_at,
        ),
    )
    cursor = conn.execute(
        """
        INSERT OR IGNORE INTO issue_snapshots (
            jira_issue_id, observed_issue_key, observed_at, project_key,
            status_name, summary, assignee, reporter, jira_updated_at,
            state_fingerprint, raw_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            parts["jira_issue_id"],
            parts["issue_key"],
            observed_at,
            parts["project_key"],
            parts["status_name"],
            parts["summary"],
            parts["assignee"],
            parts["reporter"],
            parts["jira_updated_at"],
            parts["state_fingerprint"],
            parts["raw_json"],
        ),
    )
    conn.commit()
    return cursor.rowcount > 0


def record_issue_event(
    conn: sqlite3.Connection,
    *,
    jira_issue_id: str,
    event_type: str,
    issue_key: str | None = None,
    http_status: int | None = None,
    message: str | None = None,
    raw: dict[str, Any] | None = None,
) -> bool:
    observed_at = utc_now()
    raw_json = json.dumps(raw or {}, ensure_ascii=False, sort_keys=True)
    event_fingerprint = "|".join(
        str(value or "")
        for value in (
            jira_issue_id,
            event_type,
            issue_key,
            http_status,
            message,
        )
    )
    cursor = conn.execute(
        """
        INSERT OR IGNORE INTO issue_events (
            jira_issue_id, event_type, observed_at, issue_key, http_status,
            message, event_fingerprint, raw_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            jira_issue_id,
            event_type,
            observed_at,
            issue_key,
            http_status,
            message,
            event_fingerprint,
            raw_json,
        ),
    )
    conn.commit()
    return cursor.rowcount > 0


def mark_issue_availability(
    conn: sqlite3.Connection,
    *,
    jira_issue_id: str,
    availability: str,
    http_status: int | None = None,
    message: str | None = None,
) -> bool:
    checked_at = utc_now()
    cursor = conn.execute(
        """
        UPDATE issues
        SET current_availability = ?,
            availability_checked_at = ?,
            availability_error = ?
        WHERE jira_issue_id = ?
        """,
        (
            availability,
            checked_at,
            message,
            jira_issue_id,
        ),
    )
    if cursor.rowcount == 0:
        conn.commit()
        return False
    record_issue_event(
        conn,
        jira_issue_id=jira_issue_id,
        event_type=availability,
        issue_key=None,
        http_status=http_status,
        message=message,
        raw={"availability": availability, "http_status": http_status, "message": message},
    )
    return True


def list_issues(conn: sqlite3.Connection, *, limit: int) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """
            SELECT jira_issue_id, current_issue_key, current_status, current_project_key, current_summary,
                   current_assignee, current_reporter, current_updated_at, last_seen_at,
                   current_availability, availability_checked_at, availability_error
            FROM issues
            ORDER BY last_seen_at DESC
            LIMIT ?
            """,
            (limit,),
        )
    )


def list_latest_issue_states(conn: sqlite3.Connection, *, limit: int) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """
            SELECT
                jira_issue_id,
                current_issue_key,
                current_project_key,
                current_status,
                current_summary,
                current_assignee,
                current_reporter,
                current_updated_at,
                last_seen_at,
                current_availability,
                availability_checked_at,
                availability_error
            FROM issues
            ORDER BY last_seen_at DESC, current_updated_at DESC, current_issue_key ASC
            LIMIT ?
            """,
            (limit,),
        )
    )


def list_known_issue_ids(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        """
        SELECT jira_issue_id
        FROM issues
        ORDER BY last_seen_at ASC, jira_issue_id ASC
        """
    )
    return [row["jira_issue_id"] for row in rows]


def list_issue_keys(conn: sqlite3.Connection, jira_issue_id: str) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """
            SELECT issue_key, first_seen_at, last_seen_at
            FROM issue_keys
            WHERE jira_issue_id = ?
            ORDER BY first_seen_at ASC, issue_key ASC
            """,
            (jira_issue_id,),
        )
    )


def get_issue_row(conn: sqlite3.Connection, jira_issue_id: str) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT
            jira_issue_id,
            current_issue_key,
            first_seen_at,
            last_seen_at,
            current_project_key,
            current_status,
            current_summary,
            current_assignee,
            current_reporter,
            current_updated_at,
            current_availability,
            availability_checked_at,
            availability_error,
            raw_json
        FROM issues
        WHERE jira_issue_id = ?
        """,
        (jira_issue_id,),
    ).fetchone()


def list_issue_snapshots(conn: sqlite3.Connection, jira_issue_id: str, *, limit: int = 100) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """
            SELECT
                id,
                jira_issue_id,
                observed_issue_key,
                observed_at,
                project_key,
                status_name,
                summary,
                assignee,
                reporter,
                jira_updated_at,
                raw_json
            FROM issue_snapshots
            WHERE jira_issue_id = ?
            ORDER BY observed_at DESC, id DESC
            LIMIT ?
            """,
            (jira_issue_id, limit),
        )
    )


def list_issue_events(conn: sqlite3.Connection, jira_issue_id: str, *, limit: int = 100) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """
            SELECT
                id,
                jira_issue_id,
                event_type,
                observed_at,
                issue_key,
                http_status,
                message,
                raw_json
            FROM issue_events
            WHERE jira_issue_id = ?
            ORDER BY observed_at DESC, id DESC
            LIMIT ?
            """,
            (jira_issue_id, limit),
        )
    )


def issue_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    def grouped(column: str) -> list[dict[str, Any]]:
        return [
            {"name": row["name"] or "-", "count": row["count"]}
            for row in conn.execute(
                f"""
                SELECT COALESCE({column}, '-') AS name, COUNT(*) AS count
                FROM issues
                GROUP BY COALESCE({column}, '-')
                ORDER BY count DESC, name ASC
                """
            )
        ]

    totals = conn.execute(
        """
        SELECT
            COUNT(*) AS issues,
            (SELECT COUNT(*) FROM issue_snapshots) AS snapshots,
            (SELECT COUNT(*) FROM issue_events) AS events,
            (SELECT COUNT(*) FROM proposed_actions WHERE status = 'pending') AS pending_actions,
            (SELECT COUNT(*) FROM agent_tasks WHERE status = 'pending') AS pending_agent_tasks,
            MAX(last_seen_at) AS last_seen_at
        FROM issues
        """
    ).fetchone()
    return {
        "totals": dict(totals) if totals else {},
        "by_project": grouped("current_project_key"),
        "by_status": grouped("current_status"),
        "by_availability": grouped("current_availability"),
    }


def database_revision(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS issue_count,
            COALESCE(MAX(last_seen_at), '') AS last_seen_at,
            (SELECT COUNT(*) FROM issue_snapshots) AS snapshot_count,
            (SELECT COALESCE(MAX(observed_at), '') FROM issue_snapshots) AS last_snapshot_at,
            (SELECT COUNT(*) FROM proposed_actions) AS proposed_action_count,
            (SELECT COUNT(*) FROM agent_tasks) AS agent_task_count
        FROM issues
        """
    ).fetchone()
    return dict(row) if row else {}
