from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any


DEFAULT_FALLBACKS = {
    "HD": "Консультация",
    "LOG": "Консультация",
    "SAUTO": "Форма заказа",
    "FD": "Консультация",
}


@dataclass(frozen=True)
class RequestTypeRule:
    name: str
    projects: tuple[str, ...]
    request_type: str
    keywords: tuple[str, ...]
    priority: int = 100


@dataclass(frozen=True)
class RequestTypeDecision:
    request_type_name: str | None
    source: str
    reason: str
    matched_rule: str | None = None


@dataclass(frozen=True)
class RequestTypeRuleSet:
    fallbacks: dict[str, str]
    rules: tuple[RequestTypeRule, ...]


def load_request_type_rules(path: Path) -> RequestTypeRuleSet:
    if not path.exists():
        return RequestTypeRuleSet(fallbacks=DEFAULT_FALLBACKS, rules=())
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw_fallbacks = payload.get("fallbacks") or {}
    fallbacks = {**DEFAULT_FALLBACKS, **{str(key).upper(): str(value) for key, value in raw_fallbacks.items()}}
    rules = []
    for raw_rule in payload.get("rules") or []:
        rules.append(
            RequestTypeRule(
                name=str(raw_rule["name"]),
                projects=tuple(str(project).upper() for project in raw_rule.get("projects") or []),
                request_type=str(raw_rule["request_type"]),
                keywords=tuple(str(keyword).casefold() for keyword in raw_rule.get("keywords") or []),
                priority=int(raw_rule.get("priority", 100)),
            )
        )
    return RequestTypeRuleSet(fallbacks=fallbacks, rules=tuple(rules))


def _text_from_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, list):
        return " ".join(_text_from_value(item) for item in value)
    if isinstance(value, dict):
        parts: list[str] = []
        for key in ("text", "value", "name", "displayName"):
            if key in value:
                parts.append(_text_from_value(value.get(key)))
        if value.get("content"):
            parts.append(_text_from_value(value.get("content")))
        return " ".join(parts)
    return str(value)


def issue_context_text(issue: dict[str, Any]) -> str:
    fields = issue.get("fields") or {}
    values = [
        issue.get("key"),
        fields.get("summary"),
        fields.get("description"),
        fields.get("labels"),
        fields.get("components"),
        fields.get("customfield_10000"),
        fields.get("customfield_10002"),
    ]
    return " ".join(_text_from_value(value) for value in values).casefold()


def decide_request_type(
    issue: dict[str, Any],
    *,
    target_project_key: str,
    explicit_request_type: str | None,
    rules: RequestTypeRuleSet,
) -> RequestTypeDecision:
    target_project_key = target_project_key.upper()
    if explicit_request_type:
        return RequestTypeDecision(
            request_type_name=explicit_request_type,
            source="explicit",
            reason="operator supplied --request-type",
        )

    context = issue_context_text(issue)
    matches: list[tuple[int, int, RequestTypeRule, list[str]]] = []
    for rule in rules.rules:
        if target_project_key not in rule.projects:
            continue
        matched_keywords = [keyword for keyword in rule.keywords if keyword and keyword in context]
        if matched_keywords:
            matches.append((rule.priority, -len(matched_keywords), rule, matched_keywords))

    if matches:
        _, _, rule, matched_keywords = sorted(matches, key=lambda item: (item[0], item[1], item[2].name))[0]
        return RequestTypeDecision(
            request_type_name=rule.request_type,
            source="rule",
            reason=f"matched keywords: {', '.join(matched_keywords[:5])}",
            matched_rule=rule.name,
        )

    fallback = rules.fallbacks.get(target_project_key)
    if fallback:
        return RequestTypeDecision(
            request_type_name=fallback,
            source="fallback",
            reason=f"no contextual rule matched for {target_project_key}",
        )
    return RequestTypeDecision(
        request_type_name=None,
        source="unconfigured",
        reason=f"no fallback configured for {target_project_key}",
    )

