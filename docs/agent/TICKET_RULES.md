# Ticket Rules

- Audience: `Hermes`, `assistant`
- Canonical for: `durable ticket handling skills`

## Rule Format

Use this format for new rules:

```md
### RULE-000: Short name

- Status: draft|active|retired
- Applies when:
- Evidence to check:
- Allowed action:
- Must ask operator when:
- Example Jira keys:
```

## Active Rules

### RULE-001: Project move request type safety

- Status: active
- Applies when: moving a Jira Service Management issue between projects.
- Evidence to check: target project, move update-fields form, current or exposed Customer Request Type field, summary, description, reporter, components, labels.
- Allowed action: when the operator explicitly requested the move, run `jira-manager move-issue` dry-run first; if Customer Request Type is empty, `Нет соответствия`, or exposed as required during the move, choose `--request-type` when supplied, otherwise use `config/request_type_rules.json` contextual rules, otherwise use the configured fallback. For ambiguous logistics requests, prefer `Консультация` when available.
- Must ask operator when: the target project is unknown, no valid request type can be selected, the request type choice is ambiguous and no fallback is acceptable, the dry-run shows warnings that cannot be repaired after move, or the live move was not explicitly confirmed.
- Example Jira keys:

### RULE-003: LOG request type context

- Status: active
- Applies when: moving an issue into project `LOG`.
- Evidence to check: summary, description, labels, components, visible key, and dry-run request-type decision.
- Allowed action: use `config/request_type_rules.json` keyword rules to choose logistics request types such as `WMS`, `WTIS (Поддержка логистики)`, `TMS`, `RMS`, `TDS`, or `SCP`; if no rule matches, use `Консультация`.
- Must ask operator when: the selected type looks semantically wrong in dry-run or Jira does not offer the planned request type.
- Example Jira keys:

## Draft Rules

### RULE-002: Unknown request type

- Status: draft
- Applies when: no active rule confidently matches the ticket.
- Evidence to check: summary, description, reporter, project, status, components, labels, comments.
- Allowed action: save the issue state locally and ask the operator what to do next.
- Must ask operator when: always.
- Example Jira keys:
