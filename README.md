# Jira Manager

Локальный проект для мониторинга Jira-очереди, накопления истории заявок в SQLite и постепенного обучения ИИ-сотрудника Hermes через Markdown-правила.

## Принципы

- Все команды запускаются через проектный `uv`: `./uv/uv`.
- Python-часть собирает факты из Jira и хранит историю состояний.
- Markdown-часть хранит инструкции, методологию и навыки агента.
- Агент не меняет Jira автоматически без явного правила или подтверждения оператора.

## Быстрый старт

```bash
cd /Users/jo/RDP/Scripts/Jira_manager
./uv/uv sync
cp .env.example .env
./uv/uv run jira-manager init-db
./uv/uv run jira-manager poll-once
```

На macOS можно запускать проект двойным кликом по:

[Jira_manager.command](Jira_manager.command)

## Переменные окружения

Смотри `.env.example`.

Минимальный вариант для Personal Access Token:

```bash
JIRA_BASE_URL=https://jira.vseinstrumenti.ru
JIRA_AUTH_MODE=bearer
JIRA_TOKEN=...
JIRA_DEFAULT_JQL='project = HD AND status = "ОЖИДАНИЕ ОБРАБОТКИ" ORDER BY created ASC'
```

Для автоматического обновления Jira web-cookie через Playwright:

```bash
JIRA_WEB_USERNAME=...
JIRA_WEB_PASSWORD=...
JIRA_WEB_LOGIN_URL=https://jira.vseinstrumenti.ru/login.jsp
JIRA_WEB_STORAGE_STATE=data/jira_web_state.json
JIRA_WEB_HEADLESS=true
```

## Основные команды

```bash
./uv/uv run jira-manager init-db
./uv/uv run jira-manager poll-once
./uv/uv run jira-manager watch --interval 60
./uv/uv run jira-manager list-issues --limit 20
./uv/uv run jira-manager list-projects
./uv/uv run jira-manager list-issue-types --project LOG
./uv/uv run jira-manager fetch-issue HD-1107834
./uv/uv run jira-manager refresh-known
./uv/uv run jira-manager collect-once
./uv/uv run jira-manager collect-auto --interval 60 --limit 50
./uv/uv run jira-manager web-viewer --host 127.0.0.1 --port 8765
./uv/uv run jira-manager login-web --force --check
./uv/uv run jira-manager move-issue ISSUE-123 --to FD
./uv/uv run jira-manager move-issue ISSUE-123 --to FD --confirm
./uv/uv run jira-manager menu
```

`collect-auto` запускает сборщик в цикле и держит на экране живую таблицу последних 50 текущих состояний из базы. Остановка: `Ctrl+C`.

`web-viewer` запускает локальную веб-страницу с живой таблицей заявок, фильтрами, детальной панелью и drawer-панелью автоматизаций. Текущий viewer не пишет в Jira: он управляет только локальными стратегиями, proposed actions и Codex agent tasks.

`login-web` обновляет Jira web-сессию через Playwright в headless-режиме и сохраняет cookies в `JIRA_WEB_STORAGE_STATE`.

`list-projects` показывает проекты, доступные текущему Jira token. `list-issue-types --project KEY` показывает типы задач конкретного проекта. `move-issue --to KEY --issue-type NAME` берет Jira project id и issue type id из Jira, поэтому новые проекты и типы задач не нужно добавлять в Python вручную.

`move-issue` перемещает заявку между известными проектами через Jira web-actions. Само перемещение выполняется HTTP-запросами, а Playwright используется только для автоматического получения или обновления cookies. По умолчанию команда делает dry-run: читает заявку, проходит подготовительные шаги Jira move wizard, показывает план перемещения, Customer Request Type и предупреждения, но не нажимает финальное подтверждение. Живое перемещение выполняется только с `--confirm`.

Для `move-issue` нужен активный браузерный cookie Jira:

```bash
JIRA_WEB_COOKIE='JSESSIONID=...; atlassian.xsrf.token=...'
```

Cookie можно положить в локальный `.env`, передать разово через `--web-cookie` или получить автоматически через Playwright. Предпочтительный режим для эксплуатации: хранить логин/пароль в `.env`, а cookies держать в локальном storage state `data/jira_web_state.json`. Если Jira показывает поле Customer Request Type в форме обновления полей, команда выставляет запрошенный `--request-type` или fallback для целевого проекта. Для `HD`, `LOG` и `FD` fallback сейчас `Консультация`.

Выбор Customer Request Type теперь настраивается в [config/request_type_rules.json](config/request_type_rules.json). Приоритет такой: явный `--request-type`, затем контекстные правила по тексту заявки для целевого проекта, затем fallback проекта. Dry-run показывает источник решения и сработавшее правило.

## Модель данных

- `issues`: одна строка на стабильный Jira `issue.id`, хранит последнее известное состояние и доступность записи в Jira.
- `issue_keys`: все известные видимые ключи заявки, включая ключи до и после переноса между проектами.
- `issue_snapshots`: история наблюдений; каждый снимок связан с `issue.id` и хранит видимый ключ на момент наблюдения.
- `issue_events`: технические события проверки, например `not_found`, `forbidden` или `refresh_failed`.

`poll-once` собирает текущую очередь по JQL. `refresh-known` обновляет все уже известные заявки напрямую по стабильному Jira `issue.id`, чтобы продолжать историю после ухода заявки из исходной очереди или проекта. Если Jira возвращает `404`, `403` или сетевую ошибку, команда не падает, а обновляет `current_availability` и пишет событие в `issue_events`.

## Для ИИ-агента

Начинать чтение с [AGENTS.md](AGENTS.md), затем открыть документы из `docs/`.

Промежуточные цели и будущие идеи хранятся в [docs/ROADMAP.md](docs/ROADMAP.md).

Архитектура web viewer и границы автоматизаций описаны в [docs/WEB_VIEWER.md](docs/WEB_VIEWER.md).
