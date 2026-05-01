from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import time
from urllib.parse import urlparse

import httpx

from jira_manager.config import Config


class JiraWebSessionError(RuntimeError):
    pass


@dataclass(frozen=True)
class WebSessionResult:
    cookie_header: str
    source: str
    storage_state_path: Path | None = None


def _domain_matches(cookie_domain: str, hostname: str) -> bool:
    domain = cookie_domain.lstrip(".").lower()
    hostname = hostname.lower()
    return hostname == domain or hostname.endswith(f".{domain}")


def cookie_header_from_storage_state(storage_state_path: Path, jira_base_url: str, *, now: float | None = None) -> str:
    if not storage_state_path.exists():
        return ""
    now = now if now is not None else time.time()
    hostname = urlparse(jira_base_url).hostname
    if not hostname:
        raise JiraWebSessionError(f"Cannot parse Jira hostname from {jira_base_url!r}.")

    data = json.loads(storage_state_path.read_text(encoding="utf-8"))
    parts: list[str] = []
    for cookie in data.get("cookies", []):
        name = cookie.get("name")
        value = cookie.get("value")
        domain = cookie.get("domain", "")
        expires = cookie.get("expires", -1)
        if not name or value is None or not _domain_matches(domain, hostname):
            continue
        if isinstance(expires, (int, float)) and expires > 0 and expires <= now:
            continue
        parts.append(f"{name}={value}")
    return "; ".join(parts)


def cookie_has_jira_session(cookie_header: str) -> bool:
    return any(
        marker in cookie_header
        for marker in (
            "JSESSIONID=",
            "seraph.rememberme.cookie=",
            "atlassian.xsrf.token=",
        )
    )


class JiraWebSessionManager:
    def __init__(self, config: Config) -> None:
        self.config = config

    def get_cookie_header(self, *, force_refresh: bool = False) -> WebSessionResult:
        if not force_refresh:
            cookie_header = cookie_header_from_storage_state(
                self.config.web_storage_state_path,
                self.config.jira_base_url,
            )
            if cookie_has_jira_session(cookie_header):
                return WebSessionResult(
                    cookie_header=cookie_header,
                    source="storage_state",
                    storage_state_path=self.config.web_storage_state_path,
                )
            if self.config.web_cookie:
                return WebSessionResult(cookie_header=self.config.web_cookie, source="env")

        cookie_header = self.refresh_cookie_header()
        return WebSessionResult(
            cookie_header=cookie_header,
            source="playwright",
            storage_state_path=self.config.web_storage_state_path,
        )

    def refresh_cookie_header(self) -> str:
        if not self.config.web_username or not self.config.web_password:
            raise JiraWebSessionError(
                "JIRA_WEB_USERNAME/JIRA_WEB_PASSWORD or JIRA_AD_USERNAME/JIRA_AD_PASSWORD are required "
                "to refresh Jira web cookies automatically."
            )
        try:
            from playwright.sync_api import Error as PlaywrightError
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise JiraWebSessionError(
                "Playwright is not installed. Run './uv/uv sync' and "
                "'./uv/uv run python -m playwright install chromium'."
            ) from exc

        self.config.web_storage_state_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=self.config.web_headless)
                context = browser.new_context()
                page = context.new_page()
                page.goto(self.config.web_login_url, wait_until="domcontentloaded")

                if not self._is_logged_in(page):
                    self._fill_login_form(page)
                    page.wait_for_load_state("networkidle", timeout=30_000)
                    if not self._is_logged_in(page):
                        page.goto(self.config.jira_base_url, wait_until="networkidle")
                    if not self._is_logged_in(page):
                        raise JiraWebSessionError("Jira login did not reach an authenticated page.")

                context.storage_state(path=str(self.config.web_storage_state_path))
                browser.close()
        except PlaywrightError as exc:
            raise JiraWebSessionError(f"Playwright failed to refresh Jira web cookies: {exc}") from exc

        cookie_header = cookie_header_from_storage_state(
            self.config.web_storage_state_path,
            self.config.jira_base_url,
        )
        if not cookie_has_jira_session(cookie_header):
            raise JiraWebSessionError("Playwright login finished, but no Jira session cookies were saved.")
        return cookie_header

    def _is_logged_in(self, page: object) -> bool:
        if self.config.web_success_selector:
            return page.locator(self.config.web_success_selector).count() > 0
        try:
            remote_user = page.locator('meta[name="ajs-remote-user"]').first.get_attribute("content")
            if remote_user:
                return True
        except Exception:  # noqa: BLE001 - selector probing should be best-effort.
            pass
        try:
            if page.locator('input[type="password"]').count() == 0 and "login" not in page.url.lower():
                return True
        except Exception:  # noqa: BLE001
            return False
        return False

    def _fill_login_form(self, page: object) -> None:
        username_selectors = [
            self.config.web_username_selector,
            "#login-form-username",
            'input[name="os_username"]',
            'input[name="username"]',
            'input[name="login"]',
            'input[type="email"]',
            'input[type="text"]',
        ]
        password_selectors = [
            self.config.web_password_selector,
            "#login-form-password",
            'input[name="os_password"]',
            'input[name="password"]',
            'input[type="password"]',
        ]
        submit_selectors = [
            self.config.web_submit_selector,
            "#login-form-submit",
            'button[type="submit"]',
            'input[type="submit"]',
            'button:has-text("Далее")',
            'button:has-text("Войти")',
            'button:has-text("Next")',
            'button:has-text("Log in")',
            'button:has-text("Login")',
        ]

        if not self._fill_first(page, username_selectors, self.config.web_username or ""):
            raise JiraWebSessionError("Could not find Jira login username field.")
        if not self._fill_first(page, password_selectors, self.config.web_password or ""):
            if not self._click_first(page, submit_selectors):
                page.keyboard.press("Enter")
            page.wait_for_load_state("domcontentloaded", timeout=30_000)
            if not self._fill_first(page, password_selectors, self.config.web_password or ""):
                raise JiraWebSessionError("Could not find Jira login password field.")
        if not self._click_first(page, submit_selectors):
            page.keyboard.press("Enter")

    @staticmethod
    def _fill_first(page: object, selectors: list[str | None], value: str) -> bool:
        for selector in selectors:
            if not selector:
                continue
            locator = page.locator(selector).first
            if locator.count() > 0 and locator.is_visible():
                locator.fill(value)
                return True
        return False

    @staticmethod
    def _click_first(page: object, selectors: list[str | None]) -> bool:
        for selector in selectors:
            if not selector:
                continue
            locator = page.locator(selector).first
            if locator.count() > 0 and locator.is_visible():
                locator.click()
                return True
        return False


def jira_cookie_is_accepted(config: Config, cookie_header: str) -> bool:
    if not cookie_header:
        return False
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        response = client.get(
            f"{config.jira_base_url}/secure/Dashboard.jspa",
            headers={"Cookie": cookie_header, "Accept": "text/html"},
        )
    if response.status_code >= 400:
        return False
    text = response.text
    return 'name="ajs-remote-user"' in text and "login-form" not in text
