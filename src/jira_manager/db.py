from __future__ import annotations

from pathlib import Path
import sqlite3


SCHEMA = """
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS issues (
    jira_issue_id TEXT PRIMARY KEY,
    current_issue_key TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_project_key TEXT,
    current_status TEXT,
    current_summary TEXT,
    current_assignee TEXT,
    current_reporter TEXT,
    current_updated_at TEXT,
    current_availability TEXT NOT NULL DEFAULT 'active',
    availability_checked_at TEXT,
    availability_error TEXT,
    raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS issue_keys (
    jira_issue_id TEXT NOT NULL,
    issue_key TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    PRIMARY KEY(jira_issue_id, issue_key),
    FOREIGN KEY(jira_issue_id) REFERENCES issues(jira_issue_id)
);

CREATE TABLE IF NOT EXISTS issue_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jira_issue_id TEXT NOT NULL,
    observed_issue_key TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    project_key TEXT,
    status_name TEXT,
    summary TEXT,
    assignee TEXT,
    reporter TEXT,
    jira_updated_at TEXT,
    state_fingerprint TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    UNIQUE(jira_issue_id, state_fingerprint),
    FOREIGN KEY(jira_issue_id) REFERENCES issues(jira_issue_id)
);

CREATE TABLE IF NOT EXISTS issue_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jira_issue_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    issue_key TEXT,
    http_status INTEGER,
    message TEXT,
    event_fingerprint TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    UNIQUE(jira_issue_id, event_fingerprint),
    FOREIGN KEY(jira_issue_id) REFERENCES issues(jira_issue_id)
);

CREATE INDEX IF NOT EXISTS idx_issue_keys_issue_key
ON issue_keys(issue_key);

CREATE INDEX IF NOT EXISTS idx_issue_snapshots_jira_issue_id
ON issue_snapshots(jira_issue_id);

CREATE INDEX IF NOT EXISTS idx_issue_snapshots_observed_at
ON issue_snapshots(observed_at);

CREATE INDEX IF NOT EXISTS idx_issue_events_jira_issue_id
ON issue_events(jira_issue_id);

CREATE INDEX IF NOT EXISTS idx_issue_events_observed_at
ON issue_events(observed_at);

CREATE TABLE IF NOT EXISTS automation_strategy_states (
    strategy_id TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0,
    mode TEXT NOT NULL DEFAULT 'suggest',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposed_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jira_issue_id TEXT NOT NULL,
    issue_key TEXT,
    source TEXT NOT NULL,
    strategy_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    confidence REAL,
    payload_json TEXT NOT NULL,
    response_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    error TEXT,
    FOREIGN KEY(jira_issue_id) REFERENCES issues(jira_issue_id)
);

CREATE TABLE IF NOT EXISTS agent_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jira_issue_id TEXT NOT NULL,
    issue_key TEXT,
    strategy_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    runner TEXT,
    prompt TEXT NOT NULL,
    response_schema_json TEXT NOT NULL,
    response_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    error TEXT,
    FOREIGN KEY(jira_issue_id) REFERENCES issues(jira_issue_id)
);

CREATE INDEX IF NOT EXISTS idx_proposed_actions_issue_id
ON proposed_actions(jira_issue_id);

CREATE INDEX IF NOT EXISTS idx_proposed_actions_status
ON proposed_actions(status);

CREATE INDEX IF NOT EXISTS idx_agent_tasks_issue_id
ON agent_tasks(jira_issue_id);

CREATE INDEX IF NOT EXISTS idx_agent_tasks_status
ON agent_tasks(status);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})")}


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _ensure_column(conn: sqlite3.Connection, table_name: str, column_name: str, definition: str) -> None:
    if not _table_exists(conn, table_name):
        return
    if column_name not in _table_columns(conn, table_name):
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")


def _needs_legacy_issue_key_migration(conn: sqlite3.Connection) -> bool:
    if not _table_exists(conn, "issues"):
        return False
    columns = _table_columns(conn, "issues")
    return "issue_key" in columns and "jira_issue_id" not in columns


def _migrate_legacy_issue_key_schema(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE issues RENAME TO issues_legacy_issue_key")
    if _table_exists(conn, "issue_snapshots"):
        conn.execute("ALTER TABLE issue_snapshots RENAME TO issue_snapshots_legacy_issue_key")
    conn.executescript(SCHEMA)
    conn.execute(
        """
        INSERT INTO issues (
            jira_issue_id, current_issue_key, first_seen_at, last_seen_at,
            current_project_key, current_status, current_summary,
            current_assignee, current_reporter, current_updated_at, raw_json
        )
        SELECT
            COALESCE(issue_id, 'legacy:' || issue_key),
            issue_key,
            first_seen_at,
            last_seen_at,
            current_project_key,
            current_status,
            current_summary,
            current_assignee,
            current_reporter,
            current_updated_at,
            raw_json
        FROM issues_legacy_issue_key
        """
    )
    conn.execute(
        """
        INSERT INTO issue_keys (jira_issue_id, issue_key, first_seen_at, last_seen_at)
        SELECT
            COALESCE(issue_id, 'legacy:' || issue_key),
            issue_key,
            first_seen_at,
            last_seen_at
        FROM issues_legacy_issue_key
        """
    )
    if _table_exists(conn, "issue_snapshots_legacy_issue_key"):
        conn.execute(
            """
            INSERT OR IGNORE INTO issue_snapshots (
                jira_issue_id, observed_issue_key, observed_at, project_key,
                status_name, summary, assignee, reporter, jira_updated_at,
                state_fingerprint, raw_json
            )
            SELECT
                COALESCE(i.issue_id, 'legacy:' || s.issue_key),
                s.issue_key,
                s.observed_at,
                s.project_key,
                s.status_name,
                s.summary,
                s.assignee,
                s.reporter,
                s.jira_updated_at,
                COALESCE(i.issue_id, 'legacy:' || s.issue_key) || '|' ||
                    s.issue_key || '|' ||
                    COALESCE(s.project_key, '') || '|' ||
                    COALESCE(s.status_name, '') || '|' ||
                    COALESCE(s.summary, '') || '|' ||
                    COALESCE(s.assignee, '') || '|' ||
                    COALESCE(s.reporter, '') || '|' ||
                    COALESCE(s.jira_updated_at, ''),
                s.raw_json
            FROM issue_snapshots_legacy_issue_key s
            LEFT JOIN issues_legacy_issue_key i ON i.issue_key = s.issue_key
            """
        )
        conn.execute("DROP TABLE issue_snapshots_legacy_issue_key")
    conn.execute("DROP TABLE issues_legacy_issue_key")


def _snapshot_unique_includes_raw_json(conn: sqlite3.Connection) -> bool:
    if not _table_exists(conn, "issue_snapshots"):
        return False
    for index_row in conn.execute("PRAGMA index_list(issue_snapshots)"):
        if not index_row["unique"]:
            continue
        columns = {
            column_row["name"]
            for column_row in conn.execute(f"PRAGMA index_info({index_row['name']})")
        }
        if "raw_json" in columns:
            return True
    return False


def _snapshot_missing_state_fingerprint(conn: sqlite3.Connection) -> bool:
    if not _table_exists(conn, "issue_snapshots"):
        return False
    return "state_fingerprint" not in _table_columns(conn, "issue_snapshots")


def _migrate_snapshots_to_state_fingerprint(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE issue_snapshots RENAME TO issue_snapshots_pre_fingerprint")
    conn.executescript(SCHEMA)
    conn.execute(
        """
        INSERT OR IGNORE INTO issue_snapshots (
            jira_issue_id, observed_issue_key, observed_at, project_key,
            status_name, summary, assignee, reporter, jira_updated_at,
            state_fingerprint, raw_json
        )
        SELECT
            jira_issue_id,
            observed_issue_key,
            observed_at,
            project_key,
            status_name,
            summary,
            assignee,
            reporter,
            jira_updated_at,
            jira_issue_id || '|' ||
                observed_issue_key || '|' ||
                COALESCE(project_key, '') || '|' ||
                COALESCE(status_name, '') || '|' ||
                COALESCE(summary, '') || '|' ||
                COALESCE(assignee, '') || '|' ||
                COALESCE(reporter, '') || '|' ||
                COALESCE(jira_updated_at, ''),
            raw_json
        FROM issue_snapshots_pre_fingerprint
        ORDER BY id DESC
        """
    )
    conn.execute("DROP TABLE issue_snapshots_pre_fingerprint")


def _snapshot_fingerprint_expression() -> str:
    return """
        jira_issue_id || '|' ||
        observed_issue_key || '|' ||
        COALESCE(project_key, '') || '|' ||
        COALESCE(status_name, '') || '|' ||
        COALESCE(summary, '') || '|' ||
        COALESCE(assignee, '') || '|' ||
        COALESCE(reporter, '') || '|' ||
        COALESCE(jira_updated_at, '')
    """


def _snapshot_fingerprints_need_normalization(conn: sqlite3.Connection) -> bool:
    if not _table_exists(conn, "issue_snapshots"):
        return False
    if _snapshot_missing_state_fingerprint(conn):
        return False
    row = conn.execute(
        f"""
        SELECT 1
        FROM issue_snapshots
        WHERE state_fingerprint != {_snapshot_fingerprint_expression()}
        LIMIT 1
        """
    ).fetchone()
    return row is not None


def _normalize_snapshot_fingerprints(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE issue_snapshots RENAME TO issue_snapshots_pre_normalized")
    conn.executescript(SCHEMA)
    conn.execute(
        f"""
        INSERT OR IGNORE INTO issue_snapshots (
            jira_issue_id, observed_issue_key, observed_at, project_key,
            status_name, summary, assignee, reporter, jira_updated_at,
            state_fingerprint, raw_json
        )
        SELECT
            jira_issue_id,
            observed_issue_key,
            observed_at,
            project_key,
            status_name,
            summary,
            assignee,
            reporter,
            jira_updated_at,
            {_snapshot_fingerprint_expression()},
            raw_json
        FROM issue_snapshots_pre_normalized
        ORDER BY id DESC
        """
    )
    conn.execute("DROP TABLE issue_snapshots_pre_normalized")


def init_db(conn: sqlite3.Connection) -> None:
    if _needs_legacy_issue_key_migration(conn):
        _migrate_legacy_issue_key_schema(conn)
    if _snapshot_missing_state_fingerprint(conn) or _snapshot_unique_includes_raw_json(conn):
        _migrate_snapshots_to_state_fingerprint(conn)
    if _snapshot_fingerprints_need_normalization(conn):
        _normalize_snapshot_fingerprints(conn)
    conn.executescript(SCHEMA)
    _ensure_column(conn, "issues", "current_availability", "TEXT NOT NULL DEFAULT 'active'")
    _ensure_column(conn, "issues", "availability_checked_at", "TEXT")
    _ensure_column(conn, "issues", "availability_error", "TEXT")
    _ensure_column(conn, "agent_tasks", "runner", "TEXT")
    conn.commit()
