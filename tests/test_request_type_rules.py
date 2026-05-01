from __future__ import annotations

import json

from jira_manager.request_type_rules import decide_request_type, load_request_type_rules


def test_decide_request_type_uses_explicit_value(tmp_path) -> None:
    rules_path = tmp_path / "rules.json"
    rules_path.write_text(json.dumps({"rules": []}), encoding="utf-8")

    decision = decide_request_type(
        {"fields": {"summary": "WMS остатки"}},
        target_project_key="LOG",
        explicit_request_type="Консультация",
        rules=load_request_type_rules(rules_path),
    )

    assert decision.request_type_name == "Консультация"
    assert decision.source == "explicit"


def test_decide_request_type_matches_project_keywords(tmp_path) -> None:
    rules_path = tmp_path / "rules.json"
    rules_path.write_text(
        json.dumps(
            {
                "fallbacks": {"LOG": "Консультация"},
                "rules": [
                    {
                        "name": "log-wms",
                        "projects": ["LOG"],
                        "request_type": "WMS",
                        "keywords": ["склад", "остат"],
                        "priority": 10,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    decision = decide_request_type(
        {"fields": {"summary": "Не сходятся остатки на складе"}},
        target_project_key="LOG",
        explicit_request_type=None,
        rules=load_request_type_rules(rules_path),
    )

    assert decision.request_type_name == "WMS"
    assert decision.source == "rule"
    assert decision.matched_rule == "log-wms"


def test_decide_request_type_uses_fallback_when_no_rule_matches(tmp_path) -> None:
    rules_path = tmp_path / "rules.json"
    rules_path.write_text(
        json.dumps({"fallbacks": {"LOG": "Консультация"}, "rules": []}, ensure_ascii=False),
        encoding="utf-8",
    )

    decision = decide_request_type(
        {"fields": {"summary": "Нужна консультация"}},
        target_project_key="LOG",
        explicit_request_type=None,
        rules=load_request_type_rules(rules_path),
    )

    assert decision.request_type_name == "Консультация"
    assert decision.source == "fallback"
