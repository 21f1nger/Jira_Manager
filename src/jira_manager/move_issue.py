from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin

import httpx

from jira_manager.config import Config
from jira_manager.jira_client import JiraClient
from jira_manager.request_type_rules import DEFAULT_FALLBACKS, decide_request_type, load_request_type_rules


REQUEST_TYPE_FALLBACKS = DEFAULT_FALLBACKS


@dataclass(frozen=True)
class HtmlField:
    tag: str
    attrs: dict[str, str]
    text: str = ""
    select_name: str | None = None


@dataclass(frozen=True)
class HtmlForm:
    attrs: dict[str, str]
    fields: list[HtmlField]


@dataclass(frozen=True)
class MovePlan:
    issue_id: str
    source_key: str
    source_project_key: str
    source_project_name: str
    source_status: str
    target_project_key: str
    target_project_id: str
    issue_type_name: str
    issue_type_id: str
    request_type: str | None
    request_type_action: str
    request_type_source: str
    request_type_reason: str
    request_type_rule: str | None
    update_fields: dict[str, str]
    removed_fields: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class MoveResult:
    before: MovePlan
    after_key: str
    after_project_key: str
    after_project_name: str
    after_status: str
    after_updated: str | None
    request_type_name: str | None = None
    request_type_action: str = "not-checked"


class JiraMoveError(RuntimeError):
    pass


class _FormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.forms: list[HtmlForm] = []
        self._current_form: dict[str, Any] | None = None
        self._current_select_name: str | None = None
        self._current_option_attrs: dict[str, str] | None = None
        self._current_option_text = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {key: value or "" for key, value in attrs}
        if tag == "form":
            self._current_form = {"attrs": attrs_dict, "fields": []}
            return
        if self._current_form is None:
            return
        if tag in {"input", "select", "textarea", "button"}:
            self._current_form["fields"].append(HtmlField(tag=tag, attrs=attrs_dict))
            if tag == "select":
                self._current_select_name = attrs_dict.get("name")
            return
        if tag == "option":
            self._current_option_attrs = attrs_dict
            self._current_option_text = ""

    def handle_data(self, data: str) -> None:
        if self._current_option_attrs is not None:
            self._current_option_text += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "option" and self._current_form is not None and self._current_option_attrs is not None:
            self._current_form["fields"].append(
                HtmlField(
                    tag="option",
                    attrs=self._current_option_attrs,
                    text=" ".join(self._current_option_text.split()),
                    select_name=self._current_select_name,
                )
            )
            self._current_option_attrs = None
            self._current_option_text = ""
            return
        if tag == "select":
            self._current_select_name = None
            return
        if tag == "form" and self._current_form is not None:
            self.forms.append(
                HtmlForm(
                    attrs=self._current_form["attrs"],
                    fields=self._current_form["fields"],
                )
            )
            self._current_form = None


def parse_forms(html: str) -> list[HtmlForm]:
    parser = _FormParser()
    parser.feed(html)
    return parser.forms


def jira_form(html: str) -> HtmlForm:
    for form in parse_forms(html):
        if form.attrs.get("name") == "jiraform":
            return form
    if "Сессия Закончена" in html or "Время вашей сессии истекло" in html or "SessionTimeout" in html:
        raise JiraMoveError("Jira web session expired. Refresh Jira web cookies through login-web or Playwright.")
    raise JiraMoveError("Jira move form was not found in response.")


def form_token(form: HtmlForm) -> str:
    for field in form.fields:
        if field.attrs.get("name") == "atl_token":
            return field.attrs.get("value", "")
    raise JiraMoveError("Jira atl_token was not found in move form.")


def default_form_data(form: HtmlForm) -> dict[str, str]:
    data: dict[str, str] = {}
    selected_values: dict[str, str] = {}
    seen_selects: set[str] = set()

    for field in form.fields:
        name = field.attrs.get("name")
        if field.tag == "input" and name:
            input_type = field.attrs.get("type", "text")
            if input_type not in {"submit", "button", "file", "image"}:
                data[name] = field.attrs.get("value", "")
        elif field.tag == "textarea" and name:
            data[name] = field.attrs.get("value", "")
        elif field.tag == "select" and name:
            seen_selects.add(name)
        elif field.tag == "option" and field.select_name:
            if field.attrs.get("selected") is not None:
                selected_values[field.select_name] = field.attrs.get("value", "")

    for select_name in seen_selects:
        data[select_name] = selected_values.get(select_name, data.get(select_name, ""))
    return data


def set_select_by_text(form: HtmlForm, data: dict[str, str], field_name: str, wanted_text: str) -> bool:
    for field in form.fields:
        if field.tag == "option" and field.select_name == field_name and field.text == wanted_text:
            data[field_name] = field.attrs.get("value", "")
            return True
    return False


def set_select_by_request_type(form: HtmlForm, data: dict[str, str], field_name: str, wanted_text: str) -> bool:
    if set_select_by_text(form, data, field_name, wanted_text):
        return True
    normalized_wanted = wanted_text.casefold()
    candidates = [
        field
        for field in form.fields
        if field.tag == "option"
        and field.select_name == field_name
        and field.text
        and field.text.casefold() != "нет соответствия"
        and (normalized_wanted in field.text.casefold() or field.text.casefold() in normalized_wanted)
    ]
    if not candidates:
        return False
    selected = sorted(candidates, key=lambda item: len(item.text))[0]
    data[field_name] = selected.attrs.get("value", "")
    return True


def request_type_field_names(form: HtmlForm) -> list[str]:
    names = []
    for field in form.fields:
        name = field.attrs.get("name")
        field_id = field.attrs.get("id")
        if name == "customfield_10001" or field_id == "customfield_10001":
            names.append(name or field_id)
    return sorted(set(names))


def ensure_request_type(
    form: HtmlForm,
    data: dict[str, str],
    *,
    target_project_key: str,
    requested_type: str | None,
) -> tuple[str | None, str, list[str]]:
    warnings: list[str] = []
    request_type = requested_type or REQUEST_TYPE_FALLBACKS.get(target_project_key)
    field_names = request_type_field_names(form)
    if not request_type:
        return None, "not-configured", ["No request type fallback is configured for target project."]
    if not field_names:
        return request_type, "field-not-present", ["Customer Request Type field is not present on the move update form."]

    applied = False
    for field_name in field_names:
        if set_select_by_request_type(form, data, field_name, request_type):
            applied = True
        elif field_name in data:
            current = data.get(field_name, "")
            if not current or current == "-1":
                data[field_name] = request_type
                applied = True
            else:
                warnings.append(f"Customer Request Type already has a form value for {field_name}; keeping it.")
    if applied:
        return request_type, "set", warnings
    warnings.append(f"Could not find Customer Request Type option '{request_type}' in update form.")
    return request_type, "not-found", warnings


def issue_request_type_name(issue: dict[str, Any]) -> str | None:
    request_type = (issue.get("fields") or {}).get("customfield_10001")
    if not isinstance(request_type, dict):
        return None
    nested = request_type.get("requestType")
    if not isinstance(nested, dict):
        return None
    return nested.get("name")


def choose_request_type(
    valid_request_types: list[dict[str, Any]],
    *,
    requested_type: str | None,
) -> dict[str, Any] | None:
    if not valid_request_types:
        return None
    selectable = [
        item
        for item in valid_request_types
        if str(item.get("name") or "").strip() and str(item.get("name") or "").casefold() != "нет соответствия"
    ]
    names = {str(item.get("name") or "").casefold(): item for item in selectable}
    wanted = [requested_type, "Другое", "Консультация"]
    for name in wanted:
        if not name:
            continue
        normalized_name = name.casefold()
        if normalized_name in names:
            return names[normalized_name]
        contained = [
            item
            for item in selectable
            if normalized_name in str(item.get("name") or "").casefold()
            or str(item.get("name") or "").casefold() in normalized_name
        ]
        if contained:
            return sorted(contained, key=lambda item: len(str(item.get("name") or "")))[0]
    return None


def request_type_form_value(request_type: dict[str, Any], *, issue_type_id: str, project_id: str) -> str:
    portal_key = request_type.get("portalKey")
    request_type_key = request_type.get("key")
    if not portal_key or not request_type_key:
        raise JiraMoveError("Selected Customer Request Type has no portalKey/key in Jira response.")
    return f"{portal_key}/{request_type_key},{issue_type_id},{project_id},false"


def issue_summary(issue: dict[str, Any]) -> dict[str, str | None]:
    fields = issue.get("fields") or {}
    project = fields.get("project") or {}
    status = fields.get("status") or {}
    return {
        "id": issue.get("id"),
        "key": issue.get("key"),
        "project_key": project.get("key"),
        "project_name": project.get("name"),
        "status": status.get("name"),
        "summary": fields.get("summary"),
        "updated": fields.get("updated"),
    }


def resolve_project(projects: list[dict[str, Any]], project_key: str) -> dict[str, Any] | None:
    project_key = project_key.upper()
    for project in projects:
        if str(project.get("key") or "").upper() == project_key:
            return project
    return None


def resolve_issue_type(issue_types: list[dict[str, Any]], issue_type_name: str) -> dict[str, Any] | None:
    normalized = issue_type_name.casefold()
    for issue_type in issue_types:
        if str(issue_type.get("name") or "").casefold() == normalized:
            return issue_type
    return None


class JiraWebMoveClient:
    def __init__(self, config: Config, *, web_cookie: str) -> None:
        if not web_cookie:
            raise JiraMoveError("Jira web cookies are required for Jira move web-actions.")
        self.config = config
        self.web_cookie = web_cookie
        self.rest = JiraClient(config)

    def _headers(self, *, referer: str | None = None) -> dict[str, str]:
        headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.9",
            "Cookie": self.web_cookie,
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) JiraManager/0.1",
        }
        if referer:
            headers["Referer"] = referer
            headers["Origin"] = self.config.jira_base_url
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        return headers

    def _json_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Cookie": self.web_cookie,
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) JiraManager/0.1",
        }

    def _follow_redirects(self, client: httpx.Client, response: httpx.Response) -> httpx.Response:
        while response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("location")
            if not location:
                break
            response = client.get(urljoin(str(response.url), location), headers=self._headers())
        return response

    def prepare_move(
        self,
        issue_id_or_key: str,
        *,
        target_project_key: str,
        issue_type_name: str = "Обслуживание",
        request_type: str | None = None,
    ) -> tuple[MovePlan, str, HtmlForm]:
        target_project_key = target_project_key.upper()
        projects = self.rest.list_projects()
        target_project = resolve_project(projects, target_project_key)
        if target_project is None:
            known = ", ".join(sorted(str(project.get("key")) for project in projects if project.get("key")))
            raise JiraMoveError(f"Unknown target project '{target_project_key}'. Available project keys: {known}")
        target_project_id = str(target_project.get("id") or "")
        if not target_project_id:
            raise JiraMoveError(f"Target project '{target_project_key}' has no Jira id in REST response.")
        issue_types = list(target_project.get("issueTypes") or [])
        if not issue_types:
            issue_types = self.rest.list_project_issue_types(target_project_key)
        issue_type = resolve_issue_type(issue_types, issue_type_name)
        if issue_type is None:
            known_issue_types = ", ".join(
                sorted(str(item.get("name")) for item in issue_types if item.get("name"))
            )
            raise JiraMoveError(
                f"Unknown issue type '{issue_type_name}' for project {target_project_key}. "
                f"Available issue types: {known_issue_types}"
            )
        issue_type_id = str(issue_type.get("id") or "")
        if not issue_type_id:
            raise JiraMoveError(
                f"Issue type '{issue_type_name}' for project {target_project_key} has no Jira id in REST response."
            )

        issue = self.rest.get_issue(issue_id_or_key)
        before = issue_summary(issue)
        issue_id = before["id"]
        if not issue_id:
            raise JiraMoveError("Jira issue id is missing in REST response.")
        request_type_decision = decide_request_type(
            issue,
            target_project_key=target_project_key,
            explicit_request_type=request_type,
            rules=load_request_type_rules(self.config.request_type_rules_path),
        )

        with httpx.Client(timeout=30.0, follow_redirects=False) as client:
            first = client.get(
                f"{self.config.jira_base_url}/secure/MoveIssue!default.jspa",
                headers=self._headers(),
                params={"id": issue_id},
            )
            first.raise_for_status()
            first_form = jira_form(first.text)
            first_token = form_token(first_form)
            first_data = {
                "pid": target_project_id,
                "issuetype": issue_type_id,
                "id": issue_id,
                "atl_token": first_token,
                "Далее >>": "Далее >>",
            }
            second = client.post(
                f"{self.config.jira_base_url}/secure/{first_form.attrs.get('action', 'MoveIssue.jspa')}",
                headers=self._headers(referer=str(first.url)),
                data=first_data,
            )
            second = self._follow_redirects(client, second)
            second.raise_for_status()
            update_form = jira_form(second.text)
            update_data = default_form_data(update_form)
            chosen_request_type, request_type_action, warnings = ensure_request_type(
                update_form,
                update_data,
                target_project_key=target_project_key,
                requested_type=request_type_decision.request_type_name,
            )
            update_data["Далее >>"] = "Далее >>"

        plan = MovePlan(
            issue_id=str(issue_id),
            source_key=str(before["key"] or ""),
            source_project_key=str(before["project_key"] or ""),
            source_project_name=str(before["project_name"] or ""),
            source_status=str(before["status"] or ""),
            target_project_key=target_project_key,
            target_project_id=target_project_id,
            issue_type_name=issue_type_name,
            issue_type_id=issue_type_id,
            request_type=chosen_request_type,
            request_type_action=request_type_action,
            request_type_source=request_type_decision.source,
            request_type_reason=request_type_decision.reason,
            request_type_rule=request_type_decision.matched_rule,
            update_fields=update_data,
            warnings=warnings,
        )
        return plan, str(second.url), update_form

    def execute_move(self, plan: MovePlan, update_referer: str, update_form: HtmlForm) -> MoveResult:
        with httpx.Client(timeout=30.0, follow_redirects=False) as client:
            update_response = client.post(
                f"{self.config.jira_base_url}/secure/{update_form.attrs.get('action', 'MoveIssueUpdateFields.jspa')}",
                headers=self._headers(referer=update_referer),
                data=plan.update_fields,
            )
            update_response = self._follow_redirects(client, update_response)
            update_response.raise_for_status()
            confirm_form = jira_form(update_response.text)
            confirm_data = {
                "confirm": "true",
                "id": plan.issue_id,
                "Переместить": "Переместить",
                "atl_token": form_token(confirm_form),
            }
            confirm_response = client.post(
                f"{self.config.jira_base_url}/secure/{confirm_form.attrs.get('action', 'MoveIssueConfirm.jspa')}",
                headers=self._headers(referer=str(update_response.url)),
                data=confirm_data,
            )
            self._follow_redirects(client, confirm_response)

        after_issue = self.rest.get_issue(plan.issue_id)
        after = issue_summary(after_issue)
        if after["project_key"] != plan.target_project_key:
            raise JiraMoveError(
                f"Move confirmation finished, but issue is still in project {after['project_key']}."
            )
        request_type_action = "kept"
        request_type_name = issue_request_type_name(after_issue)
        if not request_type_name:
            request_type_name, request_type_action = self.ensure_issue_request_type(
                issue_id=plan.issue_id,
                issue_key=str(after["key"] or ""),
                project_id=plan.target_project_id,
                issue_type_id=plan.issue_type_id,
                requested_type=plan.request_type,
            )
        return MoveResult(
            before=plan,
            after_key=str(after["key"] or ""),
            after_project_key=str(after["project_key"] or ""),
            after_project_name=str(after["project_name"] or ""),
            after_status=str(after["status"] or ""),
            after_updated=after["updated"],
            request_type_name=request_type_name,
            request_type_action=request_type_action,
        )

    def valid_request_types(self, *, issue_id: str, project_id: str, issue_type_id: str) -> list[dict[str, Any]]:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            response = client.get(
                f"{self.config.jira_base_url}/rest/servicedesk/1/servicedesk/request/edit/{issue_id}/request-types",
                headers=self._json_headers(),
                params={"issueTypeId": issue_type_id, "projectId": project_id, "query": ""},
            )
            response.raise_for_status()
            return list(response.json().get("validRequestTypes") or [])

    def ensure_issue_request_type(
        self,
        *,
        issue_id: str,
        issue_key: str,
        project_id: str,
        issue_type_id: str,
        requested_type: str | None,
    ) -> tuple[str, str]:
        valid_request_types = self.valid_request_types(
            issue_id=issue_id,
            project_id=project_id,
            issue_type_id=issue_type_id,
        )
        selected = choose_request_type(valid_request_types, requested_type=requested_type)
        if not selected:
            names = ", ".join(str(item.get("name")) for item in valid_request_types if item.get("name"))
            raise JiraMoveError(
                "Customer Request Type is empty after move and no safe fallback was found. "
                f"Available request types: {names}"
            )
        form_value = request_type_form_value(selected, issue_type_id=issue_type_id, project_id=project_id)
        with httpx.Client(timeout=30.0, follow_redirects=False) as client:
            edit_response = client.get(
                f"{self.config.jira_base_url}/secure/EditIssue!default.jspa",
                headers=self._headers(),
                params={"id": issue_id},
            )
            edit_response.raise_for_status()
            edit_forms = parse_forms(edit_response.text)
            edit_form = next((form for form in edit_forms if form.attrs.get("id") == "issue-edit"), None)
            if edit_form is None:
                raise JiraMoveError("Jira edit issue form was not found while setting Customer Request Type.")
            edit_data = default_form_data(edit_form)
            edit_data["customfield_10001"] = form_value
            edit_data["Обновить"] = "Обновить"
            submit_response = client.post(
                f"{self.config.jira_base_url}{edit_form.attrs.get('action', '/secure/EditIssue.jspa')}",
                headers=self._headers(referer=str(edit_response.url)),
                data=edit_data,
            )
            submit_response = self._follow_redirects(client, submit_response)
            submit_response.raise_for_status()

        issue = self.rest.get_issue(issue_id)
        request_type_name = issue_request_type_name(issue)
        if not request_type_name:
            raise JiraMoveError(
                f"Customer Request Type is still empty after trying to set '{selected.get('name')}'."
            )
        if request_type_name == "Нет соответствия":
            raise JiraMoveError("Customer Request Type is still 'Нет соответствия' after update.")
        return request_type_name, "set-after-move"
