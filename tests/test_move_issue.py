from __future__ import annotations

import pytest

from jira_manager.move_issue import (
    JiraMoveError,
    choose_request_type,
    default_form_data,
    ensure_request_type,
    jira_form,
    parse_forms,
    request_type_form_value,
    resolve_issue_type,
    resolve_project,
)


def test_parse_jira_form_and_token() -> None:
    html = """
    <form name="jiraform" action="MoveIssue.jspa">
      <input name="id" value="10001">
      <input name="atl_token" value="token-1">
      <input name="pid" value="10900">
    </form>
    """

    form = jira_form(html)

    assert form.attrs["action"] == "MoveIssue.jspa"
    assert default_form_data(form)["atl_token"] == "token-1"


def test_ensure_request_type_sets_matching_option() -> None:
    html = """
    <form name="jiraform" action="MoveIssueUpdateFields.jspa">
      <select name="customfield_10001" id="customfield_10001">
        <option value="-1" selected="selected">Нет соответствия</option>
        <option value="10001">Консультация</option>
      </select>
      <input name="id" value="10001">
    </form>
    """
    form = jira_form(html)
    data = default_form_data(form)

    request_type, action, warnings = ensure_request_type(
        form,
        data,
        target_project_key="HD",
        requested_type=None,
    )

    assert request_type == "Консультация"
    assert action == "set"
    assert warnings == []
    assert data["customfield_10001"] == "10001"


def test_ensure_request_type_warns_when_field_absent() -> None:
    html = """
    <form name="jiraform" action="MoveIssueUpdateFields.jspa">
      <input name="id" value="10001">
    </form>
    """
    form = parse_forms(html)[0]
    data = default_form_data(form)

    request_type, action, warnings = ensure_request_type(
        form,
        data,
        target_project_key="HD",
        requested_type="Консультация",
    )

    assert request_type == "Консультация"
    assert action == "field-not-present"
    assert warnings


def test_ensure_request_type_matches_contained_form_option() -> None:
    html = """
    <form name="jiraform" action="MoveIssueUpdateFields.jspa">
      <select name="customfield_10001" id="customfield_10001">
        <option value="-1" selected="selected">Нет соответствия</option>
        <option value="10002">RMS Рабочее место розницы</option>
      </select>
      <input name="id" value="10001">
    </form>
    """
    form = jira_form(html)
    data = default_form_data(form)

    request_type, action, warnings = ensure_request_type(
        form,
        data,
        target_project_key="LOG",
        requested_type="RMS",
    )

    assert request_type == "RMS"
    assert action == "set"
    assert warnings == []
    assert data["customfield_10001"] == "10002"


def test_jira_form_reports_expired_session() -> None:
    with pytest.raises(JiraMoveError, match="web session expired"):
        jira_form("<html><title>Время вашей сессии истекло - Jira</title></html>")


def test_choose_request_type_prefers_requested_then_safe_fallbacks() -> None:
    valid = [
        {"name": "WMS", "portalKey": "lgst", "key": "wms-key"},
        {"name": "Другое", "portalKey": "lgst", "key": "other-key"},
        {"name": "Консультация", "portalKey": "lgst", "key": "consult-key"},
    ]

    assert choose_request_type(valid, requested_type="WMS")["key"] == "wms-key"
    assert choose_request_type(valid, requested_type="Missing")["key"] == "other-key"


def test_choose_request_type_matches_contained_name_and_skips_no_match() -> None:
    valid = [
        {"name": "Нет соответствия", "portalKey": "lgst", "key": "empty"},
        {"name": "RMS Рабочее место розницы", "portalKey": "lgst", "key": "rms-key"},
        {"name": "Консультация", "portalKey": "lgst", "key": "consult-key"},
    ]

    assert choose_request_type(valid, requested_type="RMS")["key"] == "rms-key"
    assert choose_request_type(valid, requested_type=None)["key"] == "consult-key"


def test_request_type_form_value() -> None:
    value = request_type_form_value(
        {"portalKey": "lgst", "key": "consult-key"},
        issue_type_id="10000",
        project_id="10702",
    )

    assert value == "lgst/consult-key,10000,10702,false"


def test_resolve_project_by_key_case_insensitive() -> None:
    projects = [
        {"key": "HD", "id": "10000", "name": "Help Desk"},
        {"key": "LOG", "id": "10702", "name": "Логистика"},
    ]

    assert resolve_project(projects, "log") == projects[1]
    assert resolve_project(projects, "missing") is None


def test_resolve_issue_type_by_name_case_insensitive() -> None:
    issue_types = [
        {"name": "Обслуживание", "id": "10000", "subtask": False},
        {"name": "Инцидент", "id": "10001", "subtask": False},
    ]

    assert resolve_issue_type(issue_types, "обслуживание") == issue_types[0]
    assert resolve_issue_type(issue_types, "missing") is None
