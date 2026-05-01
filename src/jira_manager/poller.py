from __future__ import annotations

from dataclasses import dataclass
import sqlite3

import httpx

from jira_manager.jira_client import JiraClient
from jira_manager.repository import list_known_issue_ids, mark_issue_availability, upsert_issue_snapshot


@dataclass(frozen=True)
class PollResult:
    fetched: int
    new_snapshots: int


@dataclass(frozen=True)
class RefreshKnownResult:
    fetched: int
    new_snapshots: int
    not_found: int
    forbidden: int
    failed: int


def poll_once(conn: sqlite3.Connection, client: JiraClient, jql: str) -> PollResult:
    issues = client.search_issues(jql)
    new_snapshots = 0
    for issue in issues:
        if upsert_issue_snapshot(conn, issue):
            new_snapshots += 1
    return PollResult(fetched=len(issues), new_snapshots=new_snapshots)


def refresh_known_issues(conn: sqlite3.Connection, client: JiraClient) -> RefreshKnownResult:
    fetched = 0
    new_snapshots = 0
    not_found = 0
    forbidden = 0
    failed = 0

    for jira_issue_id in list_known_issue_ids(conn):
        try:
            issue = client.get_issue(jira_issue_id)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 404:
                not_found += 1
                mark_issue_availability(
                    conn,
                    jira_issue_id=jira_issue_id,
                    availability="not_found",
                    http_status=status,
                    message="Jira returned 404 while refreshing known issue.",
                )
                continue
            if status == 403:
                forbidden += 1
                mark_issue_availability(
                    conn,
                    jira_issue_id=jira_issue_id,
                    availability="forbidden",
                    http_status=status,
                    message="Jira returned 403 while refreshing known issue.",
                )
                continue
            failed += 1
            mark_issue_availability(
                conn,
                jira_issue_id=jira_issue_id,
                availability="refresh_failed",
                http_status=status,
                message=f"Jira returned HTTP {status} while refreshing known issue.",
            )
            continue
        except httpx.HTTPError as exc:
            failed += 1
            mark_issue_availability(
                conn,
                jira_issue_id=jira_issue_id,
                availability="refresh_failed",
                message=str(exc),
            )
            continue

        fetched += 1
        if upsert_issue_snapshot(conn, issue):
            new_snapshots += 1

    return RefreshKnownResult(
        fetched=fetched,
        new_snapshots=new_snapshots,
        not_found=not_found,
        forbidden=forbidden,
        failed=failed,
    )
