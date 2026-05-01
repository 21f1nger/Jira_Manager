from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import sqlite3
import time
from typing import Callable

from rich.align import Align
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from jira_manager.config import Config
from jira_manager.db import connect, init_db
from jira_manager.jira_client import JiraClient
from jira_manager.poller import poll_once, refresh_known_issues
from jira_manager.repository import list_latest_issue_states


@dataclass(frozen=True)
class CollectorCycleResult:
    queue_fetched: int
    known_refreshed: int
    new_snapshots: int
    not_found: int = 0
    forbidden: int = 0
    failed: int = 0
    error: str | None = None


def _short(value: str | None, *, max_length: int) -> str:
    if not value:
        return ""
    value = " ".join(value.split())
    if len(value) <= max_length:
        return value
    return value[: max_length - 1] + "…"


def run_collection_cycle(conn: sqlite3.Connection, client: JiraClient, jql: str) -> CollectorCycleResult:
    new_snapshots = 0
    queue_result = poll_once(conn, client, jql)
    new_snapshots += queue_result.new_snapshots

    refresh_result = refresh_known_issues(conn, client)
    new_snapshots += refresh_result.new_snapshots

    return CollectorCycleResult(
        queue_fetched=queue_result.fetched,
        known_refreshed=refresh_result.fetched,
        new_snapshots=new_snapshots,
        not_found=refresh_result.not_found,
        forbidden=refresh_result.forbidden,
        failed=refresh_result.failed,
    )


def build_issue_table(rows: list[sqlite3.Row]) -> Table:
    table = Table(title="Latest 50 Issue States", expand=True)
    table.add_column("Key", no_wrap=True, style="cyan")
    table.add_column("Project", no_wrap=True)
    table.add_column("Status", no_wrap=True, style="green")
    table.add_column("Avail", no_wrap=True)
    table.add_column("Assignee", no_wrap=True)
    table.add_column("Updated", no_wrap=True)
    table.add_column("Summary", overflow="fold")

    for row in rows:
        table.add_row(
            row["current_issue_key"],
            row["current_project_key"] or "",
            row["current_status"] or "",
            row["current_availability"] or "active",
            _short(row["current_assignee"], max_length=24),
            _short(row["current_updated_at"], max_length=25),
            _short(row["current_summary"], max_length=90),
        )

    if not rows:
        table.add_row("-", "-", "-", "-", "-", "-", "No issues saved yet.")
    return table


def build_collector_screen(
    conn: sqlite3.Connection,
    *,
    limit: int,
    interval: int,
    last_result: CollectorCycleResult | None,
    next_run_at: float | None,
) -> Group:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = list_latest_issue_states(conn, limit=limit)
    if last_result is None:
        status = "Waiting for first collection cycle."
    elif last_result.error:
        status = f"Last cycle error: {last_result.error}"
    else:
        status = (
            f"Queue fetched: {last_result.queue_fetched}; "
            f"known refreshed: {last_result.known_refreshed}; "
            f"new snapshots: {last_result.new_snapshots}; "
            f"not found: {last_result.not_found}; "
            f"forbidden: {last_result.forbidden}; "
            f"failed: {last_result.failed}"
        )

    if next_run_at is None:
        countdown = "running now"
    else:
        countdown = f"{max(0, int(next_run_at - time.monotonic()))}s"

    header = Panel(
        Align.left(
            Text.from_markup(
                f"[bold]Jira Manager Collector[/bold]\n"
                f"UTC: {now}\n"
                f"Interval: {interval}s | Next run: {countdown}\n"
                f"{status}\n"
                f"Press Ctrl+C to stop."
            )
        ),
        title="Collector",
        border_style="blue",
    )
    return Group(header, build_issue_table(rows))


def show_latest_table(config: Config, *, limit: int, console: Console | None = None) -> None:
    console = console or Console()
    with connect(config.db_path) as conn:
        init_db(conn)
        console.print(build_issue_table(list_latest_issue_states(conn, limit=limit)))


def run_once_with_table(config: Config, *, limit: int, console: Console | None = None) -> CollectorCycleResult:
    console = console or Console()
    with connect(config.db_path) as conn:
        init_db(conn)
        result = run_collection_cycle(conn, JiraClient(config), config.default_jql)
        console.print(build_collector_screen(conn, limit=limit, interval=0, last_result=result, next_run_at=None))
        return result


def run_auto_collector(
    config: Config,
    *,
    interval: int,
    limit: int,
    console: Console | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    console = console or Console()
    with connect(config.db_path) as conn:
        init_db(conn)
        client = JiraClient(config)
        last_result: CollectorCycleResult | None = None
        next_run_at: float | None = None
        with Live(
            build_collector_screen(
                conn,
                limit=limit,
                interval=interval,
                last_result=last_result,
                next_run_at=next_run_at,
            ),
            console=console,
            refresh_per_second=4,
            screen=False,
        ) as live:
            while True:
                try:
                    last_result = run_collection_cycle(conn, client, config.default_jql)
                except Exception as exc:  # noqa: BLE001 - keep long-running collector visible.
                    last_result = CollectorCycleResult(
                        queue_fetched=0,
                        known_refreshed=0,
                        new_snapshots=0,
                        error=str(exc),
                    )
                next_run_at = time.monotonic() + interval
                while time.monotonic() < next_run_at:
                    live.update(
                        build_collector_screen(
                            conn,
                            limit=limit,
                            interval=interval,
                            last_result=last_result,
                            next_run_at=next_run_at,
                        )
                    )
                    sleep(min(1.0, max(0.0, next_run_at - time.monotonic())))
