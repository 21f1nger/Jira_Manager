from __future__ import annotations

import argparse
import json
import time
from rich.console import Console

from jira_manager.collector_ui import run_auto_collector, run_once_with_table, show_latest_table
from jira_manager.config import load_config
from jira_manager.db import connect, init_db
from jira_manager.jira_client import JiraClient
from jira_manager.move_issue import JiraMoveError, JiraWebMoveClient
from jira_manager.poller import poll_once, refresh_known_issues
from jira_manager.repository import list_issues, upsert_issue_snapshot
from jira_manager.web_session import JiraWebSessionError, JiraWebSessionManager, jira_cookie_is_accepted
from jira_manager.web_viewer import run_web_viewer


def _add_common_jql(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--jql", help="Jira JQL query. Defaults to JIRA_DEFAULT_JQL.")


def cmd_init_db(_args: argparse.Namespace) -> None:
    config = load_config()
    with connect(config.db_path) as conn:
        init_db(conn)
    print(f"Initialized database: {config.db_path}")


def cmd_poll_once(args: argparse.Namespace) -> None:
    config = load_config()
    with connect(config.db_path) as conn:
        init_db(conn)
        result = poll_once(conn, JiraClient(config), args.jql or config.default_jql)
    print(f"Fetched issues: {result.fetched}; new snapshots: {result.new_snapshots}")


def cmd_watch(args: argparse.Namespace) -> None:
    config = load_config()
    with connect(config.db_path) as conn:
        init_db(conn)
        client = JiraClient(config)
        jql = args.jql or config.default_jql
        print(f"Watching Jira every {args.interval}s")
        while True:
            result = poll_once(conn, client, jql)
            print(f"Fetched issues: {result.fetched}; new snapshots: {result.new_snapshots}")
            time.sleep(args.interval)


def cmd_list_issues(args: argparse.Namespace) -> None:
    config = load_config()
    with connect(config.db_path) as conn:
        init_db(conn)
        rows = list_issues(conn, limit=args.limit)
    for row in rows:
        availability = row["current_availability"] or "active"
        availability_suffix = "" if availability == "active" else f" | {availability}"
        print(
            f"{row['current_issue_key']} | {row['current_status']} | "
            f"{row['current_project_key']}{availability_suffix} | {row['current_summary']}"
        )


def cmd_fetch_issue(args: argparse.Namespace) -> None:
    config = load_config()
    issue = JiraClient(config).get_issue(args.issue_id_or_key)
    with connect(config.db_path) as conn:
        init_db(conn)
        inserted = upsert_issue_snapshot(conn, issue)
    if args.json:
        print(json.dumps(issue, ensure_ascii=False, indent=2))
    print(f"Saved {args.issue_id_or_key}; new snapshot: {inserted}")


def cmd_list_projects(args: argparse.Namespace) -> None:
    config = load_config()
    projects = JiraClient(config).list_projects()
    projects = sorted(projects, key=lambda item: str(item.get("key") or ""))
    for project in projects[: args.limit if args.limit else None]:
        print(
            f"{project.get('key')} | {project.get('id')} | "
            f"{project.get('projectTypeKey') or '-'} | {project.get('name')}"
        )


def cmd_list_issue_types(args: argparse.Namespace) -> None:
    config = load_config()
    issue_types = JiraClient(config).list_project_issue_types(args.project)
    for issue_type in issue_types:
        subtask = "subtask" if issue_type.get("subtask") else "standard"
        print(f"{issue_type.get('name')} | {issue_type.get('id')} | {subtask}")


def cmd_refresh_known(_args: argparse.Namespace) -> None:
    config = load_config()
    client = JiraClient(config)
    with connect(config.db_path) as conn:
        init_db(conn)
        result = refresh_known_issues(conn, client)
    print(
        f"Refreshed known issues: {result.fetched}; "
        f"new snapshots: {result.new_snapshots}; "
        f"not found: {result.not_found}; "
        f"forbidden: {result.forbidden}; "
        f"failed: {result.failed}"
    )


def cmd_collect_once(args: argparse.Namespace) -> None:
    config = load_config()
    run_once_with_table(config, limit=args.limit)


def cmd_collect_auto(args: argparse.Namespace) -> None:
    config = load_config()
    try:
        run_auto_collector(config, interval=args.interval, limit=args.limit)
    except KeyboardInterrupt:
        Console().print("\n[yellow]Collector stopped.[/yellow]")


def cmd_web_viewer(args: argparse.Namespace) -> None:
    config = load_config()
    with connect(config.db_path) as conn:
        init_db(conn)
    print(f"Starting Jira Manager web viewer: http://{args.host}:{args.port}")
    run_web_viewer(config, host=args.host, port=args.port)


def cmd_menu(_args: argparse.Namespace) -> None:
    console = Console()
    config = load_config()
    while True:
        console.print()
        console.print("[bold cyan]Jira Manager[/bold cyan]")
        console.print("1. Run collector once")
        console.print("2. Start auto collector, 60s")
        console.print("3. Show latest database state")
        console.print("4. Initialize database")
        console.print("5. Exit")
        choice = console.input("[bold]Select action:[/bold] ").strip()
        if choice == "1":
            run_once_with_table(config, limit=50, console=console)
        elif choice == "2":
            try:
                run_auto_collector(config, interval=60, limit=50, console=console)
            except KeyboardInterrupt:
                console.print("\n[yellow]Collector stopped.[/yellow]")
        elif choice == "3":
            show_latest_table(config, limit=50, console=console)
        elif choice == "4":
            with connect(config.db_path) as conn:
                init_db(conn)
            console.print(f"[green]Initialized database:[/green] {config.db_path}")
        elif choice == "5":
            return
        else:
            console.print("[red]Unknown action.[/red]")


def _looks_like_web_session_error(exc: JiraMoveError) -> bool:
    message = str(exc).lower()
    return (
        "session expired" in message
        or "move form was not found" in message
        or "atl_token" in message
    )


def cmd_login_web(args: argparse.Namespace) -> None:
    config = load_config()
    try:
        result = JiraWebSessionManager(config).get_cookie_header(force_refresh=args.force)
    except JiraWebSessionError as exc:
        raise SystemExit(f"Jira web login failed: {exc}") from exc

    accepted = jira_cookie_is_accepted(config, result.cookie_header) if args.check else None
    print(f"Jira web cookie source: {result.source}")
    if result.storage_state_path:
        print(f"Storage state: {result.storage_state_path}")
    print(f"Cookie bytes: {len(result.cookie_header)}")
    if accepted is not None:
        print(f"Cookie accepted by Jira: {accepted}")


def cmd_move_issue(args: argparse.Namespace) -> None:
    console = Console()
    config = load_config()
    session_manager = JiraWebSessionManager(config)
    if args.web_cookie:
        web_cookie = args.web_cookie
    else:
        try:
            web_cookie = session_manager.get_cookie_header().cookie_header
        except JiraWebSessionError as exc:
            raise SystemExit(f"Jira web session failed: {exc}") from exc
    try:
        mover = JiraWebMoveClient(config, web_cookie=web_cookie or "")
        plan, update_referer, update_form = mover.prepare_move(
            args.issue_id_or_key,
            target_project_key=args.to,
            issue_type_name=args.issue_type,
            request_type=args.request_type,
        )
    except JiraMoveError as exc:
        if not args.web_cookie and _looks_like_web_session_error(exc):
            try:
                web_cookie = session_manager.get_cookie_header(force_refresh=True).cookie_header
                mover = JiraWebMoveClient(config, web_cookie=web_cookie)
                plan, update_referer, update_form = mover.prepare_move(
                    args.issue_id_or_key,
                    target_project_key=args.to,
                    issue_type_name=args.issue_type,
                    request_type=args.request_type,
                )
            except (JiraMoveError, JiraWebSessionError) as retry_exc:
                raise SystemExit(f"Move planning failed after Jira web session refresh: {retry_exc}") from retry_exc
        else:
            raise SystemExit(f"Move planning failed: {exc}") from exc

    console.print("[bold]Move dry-run[/bold]")
    console.print(f"Issue: {plan.source_key} ({plan.issue_id})")
    console.print(f"Project: {plan.source_project_key} / {plan.source_project_name} -> {plan.target_project_key}")
    console.print(f"Status: {plan.source_status}")
    console.print(f"Issue type: {plan.issue_type_name} ({plan.issue_type_id})")
    console.print(
        f"Customer Request Type: {plan.request_type or '-'} [{plan.request_type_action}]",
        markup=False,
    )
    console.print(
        f"Request Type decision: {plan.request_type_source}; {plan.request_type_reason}"
        + (f"; rule={plan.request_type_rule}" if plan.request_type_rule else ""),
        markup=False,
    )
    if plan.warnings:
        console.print("[yellow]Warnings:[/yellow]")
        for warning in plan.warnings:
            console.print(f"- {warning}")
    if not args.confirm:
        console.print("[yellow]No changes were made. Re-run with --confirm to execute.[/yellow]")
        return

    result = mover.execute_move(plan, update_referer, update_form)
    issue = JiraClient(config).get_issue(result.after_key)
    with connect(config.db_path) as conn:
        init_db(conn)
        inserted = upsert_issue_snapshot(conn, issue)
    console.print("[green]Move completed.[/green]")
    console.print(f"New key: {result.after_key}")
    console.print(f"Project: {result.after_project_key} / {result.after_project_name}")
    console.print(f"Status: {result.after_status}")
    console.print(
        f"Customer Request Type: {result.request_type_name or '-'} [{result.request_type_action}]",
        markup=False,
    )
    console.print(f"Saved new snapshot: {inserted}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jira-manager")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init-db", help="Create or migrate the local database.")
    init_parser.set_defaults(func=cmd_init_db)

    poll_parser = subparsers.add_parser("poll-once", help="Fetch Jira queue once and save snapshots.")
    _add_common_jql(poll_parser)
    poll_parser.set_defaults(func=cmd_poll_once)

    watch_parser = subparsers.add_parser("watch", help="Continuously poll Jira.")
    _add_common_jql(watch_parser)
    watch_parser.add_argument("--interval", type=int, default=60)
    watch_parser.set_defaults(func=cmd_watch)

    list_parser = subparsers.add_parser("list-issues", help="Print latest locally saved issues.")
    list_parser.add_argument("--limit", type=int, default=20)
    list_parser.set_defaults(func=cmd_list_issues)

    fetch_parser = subparsers.add_parser("fetch-issue", help="Fetch and save a specific Jira issue.")
    fetch_parser.add_argument("issue_id_or_key")
    fetch_parser.add_argument("--json", action="store_true", help="Print raw Jira JSON.")
    fetch_parser.set_defaults(func=cmd_fetch_issue)

    projects_parser = subparsers.add_parser("list-projects", help="List Jira projects available to the token.")
    projects_parser.add_argument("--limit", type=int, default=0, help="Maximum rows to print. Default: all.")
    projects_parser.set_defaults(func=cmd_list_projects)

    issue_types_parser = subparsers.add_parser(
        "list-issue-types",
        help="List issue types available in a Jira project.",
    )
    issue_types_parser.add_argument("--project", required=True, help="Project key or id, for example HD.")
    issue_types_parser.set_defaults(func=cmd_list_issue_types)

    refresh_parser = subparsers.add_parser(
        "refresh-known",
        help="Refresh every locally known issue by stable Jira id.",
    )
    refresh_parser.set_defaults(func=cmd_refresh_known)

    collect_once_parser = subparsers.add_parser(
        "collect-once",
        help="Run one full collector cycle and print the latest issue table.",
    )
    collect_once_parser.add_argument("--limit", type=int, default=50)
    collect_once_parser.set_defaults(func=cmd_collect_once)

    collect_auto_parser = subparsers.add_parser(
        "collect-auto",
        help="Run collector repeatedly and keep a live latest issue table on screen.",
    )
    collect_auto_parser.add_argument("--interval", type=int, default=60)
    collect_auto_parser.add_argument("--limit", type=int, default=50)
    collect_auto_parser.set_defaults(func=cmd_collect_auto)

    web_viewer_parser = subparsers.add_parser(
        "web-viewer",
        help="Start the local reactive web viewer and automation control panel.",
    )
    web_viewer_parser.add_argument("--host", default="127.0.0.1")
    web_viewer_parser.add_argument("--port", type=int, default=8765)
    web_viewer_parser.set_defaults(func=cmd_web_viewer)

    menu_parser = subparsers.add_parser("menu", help="Open the interactive launcher menu.")
    menu_parser.set_defaults(func=cmd_menu)

    login_web_parser = subparsers.add_parser(
        "login-web",
        help="Refresh Jira web cookies through Playwright and save storage state.",
    )
    login_web_parser.add_argument("--force", action="store_true", help="Always run Playwright login.")
    login_web_parser.add_argument("--check", action="store_true", help="Verify saved cookies against Jira.")
    login_web_parser.set_defaults(func=cmd_login_web)

    move_parser = subparsers.add_parser(
        "move-issue",
        help="Move a Jira issue between projects through Jira web-actions.",
    )
    move_parser.add_argument("issue_id_or_key")
    move_parser.add_argument("--to", required=True, help="Target project key, for example HD or SAUTO.")
    move_parser.add_argument("--issue-type", default="Обслуживание")
    move_parser.add_argument(
        "--request-type",
        help="Customer Request Type override. Defaults to contextual rules, then target-project fallback.",
    )
    move_parser.add_argument(
        "--web-cookie",
        help="Jira browser cookie header. Defaults to saved Playwright storage state or JIRA_WEB_COOKIE.",
    )
    move_parser.add_argument("--confirm", action="store_true", help="Execute the move. Omit for dry-run.")
    move_parser.set_defaults(func=cmd_move_issue)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)
