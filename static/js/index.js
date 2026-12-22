const $ = (id) => document.getElementById(id);
const chat = $("chat");
const input = $("input");
const sendBtn = $("send");
let dashboardData = null;
let historyRequest = 0;
let currentUser = null;
let eligibleApprovers = [];
const MAX_INVENTORY_ROWS = 120;

const STATUS_NAMES = {
  ok: "已执行",
  clarify: "需补充",
  need_approval: "待审批",
  blocked: "已阻断",
  replayed: "幂等跳过",
  processing: "处理中",
  approved: "已通过",
  review: "待核对",
  draft: "待确认",
  duplicate: "疑似重复",
  cancelled: "已取消草稿",
  conflict: "会话冲突",
  error: "处理失败",
  rejected: "已驳回"
};
const AGENT_NAMES = {
  orchestrator_agent: "主管",
  inventory_query_agent: "查询",
  warehouse_operations_agent: "仓储",
  inventory_control_agent: "盘点",
  risk_control_agent: "风控",
  execution_service: "执行"
};

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatNumber(value) {
  return Number(value || 0).toLocaleString("zh-CN");
}

function scrollChat() {
  chat.scrollTop = chat.scrollHeight;
}

async function api(url, options = {}) {
  const response = await fetch(url, options);
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error(`服务返回了无法解析的响应（HTTP ${response.status}）`);
  }
  if (!response.ok) {
    if (response.status === 401) {
      currentUser = null;
      dashboardData = null;
      chat.replaceChildren();
      window.location.replace("/login");
      throw new Error("登录已失效");
    }
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item.msg).join("；")
      : data.detail;
    throw new Error(detail || data.reply || `请求失败（HTTP ${response.status}）`);
  }
  return data;
}

function addMsg(role, text, metaHtml = "") {
  const wrap = document.createElement("div");
  wrap.className = `msg ${role}`;
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;
  wrap.appendChild(bubble);
  if (metaHtml) {
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.innerHTML = metaHtml;
    wrap.appendChild(meta);
  }
  chat.appendChild(wrap);
  scrollChat();
  return wrap;
}

function statusTag(status, path = "", agents = []) {
  const safeStatus = STATUS_NAMES[status] ? status : "error";
  const pathNames = {
    multi_rule: "多 Agent · 规则",
    multi_model: "多 Agent · 模型补参",
    rule: "规则快路径",
    agent: "Agent 图"
  };
  const pathText = path ? `<span>${pathNames[path] || "多 Agent"}</span>` : "";
  const chain = (agents || []).map((name) => AGENT_NAMES[name] || name).join(" → ");
  const chainHtml = chain ? `<span class="trace-chain">${escapeHtml(chain)}</span>` : "";
  return `<span class="status ${safeStatus}">${STATUS_NAMES[status] || escapeHtml(status)}</span>` +
         pathText + chainHtml;
}

function empty(text) {
  const node = document.createElement("div");
  node.className = "empty";
  node.textContent = text;
  return node;
}

function riskRow(item, kind) {
  const row = document.createElement("div");
  row.className = `risk-row${kind === "expiry" && item.days_to_expire <= 10 ? " critical" : ""}`;
  const top = document.createElement("div");
  top.className = "row-top";
  const info = document.createElement("div");
  const title = document.createElement("div");
  title.className = "row-title";
  title.textContent = item.name;
  const meta = document.createElement("div");
  meta.className = "row-meta";
  const value = document.createElement("div");
  value.className = `row-value ${kind === "expiry" ? "warn" : "danger"}`;
  if (kind === "expiry") {
    meta.textContent = `${item.warehouse_name} · 批次 ${item.batch}`;
    value.textContent = item.days_to_expire == null ? "缺效期" : item.days_to_expire < 0 ? "已过期" : `剩 ${item.days_to_expire} 天`;
  } else {
    meta.textContent = `${item.warehouse_name} · 安全线 ${formatNumber(item.safety)}`;
    value.textContent = `缺 ${formatNumber(item.gap)}`;
  }
  info.append(title, meta);
  top.append(info, value);
  row.appendChild(top);
  return row;
}

function approvalAccess(ticket) {
  const designated = ticket?.assignment_mode === "designated";
  const assignedId = ticket?.assigned_approver_id || "";
  const assignedName = ticket?.assigned_approver_name || "指定主管";
  const isAssigned = Boolean(
    designated && currentUser?.user_id && currentUser.user_id === assignedId
  );
  const canAct = Boolean(
    currentUser?.can_approve && (!designated || isAssigned)
  );
  let label = "未指定审批人 · 任意有权限主管可处理";
  if (designated) {
    if (isAssigned) {
      label = `指定审批人：${assignedName} · 等待你审批`;
    } else if (currentUser?.can_approve) {
      label = `指定审批人：${assignedName} · 仅该主管可处理`;
    } else {
      label = `指定审批人：${assignedName}`;
    }
  } else if (!currentUser?.can_approve) {
    label = "等待主管审批";
  }
  return { canAct, designated, isAssigned, assignedId, assignedName, label };
}

function designationBadge(ticket) {
  const access = approvalAccess(ticket);
  const badge = document.createElement("span");
  badge.className =
    `ticket-designation${access.designated ? " assigned" : ""}` +
    `${currentUser?.can_approve && !access.canAct ? " readonly" : ""}`;
  badge.textContent = access.label;
  return badge;
}

function renderTicket(ticket) {
  const row = document.createElement("div");
  row.className = "ticket-row";
  const top = document.createElement("div");
  top.className = "row-top";
  const info = document.createElement("div");
  const title = document.createElement("div");
  title.className = "row-title";
  title.textContent = `工单 ${ticket.ticket_id}`;
  const meta = document.createElement("div");
  meta.className = "row-meta";
  const payload = ticket.payload || {};
  const slots = payload.slots || {};
  const qty = slots.qty ?? slots.counted_qty ?? "—";
  meta.textContent = `${payload.operator || "unknown"} · 数量 ${qty} · ${ticket.created_at || ""}`;
  info.append(title, meta);
  top.appendChild(info);
  row.appendChild(top);
  const access = approvalAccess(ticket);
  row.appendChild(designationBadge(ticket));

  const comment = document.createElement("input");
  comment.className = "ticket-comment";
  comment.maxLength = 500;
  comment.placeholder = "审批意见（驳回时建议填写原因）";
  comment.setAttribute("aria-label", `工单 ${ticket.ticket_id} 审批意见`);
  comment.hidden = !access.canAct;
  row.appendChild(comment);

  const actions = document.createElement("div");
  actions.className = "ticket-actions";
  const approve = document.createElement("button");
  approve.className = "btn-approve";
  approve.textContent = "通过并执行";
  approve.disabled = !access.canAct;
  approve.onclick = () => actTicket("/approve", ticket.ticket_id, row, ticket);
  const reject = document.createElement("button");
  reject.className = "btn-reject";
  reject.textContent = "驳回";
  reject.disabled = !access.canAct;
  reject.onclick = () => actTicket("/reject", ticket.ticket_id, row, ticket);
  actions.append(approve, reject);
  if (currentUser?.can_approve) {
    const reassign = document.createElement("button");
    reassign.className = "btn-reassign";
    reassign.textContent = "改派";
    reassign.onclick = () => openReassign(row, ticket);
    actions.append(reassign);
  }
  row.appendChild(actions);
  return row;
}

function groupedInventory(rows) {
  const groups = new Map();
  for (const row of rows) {
    const key = `${row.sku}|${row.warehouse}`;
    const current = groups.get(key) || {
      sku: row.sku, name: row.name, unit: row.unit, category: row.category,
      warehouse: row.warehouse, warehouse_name: row.warehouse_name,
      qty: 0, batches: 0
    };
    current.qty += row.qty;
    current.batches += 1;
    groups.set(key, current);
  }
  return [...groups.values()].sort((a, b) =>
    a.sku.localeCompare(b.sku) || a.warehouse.localeCompare(b.warehouse)
  );
}

function clockTime(value) {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "";
  return parsed.toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function renderCollaboration(collaboration) {
  const activeUsers = collaboration?.active_users || [];
  const changes = collaboration?.inventory_changes || [];
  const decisions = collaboration?.recent_decisions || [];
  $("active-user-count").textContent = `${collaboration?.active_user_count || 0} 人在线`;

  const presence = $("active-users");
  presence.replaceChildren();
  if (activeUsers.length) {
    activeUsers.slice(0, 8).forEach((user) => {
      const chip = document.createElement("span");
      chip.className = `presence-chip${user.is_current ? " current" : ""}`;
      chip.textContent = `${user.operator} · ${user.role_display_name}`;
      chip.title = `最近活跃：${user.last_seen}`;
      presence.appendChild(chip);
    });
  } else {
    presence.appendChild(empty("最近 15 分钟暂无活跃成员"));
  }

  const activity = [
    ...changes.map((item) => ({...item, kind: "change"})),
    ...decisions.map((item) => ({...item, kind: "decision"})),
  ].sort((left, right) => String(right.ts).localeCompare(String(left.ts)));
  const activityList = $("activity-list");
  activityList.replaceChildren();
  if (!activity.length) {
    activityList.appendChild(empty("最近没有库存变更或审批动态"));
    return;
  }
  activity.slice(0, 8).forEach((item) => {
    const row = document.createElement("div");
    row.className = "activity-row";
    const text = document.createElement("span");
    if (item.kind === "change") {
      text.textContent = `${item.operator} · ${item.tool} · ${item.order}`;
    } else {
      const comment = item.comment ? ` · ${item.comment}` : "";
      text.textContent = `${item.operator} · ${item.action} · ${item.ticket}${comment}`;
    }
    const time = document.createElement("time");
    time.textContent = clockTime(item.ts);
    row.append(text, time);
    activityList.appendChild(row);
  });
}

function renderDashboard() {
  if (!dashboardData) return;
  const {
    summary, low_stock: lowStock, expiring, tickets, rows, as_of: asOf,
    collaboration
  } = dashboardData;
  $("stat-total").textContent = formatNumber(summary.total_qty);
  $("stat-sku").textContent = `${formatNumber(summary.sku_count)} / ${formatNumber(summary.category_count)}`;
  $("stat-risk").textContent = formatNumber(summary.expiring_count + summary.low_stock_count);
  $("stat-tickets").textContent = formatNumber(summary.pending_ticket_count);
  $("as-of").textContent = `数据日期 ${asOf} · 自动同步`;
  $("low-count").textContent = lowStock.length;
  $("expiry-count").textContent = expiring.length;
  $("ticket-count").textContent = tickets.length;
  renderCollaboration(collaboration);
  const other = [...(dashboardData.expired || []), ...(dashboardData.undated || [])];
  $("expiry-other-title").textContent = "过期与缺少效期（" + other.length + "）";
  $("expiry-other").replaceChildren(...other.map(item => riskRow(item, "expiry")));
  $("open-plan").hidden = !currentUser?.can_approve;
  if (currentUser?.can_approve) prepareScenario(rows);

  const lowList = $("low-list");
  lowList.replaceChildren();
  if (lowStock.length) {
    lowStock.forEach((item) => lowList.appendChild(riskRow(item, "low")));
  } else {
    lowList.appendChild(empty("当前库存均高于安全线"));
  }

  const expiryList = $("expiry-list");
  expiryList.replaceChildren();
  if (expiring.length) {
    expiring.forEach((item) => expiryList.appendChild(riskRow(item, "expiry")));
  } else {
    expiryList.appendChild(empty("近期没有临期批次"));
  }

  const ticketList = $("ticket-list");
  ticketList.replaceChildren();
  if (tickets.length) {
    tickets.forEach((ticket) => ticketList.appendChild(renderTicket(ticket)));
  } else {
    ticketList.appendChild(empty("没有待审批工单"));
  }

  renderInventory(rows);
}

function renderInventory(rows) {
  const query = $("stock-filter").value.trim().toLowerCase();
  const prefsKey = "inventory-pref:" + (currentUser?.user_id || currentUser?.role);
  const wh = $("pref-warehouse"), unit = $("pref-unit");
  if (wh.dataset.owner !== prefsKey) {
    wh.dataset.owner = prefsKey;
    wh.replaceChildren(new Option("全部授权仓库", ""),
      ...(currentUser?.warehouses || []).map(w => new Option(w, w)));
    unit.replaceChildren(new Option("全部单位", ""),
      ...Array.from(new Set(rows.map(r => r.unit)), u => new Option(u, u)));
    const [w, u] = (localStorage.getItem(prefsKey) || "/").split("/");
    wh.value = currentUser?.warehouses?.includes(w) ? w : "";
    unit.value = rows.some(r => r.unit === u) ? u : "";
    wh.onchange = unit.onchange = () => renderInventory(dashboardData.rows);
    $("save-pref").onclick = () => localStorage.setItem(prefsKey, wh.value + "/" + unit.value);
    $("clear-pref").onclick = () => {
      localStorage.removeItem(prefsKey);
      wh.value = unit.value = "";
      renderInventory(dashboardData.rows);
    };
  }
  const groups = groupedInventory(rows.filter(r =>
    (!wh.value || r.warehouse === wh.value) && (!unit.value || r.unit === unit.value))).filter((item) => {
    if (!query) return true;
    return `${item.sku} ${item.name} ${item.warehouse} ${item.warehouse_name}`
      .toLowerCase().includes(query);
  });
  $("inventory-count").textContent = groups.length;
  const list = $("stock-list");
  list.replaceChildren();
  if (!groups.length) {
    list.appendChild(empty("没有匹配的库存记录"));
    return;
  }
  for (const item of groups.slice(0, MAX_INVENTORY_ROWS)) {
    const row = document.createElement("div");
    row.className = "stock-row";
    const info = document.createElement("div");
    info.className = "stock-info";
    const name = document.createElement("div");
    name.className = "stock-name";
    name.textContent = item.name;
    const meta = document.createElement("div");
    meta.className = "stock-wh";
    meta.textContent = `${item.sku} · ${item.category} · ${item.warehouse_name} · ${item.batches} 个批次`;
    const qty = document.createElement("div");
    qty.className = "stock-qty";
    qty.textContent = `${formatNumber(item.qty)} ${item.unit}`;
    info.append(name, meta);
    row.append(info, qty);
    list.appendChild(row);
  }
  if (groups.length > MAX_INVENTORY_ROWS) {
    list.appendChild(empty(
      `共 ${formatNumber(groups.length)} 项，当前显示前 ${MAX_INVENTORY_ROWS} 项；可使用筛选缩小范围`
    ));
  }
}

async function refreshDashboard(showError = false) {
  $("refresh").disabled = true;
  try {
    dashboardData = await api("/dashboard");
    renderDashboard();
  } catch (error) {
    if (showError) addMsg("agent", `工作台刷新失败：${error.message}`, statusTag("error"));
  } finally {
    $("refresh").disabled = false;
  }
}

function approvalCard(ticketId, ticket = null) {
  const existing = [...chat.querySelectorAll("[data-ticket]")]
    .some((node) => node.dataset.ticket === ticketId);
  if (existing) return;
  const card = document.createElement("div");
  card.className = "approval-card";
  card.dataset.ticket = ticketId;
  const access = approvalAccess(ticket);
  const text = document.createElement("div");
  text.textContent = `工单 ${ticketId} 正在等待审批`;
  const badge = designationBadge(ticket);
  const actions = document.createElement("div");
  actions.className = "actions";
  const comment = document.createElement("input");
  comment.className = "ticket-comment";
  comment.maxLength = 500;
  comment.placeholder = "审批意见（驳回时建议填写原因）";
  comment.setAttribute("aria-label", `工单 ${ticketId} 审批意见`);
  comment.hidden = !access.canAct;
  const approve = document.createElement("button");
  approve.className = "btn-approve";
  approve.textContent = "通过并执行";
  approve.disabled = !access.canAct;
  approve.onclick = () => actTicket("/approve", ticketId, card, ticket);
  const reject = document.createElement("button");
  reject.className = "btn-reject";
  reject.textContent = "驳回";
  reject.disabled = !access.canAct;
  reject.onclick = () => actTicket("/reject", ticketId, card, ticket);
  actions.append(approve, reject);
  if (currentUser?.can_approve) {
    const reassign = document.createElement("button");
    reassign.className = "btn-reassign";
    reassign.textContent = "改派";
    reassign.onclick = () => openReassign(card, ticket || {ticket_id: ticketId});
    actions.append(reassign);
  }
  card.append(text, badge, comment, actions);
  chat.appendChild(card);
  scrollChat();
}

async function loadApprovers() {
  try {
    const data = await api("/approvers/eligible");
    eligibleApprovers = data.rows || [];
    const select = $("approver-select");
    const selected = select.value;
    select.replaceChildren(new Option("自动分配 · 任意有权限主管", ""));
    eligibleApprovers.forEach((approver) => {
      const warehouses = approver.warehouse_scope_unrestricted
        ? "全部仓库"
        : approver.warehouses.join(" / ");
      select.append(new Option(
        `${approver.nickname} · ${approver.role_display_name} · ${warehouses}`,
        approver.user_id
      ));
    });
    select.value = eligibleApprovers.some((item) => item.user_id === selected)
      ? selected
      : "";
  } catch {
    eligibleApprovers = [];
  }
}

function openReassign(card, ticket) {
  if (!ticket?.ticket_id || card.querySelector(".reassign-panel")) return;
  const candidates = eligibleApprovers.filter(
    (item) => item.user_id !== ticket.payload?.operator_id
  );
  if (!candidates.length) {
    addMsg("agent", "当前没有其他合格主管可以改派。", statusTag("error"));
    return;
  }
  const panel = document.createElement("div");
  panel.className = "reassign-panel";
  const select = document.createElement("select");
  select.setAttribute("aria-label", "选择新的审批人");
  candidates.forEach((item) => {
    select.append(new Option(
      `${item.nickname} · ${item.warehouses.join(" / ")}`,
      item.user_id
    ));
  });
  const reason = document.createElement("input");
  reason.maxLength = 500;
  reason.placeholder = "请输入改派原因";
  reason.setAttribute("aria-label", "改派原因");
  const confirm = document.createElement("button");
  confirm.type = "button";
  confirm.textContent = "确认改派";
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "cancel";
  cancel.textContent = "取消";
  cancel.onclick = () => panel.remove();
  confirm.onclick = async () => {
    const reassignReason = reason.value.trim();
    if (!reassignReason) {
      reason.focus();
      return;
    }
    confirm.disabled = true;
    try {
      const data = await api(
        `/tickets/${encodeURIComponent(ticket.ticket_id)}/assign`,
        {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({
            approver_id: select.value,
            expected_version: ticket.version || null,
            reason: reassignReason,
          }),
        }
      );
      panel.remove();
      addMsg("agent", data.reply || "工单已改派", statusTag("ok"));
      if (card.classList.contains("approval-card")) {
        card.remove();
        approvalCard(ticket.ticket_id, data.ticket);
      } else {
        await refreshDashboard();
      }
    } catch (error) {
      addMsg("agent", `改派失败：${error.message}`, statusTag("error"));
      confirm.disabled = false;
    }
  };
  panel.append(select, reason, confirm, cancel);
  card.appendChild(panel);
}

async function actTicket(url, ticketId, card, ticket = null) {
  const buttons = [...card.querySelectorAll("button")];
  const originalDisabled = buttons.map((button) => button.disabled);
  const commentInput = card.querySelector(".ticket-comment");
  const comment = commentInput ? commentInput.value.trim() : "";
  if (url === "/reject" && !comment) {
    if (commentInput) commentInput.focus();
    addMsg("agent", "驳回工单时请先填写审批意见。", statusTag("error"));
    return;
  }
  buttons.forEach((button) => { button.disabled = true; });
  const body = {ticket_id: ticketId};
  if (comment) body.comment = comment;
  if (ticket?.version) body.expected_version = ticket.version;
  try {
    const data = await api(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
    card.remove();
    addMsg("agent", data.reply || "工单已处理",
      statusTag(data.status, data.path, data.agents));
    if (data.status === "need_approval" && data.ticket_id) {
      approvalCard(data.ticket_id, data);
    }
  } catch (error) {
    addMsg("agent", `工单处理失败：${error.message}`, statusTag("error"));
    buttons.forEach((button, index) => {
      button.disabled = originalDisabled[index];
    });
  } finally {
    await refreshDashboard();
  }
}

function receiptButton(parent, id) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.textContent = "查原单";
  btn.onclick = async () => {
    btn.disabled = true;
    try {
      const result = await api("/receipts/" + encodeURIComponent(id));
      addMsg("agent", result.reply, statusTag(result.status));
    } catch (error) {
      addMsg("agent", error.message, statusTag("error"));
    } finally { btn.disabled = false; }
  };
  parent.append(document.createTextNode(" 请求号 " + id + " "), btn);
}

const recentRequests = new Map();

async function send() {
  const text = input.value.trim();
  if (!text || sendBtn.disabled) return;
  const sid = $("session").value.trim() || "default";
  const identity = currentUser?.user_id || currentUser?.role;
  const approver = $("approver-select").value;
  const encoded = new TextEncoder().encode(JSON.stringify([identity, sid, text, approver]));
  const key = crypto.subtle ? "cargo:" + Array.from(new Uint8Array(
    await crypto.subtle.digest("SHA-256", encoded))).join("-") : null;
  if (sendBtn.disabled || input.value.trim() !== text || $("approver-select").value !== approver ||
      ($("session").value.trim() || "default") !== sid) return;
  const previous = key ? sessionStorage.getItem(key) : recentRequests.get(encoded.toString());
  if (previous) {
    const msg = addMsg("agent", "相同内容已提交过。请先核对原单，再决定是否另建。", statusTag("review"));
    receiptButton(msg.querySelector(".meta"), previous);
    const another = document.createElement("button");
    another.textContent = "另建一单";
    another.onclick = () => {
      if (input.value.trim() !== text || ($("session").value.trim() || "default") !== sid) return;
      if (confirm("确认这是独立的新业务，并允许再次变更库存？")) {
        if (key) sessionStorage.removeItem(key);
        else recentRequests.delete(encoded.toString());
        another.disabled = true;
        send();
      }
    };
    msg.querySelector(".meta").append(another);
    return;
  }
  const requestId = Array.from(crypto.getRandomValues(new Uint8Array(16)),
    b => b.toString(16).padStart(2, "0")).join("");
  if (key) sessionStorage.setItem(key, requestId);
  else recentRequests.set(encoded.toString(), requestId);
  input.value = "";
  addMsg("user", text);
  sendBtn.disabled = true;
  chat.setAttribute("aria-busy", "true");
  const pending = addMsg(
    "agent",
    "正在处理…",
    `<span class="typing">解析意图 → 风险闸门 → 工具执行</span>`
  );
  const bubble = pending.querySelector(".bubble");
  const meta = pending.querySelector(".meta");
  try {
    const requestBody = {
      text, request_id: requestId, session_id: sid
    };
    const approverId = $("approver-select").value;
    if (approverId) requestBody.approver_id = approverId;
    const data = await api("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(requestBody)
    });
    bubble.textContent = data.reply || "操作已完成";
    meta.innerHTML = statusTag(data.status, data.path, data.agents);
    if (currentUser?.can_approve && data.slots?.sku && data.plan?.includes("核对批次效期")) {
      const next = document.createElement("button");
      next.textContent = "测算多仓调拨";
      next.onclick = () => document.dispatchEvent(new CustomEvent("plan:preview",{detail:data.slots.sku}));
      meta.append(next);
    }
    if (data.status === "duplicate") {
      const match = data.results[0];
      if (match.comparison) {
        const pair = document.createElement("div");
        pair.className = "repeat-compare";
        for (const title of ["原单", "本次拟提交"]) {
          const line = document.createElement("div");
          const label = document.createElement("strong");
          label.textContent = title;
          line.append(label, document.createElement("br"), document.createTextNode(match.comparison));
          pair.append(line);
        }
        bubble.append(pair);
      }
      receiptButton(meta, match.original);
      if (match.repeat_of) {
        const reason = document.createElement("input");
        reason.placeholder = "另建原因，例如不同客户订单";
        reason.maxLength = 300;
        const confirmNew = document.createElement("button");
        confirmNew.textContent = "确认另建";
        confirmNew.onclick = async () => {
          if (!reason.value.trim()) { reason.focus(); return; }
          confirmNew.disabled = true;
          try {
            const next = await api("/chat", {
              method: "POST", headers: {"Content-Type":"application/json"},
              body: JSON.stringify({...requestBody, repeat_of: match.repeat_of,
                                    repeat_reason: reason.value.trim()})
            });
            const msg = addMsg("agent", next.reply, statusTag(next.status));
            if (next.ticket_id) approvalCard(next.ticket_id, next);
            if (next.status !== "duplicate") receiptButton(msg.querySelector(".meta"), requestId);
            await refreshDashboard();
          } catch (err) {
            addMsg("agent", err.message, statusTag("review"));
            receiptButton(meta, requestId);
          }
        };
        meta.append(reason, confirmNew);
      }
    }
    if (data.ticket_id || data.results?.some(r => r.order_no) ||
        ["review", "processing"].includes(data.status)) {
      receiptButton(meta, requestId);
    } else {
      if (key) sessionStorage.removeItem(key);
      else recentRequests.delete(encoded.toString());
    }
    if (data.status === "need_approval" && data.ticket_id) {
      approvalCard(data.ticket_id, data);
    }
  } catch (error) {
    bubble.textContent = `请求失败：${error.message}`;
    meta.innerHTML = statusTag("review");
    receiptButton(meta, requestId);
  } finally {
    sendBtn.disabled = false;
    chat.setAttribute("aria-busy", "false");
    input.focus();
    scrollChat();
    await refreshDashboard();
  }
}

async function loadHealth() {
  try {
    const data = await api("/health");
    $("model-badge").textContent =
      `多 Agent ${data.agent_count} · 知识库 ${data.knowledge_documents} 篇 · ` +
      `模型：${data.model} · 商品 ${data.sku_count} 种`;
    $("connection-dot").classList.add("online");
  } catch {
    $("model-badge").textContent = "服务未连接";
    $("connection-dot").classList.remove("online");
  }
}

async function loadAuth() {
  try {
    currentUser = await api("/auth/me");
    const badge = $("role-badge");
    const roleLabel = currentUser.role_display_name || "员工";
    $("user-label").textContent = currentUser.nickname
      ? `${currentUser.nickname} · ${roleLabel}`
      : roleLabel;
    const fallback = $("user-avatar-fallback");
    fallback.textContent = (currentUser.display_name || roleLabel).slice(0, 1);
    const avatar = $("user-avatar");
    if (currentUser.avatar_url) {
      avatar.src = currentUser.avatar_url;
      avatar.onload = () => {
        avatar.hidden = false;
        fallback.hidden = true;
      };
      avatar.onerror = () => {
        avatar.hidden = true;
        fallback.hidden = false;
      };
    } else {
      avatar.hidden = true;
      fallback.hidden = false;
    }
    badge.classList.toggle("supervisor", Boolean(currentUser.can_approve));
    window.dispatchEvent(new CustomEvent("auth:ready", {detail: currentUser}));
    return true;
  } catch (error) {
    if (!String(error.message).includes("登录已失效")) {
      $("user-label").textContent = "身份获取失败";
      $("user-avatar").hidden = true;
      $("user-avatar-fallback").hidden = true;
    }
    return false;
  }
}

async function loadHistory() {
  const sid = $("session").value.trim() || "default";
  const requestId = ++historyRequest;
  chat.replaceChildren();
  try {
    const data = await api(`/history?session_id=${encodeURIComponent(sid)}`);
    if (requestId !== historyRequest) return;
    if (!data.history || !data.history.length) {
      addMsg(
        "agent",
        "你好，我是货物管理 Agent。可以让我查库存、入库、出库、调拨、盘点，或扫描临期与低库存风险。\n\n超过操作权限的请求会自动生成审批工单，不会直接改动库存。",
        ""
      );
    } else {
      data.history.forEach((item) => {
        addMsg("user", item.user);
        addMsg("agent", item.agent);
      });
    }
    if (data.pending_ticket) {
      approvalCard(data.pending_ticket, data.pending_ticket_detail);
    }
    scrollChat();
  } catch (error) {
    if (requestId !== historyRequest) return;
    addMsg("agent", `会话加载失败：${error.message}`, statusTag("error"));
  }
}

let sessionTimer = null;
$("session").addEventListener("input", () => {
  clearTimeout(sessionTimer);
  sessionTimer = setTimeout(loadHistory, 350);
});
$("new-session").onclick = () => {
  const existing = $("session").value.trim();
  const stamp = new Date().toISOString().slice(11, 19).replaceAll(":", "");
  $("session").value = existing ? `${existing}-${stamp}` : `web-${stamp}`;
  loadHistory();
};
$("refresh").onclick = () => refreshDashboard(true);
window.addEventListener("approvals:changed", () => refreshDashboard(false));
$("logout").onclick = async () => {
  $("logout").disabled = true;
  try {
    await fetch("/auth/logout", {method: "POST"});
  } finally {
    window.location.replace("/login");
  }
};
$("stock-filter").addEventListener("input", () => {
  if (dashboardData) renderInventory(dashboardData.rows);
});
document.querySelectorAll("[data-fill]").forEach((button) => {
  button.onclick = () => {
    input.value = button.dataset.fill;
    input.focus();
  };
});
sendBtn.onclick = send;
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.isComposing) send();
});

async function initialize() {
  loadHealth();
  const authenticated = await loadAuth();
  if (!authenticated) return;
  await loadApprovers();
  await loadHistory();
  await refreshDashboard(true);
  setInterval(() => refreshDashboard(false), 30000);
}

initialize();

function prepareScenario(rows) {
  $("scenario-panel").hidden = false;
  const src = $("scenario-src"), dst = $("scenario-dst"), form = $("scenario-form");
  const old = src.value, target = dst.value;
  $("report-day").max = dashboardData.as_of;
  if (!$("report-day").value) $("report-day").value = dashboardData.as_of;
  const choices = new Map(rows.map(row => [row.sku + "/" + row.warehouse, row]));
  src.replaceChildren(...Array.from(choices, ([key, r]) =>
    new Option(r.name + " · " + r.warehouse_name + "（" + r.unit + "）", key)));
  if (choices.has(old)) src.value = old;
  dst.replaceChildren(new Option("不测算调拨", ""),
    ...currentUser.warehouses.map(w => new Option(w, w)));
  dst.value = target;
  const fields = {sales:"近30天销售量", average:"30天日均库存", lead:"交付天数",
    transit:"在途量", safety:"安全库存", gap:"调入仓缺口", capacity:"到期前调入仓可消耗量"};
  const output = $("scenario-output"), draft = $("scenario-draft");
  if (!$("scenario-fields").children.length) {
    for (const [name, title] of Object.entries(fields)) {
      const label = document.createElement("label"), field = document.createElement("input");
      field.type = "number"; field.min = "0"; field.name = name;
      field.step = name === "average" ? "any" : "1";
      field.className = "stock-search";
      label.append(title, field);
      $("scenario-fields").append(label);
    }
  }
  form.oninput = () => { draft.hidden = true; output.textContent = ""; };
  form.onsubmit = async event => {
    event.preventDefault();
    const row = choices.get(src.value);
    if (!row) return;
    const body = {warehouse:row.warehouse, sku:row.sku, target:dst.value || null};
    for (const [k,v] of new FormData(form)) if (v !== "") body[k] = k === "day" ? v : Number(v);
    draft.hidden = true;
    try {
      const r = await api("/planning/scenario", {method:"POST",
        headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
      const show = v => v ?? "数据不足";
      output.textContent = [
        "测算时间 " + new Date().toLocaleTimeString(),
        "可用 " + r.available + "，排除 " + r.excluded + "（" + row.unit + "）",
        "建议补货 " + show(r.replenish), "30天周转次数 " + show(r.turnover),
        "滞销候选 " + (r.slow == null ? "数据不足" : r.slow ? "是" : "否"),
        "按近30天日均销售量估算到期剩余 " + show(r.loss),
        ...r.batches.map(b => b.batch + " 预计剩余 " + b.remaining),
        "可调拨 " + show(r.transfer)
      ].join("\n");
      if (r.report) {
        const x = r.report;
        output.textContent += "\n" + (x.unavailable ||
          x.day + " 日报（截至查询时）\n期初 " + x.opening + "，入库 " + x.inbound +
          "，出库 " + x.outbound + "，调入 " + x.received + "，调出 " + x.sent +
          "，盘点差额 " + x.adjustment + "，期末 " + x.closing);
      }
      draft.hidden = !r.transfer || r.excluded > 0;
      draft.onclick = () => {
        input.value = "预览从" + body.warehouse.slice(-1) + "仓调拨" + r.transfer +
          row.unit + row.sku + "到" + body.target.slice(-1) + "仓";
        input.focus();
      };
    } catch (error) { output.textContent = error.message; }
  };
}
