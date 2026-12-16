const $ = (id) => document.getElementById(id);
let currentUser = null;
let overview = null;
let auditPage = {items: [], total: 0, page: 1, page_size: 50, pages: 0};
let auditRequest = 0;
let auditTimer = null;

const EVENT_LABELS = {
  nlu: "业务调用",
  login_success: "登录成功",
  login_failed: "登录失败",
  user_registered: "账号注册",
  logout: "退出登录",
  risk: "风险检查",
  approval_required: "生成审批",
  approval_done: "审批通过",
  approval_rejected: "审批驳回",
  approval_recheck: "审批复核",
  tool_call: "工具调用",
  verify: "写入校验",
  idempotent_replay: "幂等重放",
  idempotent_processing: "处理中占位",
  warehouse_forbidden: "仓库越权拦截",
  write_started: "写入开始",
  password_changed: "自主改密",
  password_reset: "主管重置密码",
  account_status_changed: "账号状态变更",
  sessions_revoked: "撤销全部会话",
  approval_invite_created: "创建审批邀请",
  approval_invite_revoked: "撤销审批邀请",
  warehouse_scope_changed: "仓库授权变更",
  agent_trace: "Agent 轨迹",
  agent_error: "Agent 异常"
};

const ROLE_LABELS = {
  warehouse_keeper: "员工",
  supervisor: "主管"
};

async function api(path, options = {}) {
  const headers = {"Accept": "application/json", ...(options.headers || {})};
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, {...options, headers});
  if (response.status === 401) {
    window.location.replace("/login");
    throw new Error("登录已失效");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.reply || `请求失败（${response.status}）`);
  }
  return data;
}

function showError(message) {
  $("error-box").textContent = message;
  $("error-box").hidden = !message;
}

function actorOf(event) {
  return event.operator || event.approver || "系统";
}

function eventLabel(name) {
  return EVENT_LABELS[name] || name || "未知事件";
}

function roleLabel(role) {
  return ROLE_LABELS[role] || "—";
}

function formatTime(value) {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  return parsed.toLocaleString("zh-CN", {hour12: false});
}

function eventSummary(event) {
  switch (event.event) {
    case "nlu":
      return event.text || "无文本";
    case "tool_call":
      return `${event.tool || "工具"}${event.order ? ` · ${event.order}` : ""}`;
    case "risk": {
      const decision = event.decision?.decision || event.decision || "unknown";
      return `${event.tool || "业务"} · ${decision}`;
    }
    case "approval_required":
      return `工单 ${event.ticket || "—"}${Array.isArray(event.reasons) && event.reasons.length ? ` · ${event.reasons.join("；")}` : ""}`;
    case "approval_done":
      return `工单 ${event.ticket || "—"} · ${event.status || "完成"}`;
    case "approval_rejected":
      return `工单 ${event.ticket || "—"} · 已驳回`;
    case "agent_trace":
      return `${event.agent || "Agent"} · ${event.action || ""}${event.detail ? ` · ${event.detail}` : ""}`;
    case "agent_error":
      return event.error || "Agent 执行异常";
    case "verify":
      return `${event.tool || "写入"} · ${event.passed ? "校验通过" : "校验失败"}`;
    case "idempotent_replay":
      return `${event.tool || "写入"} · 重复请求已复用结果`;
    case "idempotent_processing":
      return `${event.tool || "写入"} · 相同操作处理中`;
    case "warehouse_forbidden":
      return `${event.tool || "业务"} · ${(event.reasons || []).join("；")}`;
    case "write_started":
      return `${event.tool || "写入"} · 已通过风控并开始执行`;
    case "password_changed":
      return "账号密码已修改，旧会话失效";
    case "password_reset":
      return `已由主管重置账号 ${event.target_user_id || "—"} 的密码`;
    case "account_status_changed":
      return `账号 ${event.target_user_id || "—"} → ${event.status || "—"}`;
    case "sessions_revoked":
      return `已撤销 ${event.target_user_id || event.user_id || "当前账号"} 的全部会话`;
    case "approval_invite_created":
      return `邀请 ${event.invite_id || "—"} · 最多 ${event.max_uses || 1} 次`;
    case "approval_invite_revoked":
      return `邀请 ${event.invite_id || "—"} 已撤销`;
    case "warehouse_scope_changed":
      return `${event.target_user_id || "账号"} → ${(event.warehouses || []).join("、") || "无仓库"}`;
    case "login_success":
      return "账号登录成功";
    case "login_failed":
      return "登录凭据校验失败";
    case "user_registered":
      return "创建个人账号";
    case "logout":
      return "主动退出当前会话";
    default:
      return event.detail || event.reply || event.order || "—";
  }
}

function makeCell(text, className = "") {
  const cell = document.createElement("td");
  cell.textContent = text ?? "—";
  if (className) cell.className = className;
  return cell;
}

function makeEventTag(eventName) {
  const tag = document.createElement("span");
  tag.className = "event-tag";
  if (["agent_error", "login_failed"].includes(eventName)) {
    tag.classList.add("danger");
  } else if (["approval_done", "verify", "tool_call"].includes(eventName)) {
    tag.classList.add("ok");
  } else if (["approval_required", "risk", "idempotent_replay"].includes(eventName)) {
    tag.classList.add("warn");
  }
  tag.textContent = eventLabel(eventName);
  return tag;
}

function renderStats() {
  const summary = overview.summary;
  const items = [
    ["业务调用", summary.chat_calls, `最近 ${overview.window_limit} 条事件窗口`],
    ["工具调用", summary.tool_calls, `${summary.approval_required} 次触发审批`],
    ["审批操作", summary.approval_actions, "通过或驳回工单"],
    ["登录成功", summary.login_success, `${summary.failures} 次异常/失败`],
    ["活跃账号", summary.active_operators, "窗口内产生记录"],
    ["注册账号", summary.registered_users, "个人账号总数"],
    ["待审批", summary.pending_tickets, "当前未处理工单"],
    ["审计事件", summary.events, "当前筛选数据窗口"]
  ];
  const root = $("stats");
  root.replaceChildren();
  items.forEach(([label, value, note]) => {
    const card = document.createElement("article");
    card.className = "stat-card";
    const labelNode = document.createElement("div");
    labelNode.className = "stat-label";
    labelNode.textContent = label;
    const valueNode = document.createElement("div");
    valueNode.className = "stat-value";
    valueNode.textContent = Number(value || 0).toLocaleString("zh-CN");
    const noteNode = document.createElement("div");
    noteNode.className = "stat-note";
    noteNode.textContent = note;
    card.append(labelNode, valueNode, noteNode);
    root.append(card);
  });
}

function renderChart() {
  const root = $("daily-chart");
  root.replaceChildren();
  const rows = (overview.daily || []).slice(-14);
  if (!rows.length) {
    const empty = document.createElement("div");
    empty.className = "chart-empty";
    empty.textContent = "暂无调用记录";
    root.append(empty);
    return;
  }
  const max = Math.max(1, ...rows.map((item) => item.chat_calls));
  rows.forEach((item) => {
    const column = document.createElement("div");
    column.className = "chart-column";
    column.title = `${item.date}：${item.chat_calls} 次业务调用，${item.events} 条事件`;
    const count = document.createElement("span");
    count.className = "chart-count";
    count.textContent = item.chat_calls;
    const bar = document.createElement("div");
    bar.className = "chart-bar";
    const level = Math.max(1, Math.min(10, Math.ceil(item.chat_calls / max * 10)));
    bar.classList.add(`level-${level}`);
    const date = document.createElement("span");
    date.className = "chart-date";
    date.textContent = item.date.slice(5);
    column.append(count, bar, date);
    root.append(column);
  });
}

function renderOperators() {
  const body = $("operators-body");
  body.replaceChildren();
  const rows = (overview.operators || []).slice(0, 12);
  if (!rows.length) {
    const tr = document.createElement("tr");
    const td = makeCell("暂无账号使用记录");
    td.colSpan = 5;
    td.className = "empty-row";
    tr.append(td);
    body.append(tr);
    return;
  }
  rows.forEach((item) => {
    const tr = document.createElement("tr");
    tr.append(makeCell(item.operator, "operator-name"));
    const role = makeCell(roleLabel(item.role));
    tr.append(role);
    tr.append(makeCell(item.chat_calls));
    tr.append(makeCell(item.tool_calls));
    tr.append(makeCell(item.events));
    body.append(tr);
  });
}

function renderUsers() {
  const body = $("users-body");
  body.replaceChildren();
  const users = overview.users || [];
  $("user-count").textContent = `${users.length} 个账号`;
  if (!users.length) {
    const tr = document.createElement("tr");
    const td = makeCell("暂无注册账号");
    td.colSpan = 8;
    td.className = "empty-row";
    tr.append(td);
    body.append(tr);
    return;
  }
  users.forEach((user) => {
    const tr = document.createElement("tr");
    tr.dataset.userId = user.id;
    tr.append(makeCell(user.nickname, "operator-name"));
    tr.append(makeCell(user.role_display_name));
    tr.append(makeCell(user.status === "active" ? "正常" : "停用"));
    const warehouseCell = document.createElement("td");
    const warehouseWrap = document.createElement("div");
    warehouseWrap.className = "warehouse-checks";
    ["WH-A", "WH-B", "WH-C"].forEach((warehouse) => {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = warehouse;
      input.checked = (user.warehouses || []).includes(warehouse);
      input.disabled = !currentUser?.can_approve;
      input.addEventListener("change", () => updateWarehouses(user.id));
      label.append(input, document.createTextNode(warehouse));
      warehouseWrap.append(label);
    });
    warehouseCell.append(warehouseWrap);
    tr.append(warehouseCell);
    tr.append(makeCell(formatTime(new Date(user.created_at * 1000).toISOString())));
    tr.append(makeCell(
      user.last_login_at
        ? formatTime(new Date(user.last_login_at * 1000).toISOString())
        : "从未登录",
      "muted"
    ));
    tr.append(makeCell(user.has_avatar ? "已上传" : "未上传", "muted"));
    const actions = document.createElement("td");
    if (currentUser?.can_approve) {
      const wrap = document.createElement("div");
      wrap.className = "action-row";
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "button small";
      toggle.textContent = user.status === "active" ? "停用" : "启用";
      toggle.addEventListener("click", () => toggleUser(user));
      const reset = document.createElement("button");
      reset.type = "button";
      reset.className = "button small";
      reset.textContent = "重置密码";
      reset.addEventListener("click", () => resetUserPassword(user));
      const revoke = document.createElement("button");
      revoke.type = "button";
      revoke.className = "button small danger";
      revoke.textContent = "撤销会话";
      revoke.addEventListener("click", () => revokeUserSessions(user));
      wrap.append(toggle, reset, revoke);
      actions.append(wrap);
    } else {
      actions.textContent = "仅主管可操作";
      actions.className = "muted";
    }
    tr.append(actions);
    body.append(tr);
  });
}

async function mutate(path, options = {}) {
  const result = await api(path, {method: "POST", ...options});
  await loadOverview();
  return result;
}

async function updateWarehouses(userId) {
  const row = document.querySelector(`#users-body tr[data-user-id="${CSS.escape(userId)}"]`);
  const checked = row
    ? Array.from(row.querySelectorAll(".warehouse-checks input:checked")).map((item) => item.value)
    : [];
  try {
    const result = await mutate(`/admin/users/${encodeURIComponent(userId)}/warehouses`, {
      body: JSON.stringify({warehouses: checked})
    });
    $("generated-at").textContent = result.reply;
  } catch (error) {
    showError(error.message);
    await loadOverview();
  }
}

async function toggleUser(user) {
  const nextStatus = user.status === "active" ? "disabled" : "active";
  if (nextStatus === "disabled" && !window.confirm(`确认停用账号“${user.nickname}”？其全部会话将立即失效。`)) return;
  try {
    const result = await mutate(`/admin/users/${encodeURIComponent(user.id)}/status`, {
      body: JSON.stringify({status: nextStatus})
    });
    $("generated-at").textContent = result.reply;
  } catch (error) {
    showError(error.message);
  }
}

async function resetUserPassword(user) {
  $("reset-dialog").dataset.userId = user.id;
  $("reset-target").textContent = `账号：${user.nickname}`;
  $("reset-new-password").value = "";
  $("reset-confirm-password").value = "";
  $("reset-error").hidden = true;
  $("reset-dialog").showModal();
  $("reset-new-password").focus();
}

async function revokeUserSessions(user) {
  if (!window.confirm(`确认撤销账号“${user.nickname}”的全部登录设备？`)) return;
  try {
    const result = await mutate(`/admin/users/${encodeURIComponent(user.id)}/revoke-sessions`, {
      body: JSON.stringify({})
    });
    $("generated-at").textContent = result.reply;
  } catch (error) {
    showError(error.message);
  }
}

function auditParams(includePage = true) {
  const params = new URLSearchParams();
  const pairs = [
    ["q", $("search").value.trim()],
    ["start", $("date-from").value],
    ["end", $("date-to").value],
    ["event", $("event-filter").value],
    ["user", $("operator-filter").value],
    ["warehouse", $("warehouse-filter").value],
    ["status", $("status-filter").value]
  ];
  pairs.forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  if (includePage) {
    params.set("page", String(auditPage.page || 1));
    params.set("page_size", $("page-size").value);
  }
  return params;
}

async function loadAuditPage(page = 1) {
  const requestId = ++auditRequest;
  auditPage.page = Math.max(1, page);
  const params = auditParams(true);
  try {
    const payload = await api(`/admin/audit?${params.toString()}`);
    if (requestId !== auditRequest) return;
    auditPage = payload;
    renderLogs();
  } catch (error) {
    if (requestId === auditRequest) showError(error.message || "审计记录加载失败");
  }
}

function renderLogs() {
  const rows = auditPage.items || [];
  const body = $("logs-body");
  body.replaceChildren();
  $("record-count").textContent = `${auditPage.total || 0} 条`;
  $("page-info").textContent =
    `第 ${auditPage.page || 1} / ${Math.max(1, auditPage.pages || 0)} 页`;
  $("page-prev").disabled = (auditPage.page || 1) <= 1;
  $("page-next").disabled =
    !auditPage.pages || (auditPage.page || 1) >= auditPage.pages;
  if (!rows.length) {
    const tr = document.createElement("tr");
    const td = makeCell("没有符合条件的调用记录");
    td.colSpan = 6;
    td.className = "empty-row";
    tr.append(td);
    body.append(tr);
    return;
  }
  rows.forEach((event) => {
    const tr = document.createElement("tr");
    tr.title = JSON.stringify(event, null, 2);
    tr.append(makeCell(formatTime(event.ts), "nowrap muted"));
    const eventCell = document.createElement("td");
    eventCell.append(makeEventTag(event.event));
    tr.append(eventCell);
    tr.append(makeCell(actorOf(event), "operator-name"));
    tr.append(makeCell(roleLabel(event.role)));
    tr.append(makeCell(event.session || "—", "nowrap muted"));
    tr.append(makeCell(eventSummary(event), "detail-text"));
    body.append(tr);
  });
}

function fillFilters() {
  const eventSelect = $("event-filter");
  const currentEvent = eventSelect.value;
  eventSelect.replaceChildren(new Option("全部事件", ""));
  (overview.event_counts || []).forEach((item) => {
    eventSelect.append(new Option(`${eventLabel(item.event)} (${item.count})`, item.event));
  });
  eventSelect.value = currentEvent;

  const operatorSelect = $("operator-filter");
  const currentOperator = operatorSelect.value;
  operatorSelect.replaceChildren(new Option("全部账号", ""));
  (overview.operators || []).forEach((item) => {
    operatorSelect.append(new Option(item.operator, item.operator));
  });
  operatorSelect.value = currentOperator;
}

const INVITE_STATUS_LABELS = {
  active: "有效",
  exhausted: "已用完",
  expired: "已过期",
  revoked: "已撤销"
};

function inviteStatusLabel(status) {
  return INVITE_STATUS_LABELS[status] || status || "未知";
}

function renderInvites(invites) {
  const body = $("invites-body");
  body.replaceChildren();
  $("invite-count").textContent = `${invites.length} 条邀请`;
  if (!invites.length) {
    const tr = document.createElement("tr");
    const td = makeCell("尚未创建审批人邀请");
    td.colSpan = 7;
    td.className = "empty-row";
    tr.append(td);
    body.append(tr);
    return;
  }
  invites.forEach((invite) => {
    const tr = document.createElement("tr");
    tr.append(makeCell(invite.invite_id, "nowrap"));
    tr.append(makeCell(inviteStatusLabel(invite.status)));
    tr.append(makeCell(invite.created_by));
    tr.append(makeCell(formatTime(new Date(invite.expires_at * 1000).toISOString()), "nowrap"));
    tr.append(makeCell(`${invite.used_count} / ${invite.max_uses}`));
    tr.append(makeCell(invite.last_used_by_nickname || invite.last_used_by || "—"));
    const actionCell = document.createElement("td");
    if (invite.status === "active") {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "button small danger";
      button.textContent = "撤销";
      button.addEventListener("click", async () => {
        try {
          await mutate(`/admin/invites/${encodeURIComponent(invite.invite_id)}/revoke`, {
            body: JSON.stringify({})
          });
          await loadInvites();
        } catch (error) {
          showError(error.message);
        }
      });
      actionCell.append(button);
    } else {
      actionCell.textContent = "—";
    }
    tr.append(actionCell);
    body.append(tr);
  });
}

async function loadInvites() {
  const panel = $("invites-panel");
  if (!currentUser?.can_approve) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  try {
    const payload = await api("/admin/invites");
    renderInvites(payload.rows || []);
  } catch (error) {
    showError(error.message || "邀请列表加载失败");
  }
}

function renderAll() {
  renderStats();
  renderChart();
  renderOperators();
  renderUsers();
  fillFilters();
  $("generated-at").textContent =
    `${overview.scope_label} · 数据生成于 ${formatTime(overview.generated_at)} · ` +
    `共读取 ${overview.summary.events} 条事件`;
  $("footer-note").textContent =
    `审计记录窗口上限 ${overview.window_limit} 条 · ` +
    `${overview.scope === "all" ? "主管全量视图" : "员工个人视图"} · ` +
    "页面每 30 秒自动刷新";
}

async function loadOverview() {
  $("refresh").disabled = true;
  $("refresh").textContent = "刷新中…";
  try {
    showError("");
    overview = await api("/admin/overview?limit=500");
    renderAll();
    await Promise.all([
      loadAuditPage(auditPage.page || 1),
      loadInvites()
    ]);
  } catch (error) {
    showError(error.message || "后台数据加载失败");
  } finally {
    $("refresh").disabled = false;
    $("refresh").textContent = "刷新数据";
  }
}

async function loadIdentity() {
  currentUser = await api("/auth/me");
  $("user-name").textContent = currentUser.display_name;
  $("role-tag").textContent = currentUser.role_display_name;
  $("role-tag").classList.toggle("supervisor", Boolean(currentUser.can_approve));
  $("avatar-fallback").textContent = (currentUser.display_name || "员").slice(0, 1);
  if (currentUser.avatar_url) {
    const avatar = $("user-avatar");
    avatar.src = currentUser.avatar_url;
    avatar.onload = () => {
      avatar.hidden = false;
      $("avatar-fallback").hidden = true;
    };
    avatar.onerror = () => {
      avatar.hidden = true;
      $("avatar-fallback").hidden = false;
    };
  }
}

function exportCsv() {
  const url = `/admin/audit/export?${auditParams(false).toString()}`;
  const link = document.createElement("a");
  link.href = url;
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
}

$("refresh").onclick = loadOverview;
$("export").onclick = exportCsv;
$("search").addEventListener("input", () => {
  clearTimeout(auditTimer);
  auditTimer = setTimeout(() => loadAuditPage(1), 250);
});
["event-filter", "operator-filter", "warehouse-filter", "status-filter",
  "date-from", "date-to", "page-size"].forEach((id) => {
  $(id).addEventListener("change", () => loadAuditPage(1));
});
$("page-prev").onclick = () => loadAuditPage((auditPage.page || 1) - 1);
$("page-next").onclick = () => loadAuditPage((auditPage.page || 1) + 1);
$("clear-filters").onclick = () => {
  $("search").value = "";
  $("date-from").value = "";
  $("date-to").value = "";
  $("event-filter").value = "";
  $("operator-filter").value = "";
  $("warehouse-filter").value = "";
  $("status-filter").value = "";
  loadAuditPage(1);
};
$("invite-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("create-invite");
  button.disabled = true;
  try {
    const payload = await api("/admin/invites", {
      method: "POST",
      body: JSON.stringify({
        expires_in_minutes: Number($("invite-minutes").value),
        max_uses: Number($("invite-max-uses").value)
      })
    });
    const secret = $("invite-secret");
    secret.replaceChildren();
    secret.append(
      document.createTextNode(`邀请 ${payload.invite.invite_id} 的注册码（只显示一次）：`),
      document.createElement("br")
    );
    const code = document.createElement("code");
    code.textContent = payload.invite.code;
    secret.append(code);
    secret.hidden = false;
    await loadInvites();
  } catch (error) {
    showError(error.message || "邀请创建失败");
  } finally {
    button.disabled = false;
  }
});
$("reset-cancel").addEventListener("click", () => $("reset-dialog").close());
$("reset-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const password = $("reset-new-password").value;
  const confirmation = $("reset-confirm-password").value;
  const errorNode = $("reset-error");
  if (password.length < 8 || password !== confirmation) {
    errorNode.textContent = password.length < 8
      ? "新密码至少需要 8 个字符"
      : "两次输入的密码不一致";
    errorNode.hidden = false;
    return;
  }
  const userId = $("reset-dialog").dataset.userId;
  $("reset-submit").disabled = true;
  try {
    const result = await api(`/admin/users/${encodeURIComponent(userId)}/reset-password`, {
      method: "POST",
      body: JSON.stringify({new_password: password})
    });
    $("reset-dialog").close();
    $("generated-at").textContent = result.reply;
    await loadOverview();
  } catch (error) {
    errorNode.textContent = error.message || "密码重置失败";
    errorNode.hidden = false;
  } finally {
    $("reset-submit").disabled = false;
  }
});
$("logout").onclick = async () => {
  $("logout").disabled = true;
  try {
    await fetch("/auth/logout", {method: "POST"});
  } finally {
    window.location.replace("/login");
  }
};

window.addEventListener("load", async () => {
  try {
    await loadIdentity();
    await loadOverview();
  } catch (error) {
    showError(error.message || "页面初始化失败");
  }
});

window.setInterval(() => {
  if (!document.hidden) loadOverview();
}, 30000);
