from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from typing import Any, Callable, Literal

from jira_manager.repository import utc_now


StrategyKind = Literal["code", "codex_task"]
StrategyMode = Literal["observe", "suggest", "dry_run", "approve", "auto"]


@dataclass(frozen=True)
class AutomationStrategy:
    id: str
    name: str
    kind: StrategyKind
    description: str
    default_mode: StrategyMode = "suggest"
    can_execute: bool = False


STRATEGIES: tuple[AutomationStrategy, ...] = (
    AutomationStrategy(
        id="duplicate-title-proposal",
        name="Повторяющиеся заголовки",
        kind="code",
        description="Находит активные заявки с одинаковым заголовком и создает proposed action для операторского разбора.",
        default_mode="suggest",
    ),
    AutomationStrategy(
        id="codex-classify-unknown",
        name="Codex: классифицировать заявку",
        kind="codex_task",
        description="Готовит структурированную задачу и запускает реальный Codex CLI. Локальная эвристика доступна как fallback.",
        default_mode="dry_run",
    ),
)


CODEX_CLASSIFICATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "confidence",
        "action",
        "target_project",
        "request_type",
        "reason",
        "requires_operator_approval",
    ],
    "properties": {
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "action": {
            "type": "string",
            "enum": ["no_action", "move_issue", "set_request_type", "ask_operator"],
        },
        "target_project": {"type": ["string", "null"]},
        "request_type": {"type": ["string", "null"]},
        "reason": {"type": "string"},
        "requires_operator_approval": {"type": "boolean"},
    },
}


CodexRunner = Callable[[str, Path, Path, Path, int], subprocess.CompletedProcess[str]]


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


def registered_strategies() -> list[AutomationStrategy]:
    return list(STRATEGIES)


def strategy_by_id(strategy_id: str) -> AutomationStrategy | None:
    return next((strategy for strategy in STRATEGIES if strategy.id == strategy_id), None)


def sync_strategy_states(conn: sqlite3.Connection) -> None:
    now = utc_now()
    for strategy in STRATEGIES:
        conn.execute(
            """
            INSERT INTO automation_strategy_states (strategy_id, enabled, mode, updated_at)
            VALUES (?, 0, ?, ?)
            ON CONFLICT(strategy_id) DO NOTHING
            """,
            (strategy.id, strategy.default_mode, now),
        )
    conn.commit()


def list_strategy_states(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    sync_strategy_states(conn)
    states = {
        row["strategy_id"]: row
        for row in conn.execute(
            """
            SELECT strategy_id, enabled, mode, updated_at
            FROM automation_strategy_states
            """
        )
    }
    result = []
    for strategy in STRATEGIES:
        state = states[strategy.id]
        result.append(
            {
                "id": strategy.id,
                "name": strategy.name,
                "kind": strategy.kind,
                "description": strategy.description,
                "enabled": bool(state["enabled"]),
                "mode": state["mode"],
                "can_execute": strategy.can_execute,
                "updated_at": state["updated_at"],
            }
        )
    return result


def set_strategy_enabled(
    conn: sqlite3.Connection,
    *,
    strategy_id: str,
    enabled: bool,
    mode: str | None = None,
) -> dict[str, Any]:
    strategy = strategy_by_id(strategy_id)
    if strategy is None:
        raise KeyError(strategy_id)
    sync_strategy_states(conn)
    current = conn.execute(
        """
        SELECT mode
        FROM automation_strategy_states
        WHERE strategy_id = ?
        """,
        (strategy_id,),
    ).fetchone()
    selected_mode = mode or (current["mode"] if current else strategy.default_mode)
    if selected_mode not in {"observe", "suggest", "dry_run", "approve", "auto"}:
        raise ValueError(f"Unknown automation mode: {selected_mode}")
    if selected_mode == "auto" and not strategy.can_execute:
        raise ValueError("This strategy cannot run in auto mode.")
    now = utc_now()
    conn.execute(
        """
        UPDATE automation_strategy_states
        SET enabled = ?, mode = ?, updated_at = ?
        WHERE strategy_id = ?
        """,
        (1 if enabled else 0, selected_mode, now, strategy_id),
    )
    conn.commit()
    return next(item for item in list_strategy_states(conn) if item["id"] == strategy_id)


def _insert_proposed_action(
    conn: sqlite3.Connection,
    *,
    jira_issue_id: str,
    issue_key: str | None,
    source: str,
    strategy_id: str,
    action_type: str,
    confidence: float | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    existing = conn.execute(
        """
        SELECT id
        FROM proposed_actions
        WHERE jira_issue_id = ?
          AND strategy_id = ?
          AND action_type = ?
          AND source = ?
          AND status = 'pending'
        ORDER BY id DESC
        LIMIT 1
        """,
        (jira_issue_id, strategy_id, action_type, source),
    ).fetchone()
    if existing is not None:
        return get_proposed_action(conn, int(existing["id"]))
    now = utc_now()
    cursor = conn.execute(
        """
        INSERT INTO proposed_actions (
            jira_issue_id, issue_key, source, strategy_id, action_type, status,
            confidence, payload_json, response_json, created_at, updated_at, error
        )
        VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, NULL, ?, ?, NULL)
        """,
        (
            jira_issue_id,
            issue_key,
            source,
            strategy_id,
            action_type,
            confidence,
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    conn.commit()
    return get_proposed_action(conn, int(cursor.lastrowid))


def get_proposed_action(conn: sqlite3.Connection, action_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT id, jira_issue_id, issue_key, source, strategy_id, action_type, status,
               confidence, payload_json, response_json, created_at, updated_at, error
        FROM proposed_actions
        WHERE id = ?
        """,
        (action_id,),
    ).fetchone()
    if row is None:
        raise KeyError(action_id)
    item = _row_to_dict(row)
    item["payload"] = json.loads(item.pop("payload_json"))
    response_json = item.pop("response_json")
    item["response"] = json.loads(response_json) if response_json else None
    return item


def list_proposed_actions(conn: sqlite3.Connection, *, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, jira_issue_id, issue_key, source, strategy_id, action_type, status,
               confidence, payload_json, response_json, created_at, updated_at, error
        FROM proposed_actions
        ORDER BY created_at DESC, id DESC
        LIMIT ?
        """,
        (limit,),
    )
    result = []
    for row in rows:
        item = _row_to_dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        response_json = item.pop("response_json")
        item["response"] = json.loads(response_json) if response_json else None
        result.append(item)
    return result


def list_agent_tasks(conn: sqlite3.Connection, *, limit: int = 50) -> list[dict[str, Any]]:
    supersede_stale_pending_agent_tasks(conn)
    rows = conn.execute(
        """
        SELECT id, jira_issue_id, issue_key, strategy_id, status, runner, prompt,
               response_schema_json, response_json, created_at, updated_at, error
        FROM agent_tasks
        ORDER BY created_at DESC, id DESC
        LIMIT ?
        """,
        (limit,),
    )
    result = []
    for row in rows:
        item = _row_to_dict(row)
        item["response_schema"] = json.loads(item.pop("response_schema_json"))
        response_json = item.pop("response_json")
        item["response"] = json.loads(response_json) if response_json else None
        result.append(item)
    return result


def get_agent_task(conn: sqlite3.Connection, task_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT id, jira_issue_id, issue_key, strategy_id, status, runner, prompt,
               response_schema_json, response_json, created_at, updated_at, error
        FROM agent_tasks
        WHERE id = ?
        """,
        (task_id,),
    ).fetchone()
    if row is None:
        raise KeyError(task_id)
    item = _row_to_dict(row)
    item["response_schema"] = json.loads(item.pop("response_schema_json"))
    response_json = item.pop("response_json")
    item["response"] = json.loads(response_json) if response_json else None
    return item


def list_pending_agent_tasks(conn: sqlite3.Connection, *, limit: int = 20) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, jira_issue_id, issue_key, strategy_id, status, runner, prompt,
               response_schema_json, response_json, created_at, updated_at, error
        FROM agent_tasks
        WHERE status = 'pending'
        ORDER BY created_at ASC, id ASC
        LIMIT ?
        """,
        (limit,),
    )
    result = []
    for row in rows:
        item = _row_to_dict(row)
        item["response_schema"] = json.loads(item.pop("response_schema_json"))
        response_json = item.pop("response_json")
        item["response"] = json.loads(response_json) if response_json else None
        result.append(item)
    return result


def create_duplicate_title_proposals(conn: sqlite3.Connection, *, limit: int = 20) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT i.*
        FROM issues i
        JOIN (
            SELECT current_summary
            FROM issues
            WHERE current_summary IS NOT NULL
              AND current_summary != ''
              AND current_availability = 'active'
            GROUP BY current_summary
            HAVING COUNT(*) > 1
        ) dup ON dup.current_summary = i.current_summary
        WHERE i.current_availability = 'active'
        ORDER BY i.last_seen_at DESC
        LIMIT ?
        """,
        (limit,),
    )
    proposals = []
    for row in rows:
        payload = {
            "summary": row["current_summary"],
            "recommended_action": "review_duplicate_title",
            "reason": "Found more than one active issue with the same current_summary.",
            "requires_operator_approval": True,
        }
        proposals.append(
            _insert_proposed_action(
                conn,
                jira_issue_id=row["jira_issue_id"],
                issue_key=row["current_issue_key"],
                source="code_strategy",
                strategy_id="duplicate-title-proposal",
                action_type="review_duplicate_title",
                confidence=0.7,
                payload=payload,
            )
        )
    return proposals


def create_codex_classification_task(conn: sqlite3.Connection, *, jira_issue_id: str) -> dict[str, Any]:
    supersede_stale_pending_agent_tasks(conn, jira_issue_id=jira_issue_id)
    row = conn.execute(
        """
        SELECT jira_issue_id, current_issue_key, current_project_key, current_status,
               current_summary, raw_json
        FROM issues
        WHERE jira_issue_id = ?
        """,
        (jira_issue_id,),
    ).fetchone()
    if row is None:
        raise KeyError(jira_issue_id)
    prompt = (
        "Проанализируй эту заявку Jira по методологии проекта. "
        "Верни только JSON, который соответствует заданной схеме. "
        f"Ключ заявки: {row['current_issue_key']}. "
        f"Проект: {row['current_project_key']}. "
        f"Статус: {row['current_status']}. "
        f"Тема: {row['current_summary']}."
    )
    now = utc_now()
    cursor = conn.execute(
        """
        INSERT INTO agent_tasks (
            jira_issue_id, issue_key, strategy_id, status, runner, prompt,
            response_schema_json, response_json, created_at, updated_at, error
        )
        VALUES (?, ?, 'codex-classify-unknown', 'pending', NULL, ?, ?, NULL, ?, ?, NULL)
        """,
        (
            row["jira_issue_id"],
            row["current_issue_key"],
            prompt,
            json.dumps(CODEX_CLASSIFICATION_SCHEMA, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    conn.commit()
    return next(task for task in list_agent_tasks(conn, limit=1) if task["id"] == cursor.lastrowid)


def supersede_stale_pending_agent_tasks(
    conn: sqlite3.Connection,
    *,
    jira_issue_id: str | None = None,
) -> int:
    now = utc_now()
    issue_filter = "AND pending.jira_issue_id = ?" if jira_issue_id is not None else ""
    params: tuple[Any, ...] = (now, jira_issue_id) if jira_issue_id is not None else (now,)
    cursor = conn.execute(
        f"""
        UPDATE agent_tasks AS pending
        SET status = 'superseded',
            updated_at = ?,
            error = 'Superseded by a newer completed or failed task for the same issue and strategy.'
        WHERE pending.status = 'pending'
          {issue_filter}
          AND EXISTS (
              SELECT 1
              FROM agent_tasks AS newer
              WHERE newer.jira_issue_id = pending.jira_issue_id
                AND newer.strategy_id = pending.strategy_id
                AND newer.status IN ('completed', 'failed')
                AND newer.id > pending.id
          )
        """,
        params,
    )
    conn.commit()
    return cursor.rowcount


def _validate_codex_classification_response(response: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    action = response.get("action")
    confidence = response.get("confidence")
    reason = response.get("reason")
    requires_operator_approval = response.get("requires_operator_approval")
    target_project = response.get("target_project")
    request_type = response.get("request_type")

    if isinstance(confidence, bool) or not isinstance(confidence, int | float) or not 0 <= float(confidence) <= 1:
        errors.append("confidence must be a number from 0 to 1")
    if action not in {"no_action", "move_issue", "set_request_type", "ask_operator"}:
        errors.append("action must be one of: no_action, move_issue, set_request_type, ask_operator")
    if not isinstance(reason, str) or not reason.strip():
        errors.append("reason must be a non-empty string")
    if not isinstance(requires_operator_approval, bool):
        errors.append("requires_operator_approval must be a boolean")
    if action == "move_issue" and not isinstance(target_project, str):
        errors.append("target_project is required for move_issue")
    if action == "set_request_type" and not isinstance(request_type, str):
        errors.append("request_type is required for set_request_type")
    if target_project is not None and not isinstance(target_project, str):
        errors.append("target_project must be a string or null")
    if request_type is not None and not isinstance(request_type, str):
        errors.append("request_type must be a string or null")
    if errors:
        raise ValueError("; ".join(errors))

    return {
        "confidence": float(confidence),
        "action": action,
        "target_project": target_project.strip() if isinstance(target_project, str) else None,
        "request_type": request_type.strip() if isinstance(request_type, str) else None,
        "reason": reason.strip(),
        "requires_operator_approval": requires_operator_approval,
    }


def submit_agent_task_response(
    conn: sqlite3.Connection,
    *,
    task_id: int,
    response: dict[str, Any],
    runner: str | None = None,
) -> dict[str, Any]:
    task = get_agent_task(conn, task_id)
    if task["strategy_id"] != "codex-classify-unknown":
        raise ValueError(f"Unsupported agent task strategy: {task['strategy_id']}")

    now = utc_now()
    try:
        normalized = _validate_codex_classification_response(response)
    except ValueError as exc:
        conn.execute(
            """
            UPDATE agent_tasks
            SET status = 'failed', runner = COALESCE(?, runner), response_json = ?, updated_at = ?, error = ?
            WHERE id = ?
            """,
            (runner, json.dumps(response, ensure_ascii=False, sort_keys=True), now, str(exc), task_id),
        )
        conn.commit()
        raise

    proposed_action = None
    if normalized["action"] != "no_action":
        proposed_action = _insert_proposed_action(
            conn,
            jira_issue_id=task["jira_issue_id"],
            issue_key=task["issue_key"],
            source=runner or "codex_agent",
            strategy_id=task["strategy_id"],
            action_type=normalized["action"],
            confidence=normalized["confidence"],
            payload=normalized,
        )

    conn.execute(
        """
        UPDATE agent_tasks
        SET status = 'completed', runner = COALESCE(?, runner), response_json = ?, updated_at = ?, error = NULL
        WHERE id = ?
        """,
        (runner, json.dumps(normalized, ensure_ascii=False, sort_keys=True), now, task_id),
    )
    conn.commit()
    return {
        "task": get_agent_task(conn, task_id),
        "proposed_action": proposed_action,
    }


def run_local_agent_task(conn: sqlite3.Connection, *, task_id: int) -> dict[str, Any]:
    task = get_agent_task(conn, task_id)
    if task["status"] != "pending":
        return {"task": task, "proposed_action": None}
    if task["strategy_id"] != "codex-classify-unknown":
        raise ValueError(f"Unsupported agent task strategy: {task['strategy_id']}")

    issue = conn.execute(
        """
        SELECT jira_issue_id, current_issue_key, current_project_key, current_status,
               current_summary, current_availability
        FROM issues
        WHERE jira_issue_id = ?
        """,
        (task["jira_issue_id"],),
    ).fetchone()
    if issue is None:
        response = {
            "confidence": 1.0,
            "action": "ask_operator",
            "target_project": None,
            "request_type": None,
            "reason": "В локальной базе не найдена заявка для этой задачи агента.",
            "requires_operator_approval": True,
        }
        return submit_agent_task_response(conn, task_id=task_id, response=response, runner="local_classifier")

    status = (issue["current_status"] or "").lower()
    availability = issue["current_availability"] or "active"
    if availability != "active":
        response = {
            "confidence": 0.95,
            "action": "no_action",
            "target_project": None,
            "request_type": None,
            "reason": f"Заявка сейчас не считается активной по локальному трекингу доступности Jira: {availability}.",
            "requires_operator_approval": False,
        }
    elif "закры" in status:
        response = {
            "confidence": 0.9,
            "action": "no_action",
            "target_project": None,
            "request_type": None,
            "reason": "Заявка уже закрыта, поэтому локальный агент не предлагает действий в Jira.",
            "requires_operator_approval": False,
        }
    else:
        response = {
            "confidence": 0.45,
            "action": "ask_operator",
            "target_project": None,
            "request_type": None,
            "reason": (
                "Для этой заявки нет активного устойчивого правила обработки с достаточной уверенностью. "
                "Нужно спросить оператора, что делать дальше, а повторяющиеся ответы затем оформить в правило."
            ),
            "requires_operator_approval": True,
        }
    return submit_agent_task_response(conn, task_id=task_id, response=response, runner="local_classifier")


def _default_codex_runner(
    prompt: str,
    project_dir: Path,
    schema_path: Path,
    output_path: Path,
    timeout_seconds: int,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "codex",
            "exec",
            "--cd",
            str(project_dir),
            "--sandbox",
            "read-only",
            "--output-schema",
            str(schema_path),
            "--output-last-message",
            str(output_path),
            prompt,
        ],
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )


def _codex_cli_error(completed: subprocess.CompletedProcess[str]) -> str:
    detail = (completed.stderr or completed.stdout or "").strip()
    if not detail:
        return f"Codex CLI exited with code {completed.returncode}."
    lines = [line.strip() for line in detail.splitlines() if line.strip()]
    important = [
        line
        for line in lines
        if "invalid_json_schema" in line
        or "invalid_request_error" in line
        or line.startswith("ERROR:")
        or line.startswith("error:")
    ]
    selected = "\n".join(important[-4:] or lines[-8:])
    if len(selected) > 1200:
        selected = selected[-1200:]
    return f"Codex CLI exited with code {completed.returncode}. {selected}"


def _codex_prompt(task: dict[str, Any]) -> str:
    return f"""
Ты реальный Codex-агент проекта Jira Manager.

Работай только в режиме анализа. Не меняй файлы, не запускай Jira-записи и не выполняй действий во внешних системах.
Ознакомься с локальной методологией проекта, если она доступна:
- AGENTS.md
- docs/AI_STATE.md
- docs/AI_CODE_MAP.md
- docs/DECISIONS.md
- docs/WEB_VIEWER.md
- docs/agent/HERMES_METHOD.md
- docs/agent/TICKET_RULES.md

Задача:
{task["prompt"]}

Правила ответа:
- Верни только JSON по переданной output schema.
- Все человекочитаемые поля, включая reason, пиши на русском языке.
- Если нет устойчивого правила или уверенность ниже 0.7, выбирай action="ask_operator".
- Не придумывай Jira-проект или тип запроса без опоры на правила и контекст.
""".strip()


def _mark_agent_task_running(conn: sqlite3.Connection, *, task_id: int, runner: str) -> None:
    now = utc_now()
    conn.execute(
        """
        UPDATE agent_tasks
        SET status = 'running', runner = ?, updated_at = ?, error = NULL
        WHERE id = ?
        """,
        (runner, now, task_id),
    )
    conn.commit()


def _mark_agent_task_failed(
    conn: sqlite3.Connection,
    *,
    task_id: int,
    runner: str,
    error: str,
    response: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = utc_now()
    conn.execute(
        """
        UPDATE agent_tasks
        SET status = 'failed', runner = ?, response_json = ?, updated_at = ?, error = ?
        WHERE id = ?
        """,
        (
            runner,
            json.dumps(response, ensure_ascii=False, sort_keys=True) if response is not None else None,
            now,
            error,
            task_id,
        ),
    )
    conn.commit()
    return {"task": get_agent_task(conn, task_id), "proposed_action": None}


def run_codex_agent_task(
    conn: sqlite3.Connection,
    *,
    task_id: int,
    project_dir: Path,
    timeout_seconds: int = 180,
    runner: CodexRunner | None = None,
) -> dict[str, Any]:
    task = get_agent_task(conn, task_id)
    if task["status"] not in {"pending", "failed"}:
        return {"task": task, "proposed_action": None}
    if task["strategy_id"] != "codex-classify-unknown":
        raise ValueError(f"Unsupported agent task strategy: {task['strategy_id']}")

    runner_name = "codex_cli"
    _mark_agent_task_running(conn, task_id=task_id, runner=runner_name)
    codex_runner = runner or _default_codex_runner
    prompt = _codex_prompt(task)
    try:
        with tempfile.TemporaryDirectory(prefix="jira-manager-codex-") as temp_dir_name:
            temp_dir = Path(temp_dir_name)
            schema_path = temp_dir / "classification.schema.json"
            output_path = temp_dir / "classification.response.json"
            schema_path.write_text(
                json.dumps(CODEX_CLASSIFICATION_SCHEMA, ensure_ascii=False, sort_keys=True),
                encoding="utf-8",
            )
            completed = codex_runner(
                prompt,
                project_dir,
                schema_path,
                output_path,
                timeout_seconds,
            )
            if completed.returncode != 0:
                return _mark_agent_task_failed(
                    conn,
                    task_id=task_id,
                    runner=runner_name,
                    error=_codex_cli_error(completed),
                )
            if not output_path.exists():
                return _mark_agent_task_failed(
                    conn,
                    task_id=task_id,
                    runner=runner_name,
                    error="Codex CLI did not write an output JSON file.",
                )
            try:
                response = json.loads(output_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                return _mark_agent_task_failed(
                    conn,
                    task_id=task_id,
                    runner=runner_name,
                    error=f"Codex CLI output was not valid JSON: {exc}",
                )
    except subprocess.TimeoutExpired:
        return _mark_agent_task_failed(
            conn,
            task_id=task_id,
            runner=runner_name,
            error=f"Codex CLI timed out after {timeout_seconds} seconds.",
        )

    try:
        return submit_agent_task_response(conn, task_id=task_id, response=response, runner=runner_name)
    except ValueError as exc:
        return _mark_agent_task_failed(
            conn,
            task_id=task_id,
            runner=runner_name,
            error=str(exc),
            response=response if isinstance(response, dict) else {"raw_response": response},
        )
