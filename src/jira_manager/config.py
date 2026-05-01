from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Config:
    jira_base_url: str
    auth_mode: str
    token: str
    username: str | None
    web_cookie: str | None
    web_username: str | None
    web_password: str | None
    web_login_url: str
    web_storage_state_path: Path
    web_headless: bool
    web_username_selector: str | None
    web_password_selector: str | None
    web_submit_selector: str | None
    web_success_selector: str | None
    request_type_rules_path: Path
    default_jql: str
    db_path: Path


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def load_config() -> Config:
    _load_dotenv(PROJECT_ROOT / ".env")
    db_path = Path(os.environ.get("JIRA_DB_PATH", "data/jira_manager.sqlite3"))
    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path
    web_storage_state_path = Path(os.environ.get("JIRA_WEB_STORAGE_STATE", "data/jira_web_state.json"))
    if not web_storage_state_path.is_absolute():
        web_storage_state_path = PROJECT_ROOT / web_storage_state_path
    request_type_rules_path = Path(os.environ.get("JIRA_REQUEST_TYPE_RULES", "config/request_type_rules.json"))
    if not request_type_rules_path.is_absolute():
        request_type_rules_path = PROJECT_ROOT / request_type_rules_path
    jira_base_url = os.environ.get("JIRA_BASE_URL", "https://jira.vseinstrumenti.ru").rstrip("/")
    return Config(
        jira_base_url=jira_base_url,
        auth_mode=os.environ.get("JIRA_AUTH_MODE", "bearer").lower(),
        token=os.environ.get("JIRA_TOKEN", ""),
        username=os.environ.get("JIRA_USERNAME") or None,
        web_cookie=os.environ.get("JIRA_WEB_COOKIE") or None,
        web_username=os.environ.get("JIRA_WEB_USERNAME") or os.environ.get("JIRA_AD_USERNAME") or None,
        web_password=os.environ.get("JIRA_WEB_PASSWORD") or os.environ.get("JIRA_AD_PASSWORD") or None,
        web_login_url=os.environ.get("JIRA_WEB_LOGIN_URL", f"{jira_base_url}/login.jsp"),
        web_storage_state_path=web_storage_state_path,
        web_headless=os.environ.get("JIRA_WEB_HEADLESS", "true").lower() not in {"0", "false", "no"},
        web_username_selector=os.environ.get("JIRA_WEB_USERNAME_SELECTOR") or None,
        web_password_selector=os.environ.get("JIRA_WEB_PASSWORD_SELECTOR") or None,
        web_submit_selector=os.environ.get("JIRA_WEB_SUBMIT_SELECTOR") or None,
        web_success_selector=os.environ.get("JIRA_WEB_SUCCESS_SELECTOR") or None,
        request_type_rules_path=request_type_rules_path,
        default_jql=os.environ.get(
            "JIRA_DEFAULT_JQL",
            'project = HD AND status = "ОЖИДАНИЕ ОБРАБОТКИ" ORDER BY created ASC',
        ),
        db_path=db_path,
    )
