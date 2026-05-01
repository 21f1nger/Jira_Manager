from __future__ import annotations

from typing import Any

import httpx

from jira_manager.config import Config


class JiraClient:
    def __init__(self, config: Config) -> None:
        if not config.token:
            raise RuntimeError("JIRA_TOKEN is empty. Configure .env first.")
        self._config = config

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self._config.auth_mode == "bearer":
            headers["Authorization"] = f"Bearer {self._config.token}"
        return headers

    def _auth(self) -> tuple[str, str] | None:
        if self._config.auth_mode != "basic":
            return None
        if not self._config.username:
            raise RuntimeError("JIRA_USERNAME is required when JIRA_AUTH_MODE=basic.")
        return (self._config.username, self._config.token)

    def search_issues(self, jql: str, *, max_results: int = 50) -> list[dict[str, Any]]:
        url = f"{self._config.jira_base_url}/rest/api/2/search"
        fields = [
            "summary",
            "status",
            "project",
            "assignee",
            "reporter",
            "created",
            "updated",
            "priority",
            "issuetype",
            "labels",
            "components",
        ]
        issues: list[dict[str, Any]] = []
        start_at = 0
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            while True:
                response = client.get(
                    url,
                    headers=self._headers(),
                    auth=self._auth(),
                    params={
                        "jql": jql,
                        "startAt": start_at,
                        "maxResults": max_results,
                        "fields": ",".join(fields),
                    },
                )
                response.raise_for_status()
                payload = response.json()
                batch = payload.get("issues", [])
                issues.extend(batch)
                start_at += len(batch)
                if start_at >= payload.get("total", 0) or not batch:
                    return issues

    def get_issue(self, issue_id_or_key: str) -> dict[str, Any]:
        url = f"{self._config.jira_base_url}/rest/api/2/issue/{issue_id_or_key}"
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            response = client.get(url, headers=self._headers(), auth=self._auth())
            response.raise_for_status()
            return response.json()

    def list_projects(self) -> list[dict[str, Any]]:
        url = f"{self._config.jira_base_url}/rest/api/2/project"
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            response = client.get(url, headers=self._headers(), auth=self._auth())
            response.raise_for_status()
            return list(response.json())

    def get_project(self, project_key_or_id: str) -> dict[str, Any]:
        url = f"{self._config.jira_base_url}/rest/api/2/project/{project_key_or_id}"
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            response = client.get(url, headers=self._headers(), auth=self._auth())
            response.raise_for_status()
            return response.json()

    def list_project_issue_types(self, project_key_or_id: str) -> list[dict[str, Any]]:
        return list(self.get_project(project_key_or_id).get("issueTypes") or [])
