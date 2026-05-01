const state = {
  issues: [],
  selectedIssueId: null,
  openDetails: new Set(),
};

const els = {
  revision: document.querySelector("#revision"),
  issuesBody: document.querySelector("#issuesBody"),
  searchInput: document.querySelector("#searchInput"),
  projectFilter: document.querySelector("#projectFilter"),
  statusFilter: document.querySelector("#statusFilter"),
  availabilityFilter: document.querySelector("#availabilityFilter"),
  detailBody: document.querySelector("#detailBody"),
  refreshButton: document.querySelector("#refreshButton"),
  automationButton: document.querySelector("#automationButton"),
  automationDrawer: document.querySelector("#automationDrawer"),
  drawerBackdrop: document.querySelector("#drawerBackdrop"),
  closeDrawerButton: document.querySelector("#closeDrawerButton"),
  strategyList: document.querySelector("#strategyList"),
  actionsList: document.querySelector("#actionsList"),
  agentTasksList: document.querySelector("#agentTasksList"),
  codexTaskButton: document.querySelector("#codexTaskButton"),
};

function fmt(value) {
  return value || "-";
}

function escapeHtml(value) {
  return String(fmt(value))
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function shortDate(value) {
  if (!value) return "-";
  return value.replace("T", " ").replace(/\.\d+/, "").replace(/\+\d\d:\d\d$/, "");
}

async function api(path, options) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`${response.status}: ${text}`);
  }
  return response.json();
}

function uniqueValues(items, key) {
  return [...new Set(items.map((item) => item[key]).filter(Boolean))].sort();
}

function syncSelect(select, values, placeholder) {
  const current = select.value;
  select.innerHTML = `<option value="">${placeholder}</option>`;
  values.forEach((value) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value;
    select.appendChild(option);
  });
  select.value = values.includes(current) ? current : "";
}

function filteredIssues() {
  const query = els.searchInput.value.trim().toLowerCase();
  return state.issues.filter((issue) => {
    const text = `${issue.current_issue_key || ""} ${issue.current_summary || ""}`.toLowerCase();
    return (
      (!query || text.includes(query)) &&
      (!els.projectFilter.value || issue.current_project_key === els.projectFilter.value) &&
      (!els.statusFilter.value || issue.current_status === els.statusFilter.value) &&
      (!els.availabilityFilter.value || issue.current_availability === els.availabilityFilter.value)
    );
  });
}

function renderIssues() {
  const rows = filteredIssues();
  els.issuesBody.innerHTML = "";
  rows.forEach((issue) => {
    const tr = document.createElement("tr");
    if (issue.jira_issue_id === state.selectedIssueId) tr.classList.add("selected");
    const availability = issue.current_availability || "active";
    tr.innerHTML = `
      <td>${escapeHtml(issue.current_issue_key)}</td>
      <td>${escapeHtml(issue.current_project_key)}</td>
      <td>${escapeHtml(issue.current_status)}</td>
      <td><span class="pill ${availability === "active" ? "" : "bad"}">${availability}</span></td>
      <td>${escapeHtml(issue.current_summary)}</td>
      <td>${shortDate(issue.last_seen_at)}</td>
    `;
    tr.addEventListener("click", () => selectIssue(issue.jira_issue_id));
    els.issuesBody.appendChild(tr);
  });
}

async function loadIssues() {
  const data = await api("/api/issues?limit=200");
  state.issues = data.items;
  syncSelect(els.projectFilter, uniqueValues(state.issues, "current_project_key"), "All projects");
  syncSelect(els.statusFilter, uniqueValues(state.issues, "current_status"), "All statuses");
  syncSelect(els.availabilityFilter, uniqueValues(state.issues, "current_availability"), "All availability");
  renderIssues();
}

async function selectIssue(jiraIssueId) {
  state.selectedIssueId = jiraIssueId;
  els.codexTaskButton.disabled = false;
  renderIssues();
  const [issue, keys, snapshots, events] = await Promise.all([
    api(`/api/issues/${jiraIssueId}`),
    api(`/api/issues/${jiraIssueId}/keys`),
    api(`/api/issues/${jiraIssueId}/snapshots?limit=20`),
    api(`/api/issues/${jiraIssueId}/events?limit=20`),
  ]);
  els.detailBody.className = "detailContent";
  els.detailBody.innerHTML = `
    <dl class="kv">
      <dt>Key</dt><dd>${escapeHtml(issue.current_issue_key)}</dd>
      <dt>Project</dt><dd>${escapeHtml(issue.current_project_key)}</dd>
      <dt>Status</dt><dd>${escapeHtml(issue.current_status)}</dd>
      <dt>Summary</dt><dd>${escapeHtml(issue.current_summary)}</dd>
      <dt>Assignee</dt><dd>${escapeHtml(issue.current_assignee)}</dd>
      <dt>Reporter</dt><dd>${escapeHtml(issue.current_reporter)}</dd>
      <dt>Updated</dt><dd>${shortDate(issue.current_updated_at)}</dd>
      <dt>Seen</dt><dd>${shortDate(issue.last_seen_at)}</dd>
    </dl>
    <div class="subsection">
      <h3>Key Chain</h3>
      ${keys.items.map((item) => `<div class="listItem">${escapeHtml(item.issue_key)} · ${shortDate(item.first_seen_at)} -> ${shortDate(item.last_seen_at)}</div>`).join("") || '<div class="empty">No keys.</div>'}
    </div>
    <div class="subsection">
      <h3>Snapshots</h3>
      ${snapshots.items.map((item) => `<div class="listItem">${escapeHtml(item.observed_issue_key)} · ${escapeHtml(item.project_key)} · ${escapeHtml(item.status_name)} · ${shortDate(item.observed_at)}</div>`).join("") || '<div class="empty">No snapshots.</div>'}
    </div>
    <div class="subsection">
      <h3>Events</h3>
      ${events.items.map((item) => `<div class="listItem">${escapeHtml(item.event_type)} · ${shortDate(item.observed_at)} · ${escapeHtml(item.message)}</div>`).join("") || '<div class="empty">No events.</div>'}
    </div>
  `;
}

function openDrawer() {
  els.automationDrawer.removeAttribute("inert");
  els.automationDrawer.classList.add("open");
  els.drawerBackdrop.classList.add("open");
  els.automationDrawer.setAttribute("aria-hidden", "false");
  loadAutomation();
}

function closeDrawer() {
  els.automationDrawer.classList.remove("open");
  els.drawerBackdrop.classList.remove("open");
  els.automationDrawer.setAttribute("aria-hidden", "true");
  els.automationDrawer.setAttribute("inert", "");
}

async function loadAutomation() {
  const [strategies, actions, tasks] = await Promise.all([
    api("/api/automation/strategies"),
    api("/api/automation/proposed-actions?limit=20"),
    api("/api/automation/agent-tasks?limit=20"),
  ]);
  renderStrategies(strategies.items);
  renderActions(actions.items);
  renderAgentTasks(tasks.items);
}

function renderStrategies(strategies) {
  els.strategyList.innerHTML = strategies.map((strategy) => `
    <div class="strategy">
      <div>
        <strong>${escapeHtml(strategy.name)}</strong>
        <span>${escapeHtml(strategy.kind)} · ${escapeHtml(strategy.mode)} · ${strategy.enabled ? "enabled" : "disabled"}</span>
        <p>${escapeHtml(strategy.description)}</p>
      </div>
      <div class="strategyControls">
        <button type="button" data-toggle="${strategy.id}">${strategy.enabled ? "Disable" : "Enable"}</button>
        ${strategy.id === "duplicate-title-proposal" ? `<button type="button" data-dry-run="${strategy.id}">Dry-run</button>` : ""}
      </div>
    </div>
  `).join("");
  document.querySelectorAll("[data-toggle]").forEach((button) => {
    button.addEventListener("click", async () => {
      const strategy = strategies.find((item) => item.id === button.dataset.toggle);
      await api(`/api/automation/strategies/${strategy.id}`, {
        method: "POST",
        body: JSON.stringify({ enabled: !strategy.enabled, mode: strategy.mode }),
      });
      await loadAutomation();
    });
  });
  document.querySelectorAll("[data-dry-run]").forEach((button) => {
    button.addEventListener("click", async () => {
      await api(`/api/automation/strategies/${button.dataset.dryRun}/dry-run`, { method: "POST" });
      await loadAutomation();
    });
  });
}

function renderActions(actions) {
  els.actionsList.innerHTML = actions.map((action) => `
    <div class="listItem">
      <strong>${escapeHtml(action.issue_key || action.jira_issue_id)}</strong> · ${escapeHtml(action.action_type)} · ${escapeHtml(action.status)}<br>
      ${escapeHtml(action.payload.reason || action.payload.recommended_action || "")}
    </div>
  `).join("") || '<div class="empty">No proposed actions.</div>';
}

function actionLabel(action) {
  return {
    no_action: "Не требуется действие",
    ask_operator: "Спросить оператора",
    move_issue: "Предложить перенос",
    set_request_type: "Предложить тип запроса",
  }[action] || action || "-";
}

function renderTaskResponse(task) {
  if (!task.response) return "";
  const response = task.response;
  const jsonKey = `task-${task.id}-json`;
  return `
    <div class="agentResponse">
      <dl class="kv">
        <dt>Источник</dt><dd>${escapeHtml(task.runner)}</dd>
        <dt>Решение</dt><dd>${escapeHtml(actionLabel(response.action))}</dd>
        <dt>Уверенность</dt><dd>${escapeHtml(response.confidence)}</dd>
        <dt>Согласование</dt><dd>${response.requires_operator_approval ? "требуется" : "не требуется"}</dd>
        <dt>Цель</dt><dd>${escapeHtml(response.target_project)}</dd>
        <dt>Тип запроса</dt><dd>${escapeHtml(response.request_type)}</dd>
        <dt>Причина</dt><dd>${escapeHtml(response.reason)}</dd>
      </dl>
      <details data-detail-key="${jsonKey}" ${state.openDetails.has(jsonKey) ? "open" : ""}>
        <summary>JSON</summary>
        <pre>${escapeHtml(JSON.stringify(response, null, 2))}</pre>
      </details>
    </div>
  `;
}

function renderAgentTasks(tasks) {
  els.agentTasksList.innerHTML = tasks.map((task) => `
    <div class="listItem agentTask">
      <strong>${escapeHtml(task.issue_key || task.jira_issue_id)}</strong> · Task #${task.id} · ${escapeHtml(task.status)}${task.runner ? ` · ${escapeHtml(task.runner)}` : ""}<br>
      <details data-detail-key="task-${task.id}-prompt" ${state.openDetails.has(`task-${task.id}-prompt`) ? "open" : ""}>
        <summary>Промпт</summary>
        <p>${escapeHtml(task.prompt)}</p>
      </details>
      ${renderTaskResponse(task)}
      ${task.error ? `<p class="errorText">${escapeHtml(task.error)}</p>` : ""}
      ${task.status === "running" ? `<p>Codex анализирует заявку. Обновление появится после завершения команды.</p>` : ""}
      ${task.status === "pending" || task.status === "failed" ? `
        <textarea id="agentResponse${task.id}" name="agentResponse${task.id}" data-agent-response="${task.id}" aria-label="Codex JSON response for ${escapeHtml(task.issue_key || task.jira_issue_id)}" placeholder='{"confidence":0.7,"action":"ask_operator","reason":"...","requires_operator_approval":true}'></textarea>
        <div class="inlineControls">
          <button type="button" data-run-codex-agent="${task.id}">Запросить Codex</button>
          <button type="button" data-run-local-agent="${task.id}">Локальная эвристика</button>
          <button type="button" data-submit-agent-response="${task.id}">Отправить JSON</button>
        </div>
      ` : ""}
    </div>
  `).join("") || '<div class="empty">No agent tasks.</div>';
  document.querySelectorAll("[data-detail-key]").forEach((details) => {
    details.addEventListener("toggle", () => {
      if (details.open) {
        state.openDetails.add(details.dataset.detailKey);
      } else {
        state.openDetails.delete(details.dataset.detailKey);
      }
    });
  });
  document.querySelectorAll("[data-run-local-agent]").forEach((button) => {
    button.addEventListener("click", async () => {
      await api(`/api/automation/agent-tasks/${button.dataset.runLocalAgent}/run-local`, {
        method: "POST",
      });
      await loadAutomation();
    });
  });
  document.querySelectorAll("[data-run-codex-agent]").forEach((button) => {
    button.addEventListener("click", async () => {
      button.disabled = true;
      button.textContent = "Codex думает...";
      try {
        await api(`/api/automation/agent-tasks/${button.dataset.runCodexAgent}/run-codex`, {
          method: "POST",
        });
      } finally {
        await loadAutomation();
      }
    });
  });
  document.querySelectorAll("[data-submit-agent-response]").forEach((button) => {
    button.addEventListener("click", async () => {
      const taskId = button.dataset.submitAgentResponse;
      const textarea = document.querySelector(`[data-agent-response="${taskId}"]`);
      let response;
      try {
        response = JSON.parse(textarea.value);
      } catch {
        textarea.setCustomValidity("Response must be valid JSON.");
        textarea.reportValidity();
        return;
      }
      textarea.setCustomValidity("");
      await api(`/api/automation/agent-tasks/${taskId}/response`, {
        method: "POST",
        body: JSON.stringify({ response }),
      });
      await loadAutomation();
    });
  });
}

async function createCodexTask() {
  if (!state.selectedIssueId) return;
  els.codexTaskButton.disabled = true;
  els.codexTaskButton.textContent = "Codex думает...";
  try {
    const task = await api(`/api/automation/agent-tasks/codex-classify/${state.selectedIssueId}`, { method: "POST" });
    await api(`/api/automation/agent-tasks/${task.id}/run-codex`, { method: "POST" });
  } finally {
    els.codexTaskButton.disabled = false;
    els.codexTaskButton.textContent = "Запросить Codex";
    openDrawer();
  }
}

async function refreshAll() {
  await loadIssues();
  await loadAutomation();
}

els.refreshButton.addEventListener("click", refreshAll);
els.automationButton.addEventListener("click", openDrawer);
els.closeDrawerButton.addEventListener("click", closeDrawer);
els.drawerBackdrop.addEventListener("click", closeDrawer);
els.codexTaskButton.addEventListener("click", createCodexTask);
[els.searchInput, els.projectFilter, els.statusFilter, els.availabilityFilter].forEach((el) => {
  el.addEventListener("input", renderIssues);
});

const stream = new EventSource("/api/stream");
stream.addEventListener("revision", async (event) => {
  const revision = JSON.parse(event.data);
  els.revision.textContent = `Issues: ${revision.issue_count || 0} · Snapshots: ${revision.snapshot_count || 0} · Last seen: ${shortDate(revision.last_seen_at)}`;
  await loadIssues();
  if (els.automationDrawer.classList.contains("open")) await loadAutomation();
});
stream.onerror = () => {
  els.revision.textContent = "Live stream disconnected. Manual refresh is available.";
};

refreshAll().catch((error) => {
  els.revision.textContent = error.message;
});
