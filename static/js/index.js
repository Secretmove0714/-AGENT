const $ = (id) => document.getElementById(id);
const chat = $("chat");
const input = $("input");
const sendBtn = $("send");
let dashboardData = null;
let historyRequest = 0;
let currentUser = null;
const MAX_INVENTORY_ROWS = 120;

const STATUS_NAMES = {
  ok: "已执行",
  clarify: "需补充",
  need_approval: "待审批",
  blocked: "已阻断",
  replayed: "幂等跳过",
  processing: "处理中",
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
    value.textContent = item.days_to_expire < 0 ? "已过期" : `剩 ${item.days_to_expire} 天`;
  } else {
    meta.textContent = `${item.warehouse_name} · 安全线 ${formatNumber(item.safety)}`;
    value.textContent = `缺 ${formatNumber(item.gap)}`;
  }
  info.append(title, meta);
  top.append(info, value);
  row.appendChild(top);
  return row;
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

  const actions = document.createElement("div");
  actions.className = "ticket-actions";
  const approve = document.createElement("button");
  approve.className = "btn-approve";
  approve.textContent = "通过并执行";
  approve.disabled = !currentUser?.can_approve;
  approve.onclick = () => actTicket("/approve", ticket.ticket_id, row);
  const reject = document.createElement("button");
  reject.className = "btn-reject";
  reject.textContent = "驳回";
  reject.disabled = !currentUser?.can_approve;
  reject.onclick = () => actTicket("/reject", ticket.ticket_id, row);
  actions.append(approve, reject);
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

function renderDashboard() {
  if (!dashboardData) return;
  const { summary, low_stock: lowStock, expiring, tickets, rows, as_of: asOf } = dashboardData;
  $("stat-total").textContent = formatNumber(summary.total_qty);
  $("stat-sku").textContent = `${formatNumber(summary.sku_count)} / ${formatNumber(summary.category_count)}`;
  $("stat-risk").textContent = formatNumber(summary.expiring_count + summary.low_stock_count);
  $("stat-tickets").textContent = formatNumber(summary.pending_ticket_count);
  $("as-of").textContent = `数据日期 ${asOf} · 自动同步`;
  $("low-count").textContent = lowStock.length;
  $("expiry-count").textContent = expiring.length;
  $("ticket-count").textContent = tickets.length;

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
  const groups = groupedInventory(rows).filter((item) => {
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

function approvalCard(ticketId) {
  const existing = [...chat.querySelectorAll("[data-ticket]")]
    .some((node) => node.dataset.ticket === ticketId);
  if (existing) return;
  const card = document.createElement("div");
  card.className = "approval-card";
  card.dataset.ticket = ticketId;
  const text = document.createElement("div");
  text.textContent = currentUser?.can_approve
    ? `工单 ${ticketId} 正在等待审批，可在对话或右侧工作台处理。`
    : `工单 ${ticketId} 正在等待主管审批。`;
  const actions = document.createElement("div");
  actions.className = "actions";
  const approve = document.createElement("button");
  approve.className = "btn-approve";
  approve.textContent = "通过并执行";
  approve.disabled = !currentUser?.can_approve;
  approve.onclick = () => actTicket("/approve", ticketId, card);
  const reject = document.createElement("button");
  reject.className = "btn-reject";
  reject.textContent = "驳回";
  reject.disabled = !currentUser?.can_approve;
  reject.onclick = () => actTicket("/reject", ticketId, card);
  actions.append(approve, reject);
  card.append(text, actions);
  chat.appendChild(card);
  scrollChat();
}

async function actTicket(url, ticketId, card) {
  const buttons = card.querySelectorAll("button");
  buttons.forEach((button) => { button.disabled = true; });
  const body = {ticket_id: ticketId};
  try {
    const data = await api(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
    card.remove();
    addMsg("agent", data.reply || "工单已处理",
      statusTag(data.status, data.path, data.agents));
    if (data.status === "need_approval" && data.ticket_id) approvalCard(data.ticket_id);
  } catch (error) {
    addMsg("agent", `工单处理失败：${error.message}`, statusTag("error"));
    buttons.forEach((button) => { button.disabled = false; });
  } finally {
    await refreshDashboard();
  }
}

async function send() {
  const text = input.value.trim();
  if (!text || sendBtn.disabled) return;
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
    const data = await api("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        session_id: $("session").value.trim() || "default"
      })
    });
    bubble.textContent = data.reply || "操作已完成";
    meta.innerHTML = statusTag(data.status, data.path, data.agents);
    if (data.status === "need_approval" && data.ticket_id) approvalCard(data.ticket_id);
  } catch (error) {
    bubble.textContent = `请求失败：${error.message}`;
    meta.innerHTML = statusTag("error");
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
    if (data.pending_ticket) approvalCard(data.pending_ticket);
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
  await loadHistory();
  await refreshDashboard(true);
  setInterval(() => refreshDashboard(false), 30000);
}

initialize();
