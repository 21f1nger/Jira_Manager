from __future__ import annotations

import json

from jira_manager.web_session import cookie_header_from_storage_state, cookie_has_jira_session


def test_cookie_header_from_storage_state_filters_domain_and_expiry(tmp_path) -> None:
    storage_state = tmp_path / "state.json"
    storage_state.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "JSESSIONID",
                        "value": "abc",
                        "domain": "jira.vseinstrumenti.ru",
                        "expires": -1,
                    },
                    {
                        "name": "atlassian.xsrf.token",
                        "value": "token",
                        "domain": ".jira.vseinstrumenti.ru",
                        "expires": 2_000_000_000,
                    },
                    {
                        "name": "expired",
                        "value": "old",
                        "domain": "jira.vseinstrumenti.ru",
                        "expires": 1,
                    },
                    {
                        "name": "other",
                        "value": "skip",
                        "domain": "example.com",
                        "expires": -1,
                    },
                ],
                "origins": [],
            }
        ),
        encoding="utf-8",
    )

    cookie_header = cookie_header_from_storage_state(
        storage_state,
        "https://jira.vseinstrumenti.ru",
        now=1_800_000_000,
    )

    assert cookie_header == "JSESSIONID=abc; atlassian.xsrf.token=token"
    assert cookie_has_jira_session(cookie_header)


def test_cookie_header_from_missing_storage_state_is_empty(tmp_path) -> None:
    assert cookie_header_from_storage_state(tmp_path / "missing.json", "https://jira.vseinstrumenti.ru") == ""
