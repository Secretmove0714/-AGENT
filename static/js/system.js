const $ = (id) => document.getElementById(id);
let overview = null;

async function api(path) {
  const response = await fetch(path, {headers: {"Accept": "application/json"}});
  if (response.status === 401) {
    window.location.replace("/login");
    throw new Error("登录已失效");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.reply || `请求失败（${response.status}）`);
  return data;
}

function showError(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
}

function el(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== "") node.textContent = text;
  return node;
}

function stat(label, value) {
  const node = el("article", "stat");
  node.append(el("div", "stat-label", label), el("div", "stat-value", value));
  return node;
}

function tag(text, tone = "") {
  return el("span", `tag ${tone}`.trim(), text);
}

function renderSummary() {
  const summary = overview.summary;
  $("summary").replaceChildren(
    stat("Agent 角色", summary.agents),
    stat("受控工具", summary.tools),
    stat("库存 SKU", summary.sku_count),
    stat("知识文档", summary.knowledge_documents),
    stat("知识分块", summary.knowledge_chunks),
    stat("注册账号", summary.registered_users),
    stat("仓库数量", summary.warehouses.length)
  );
}

function renderArchitecture() {
  const root = $("architecture");
  root.replaceChildren();
  overview.layers.forEach((layer, index) => {
    const card = el("article", "layer");
    card.append(
      el("div", "layer-index", String(index + 1).padStart(2, "0")),
      el("h4", "", layer.title),
      el("div", "layer-sub", layer.subtitle)
    );
    const list = el("ul");
    layer.items.forEach((item) => list.append(el("li", "", item)));
    card.append(list);
    root.append(card);
  });
}

function renderAgents() {
  const root = $("agents");
  root.replaceChildren();
  $("agent-count").textContent = `${overview.agents.length} 个角色`;
  overview.agents.forEach((agent) => {
    const card = el("article", "card");
    const top = el("div", "card-top");
    top.append(el("h4", "", agent.name));
    top.append(tag(
      agent.can_write ? "唯一写入" : agent.can_approve ? "可审批" : "受控",
      agent.can_write ? "orange" : agent.can_approve ? "green" : ""
    ));
    card.append(top, el("p", "", agent.role));
    const tags = el("div", "tag-row");
    tags.append(tag(agent.can_write ? "可写库存" : "不可写库存"));
    tags.append(tag(agent.can_approve ? "可审批" : "不可审批"));
    card.append(tags);
    if (agent.allowed_tools.length) {
      card.append(el("div", "example", `工具：${agent.allowed_tools.join(" · ")}`));
    }
    root.append(card);
  });
}

function renderSkills() {
  const root = $("skills");
  root.replaceChildren();
  overview.skills.forEach((skill) => {
    const card = el("article", "card");
    card.append(el("h4", "", skill.name), el("p", "", skill.description));
    card.append(el("div", "example", `示例：${skill.examples.join(" / ")}`));
    root.append(card);
  });
}

function renderBoundaries() {
  const root = $("boundaries");
  root.replaceChildren();
  overview.boundaries.forEach((group) => {
    const card = el("article", `boundary ${group.tone}`);
    card.append(el("h4", "", group.title));
    const list = el("ul");
    group.items.forEach((item) => list.append(el("li", "", item)));
    card.append(list);
    root.append(card);
  });
}

function renderRoles() {
  const body = $("role-body");
  body.replaceChildren();
  overview.role_limits.forEach((role) => {
    const tr = el("tr");
    tr.append(
      el("td", "", role.display_name),
      el("td", "", Number(role.qty).toLocaleString("zh-CN")),
      el("td", "", `￥${Number(role.value).toLocaleString("zh-CN")}`),
      el("td", "", role.can_approve ? "允许" : "不允许")
    );
    body.append(tr);
  });
}

function runtimeItem(label, value) {
  const item = el("div", "runtime-item");
  item.append(el("div", "runtime-label", label), el("div", "runtime-value", String(value)));
  return item;
}

function renderRuntime() {
  const runtime = overview.runtime;
  $("runtime").replaceChildren(
    runtimeItem("幂等窗口", `${runtime.idempotency_seconds} 秒`),
    runtimeItem("临期预警", `${runtime.expiry_warn_days} 天`),
    runtimeItem("紧急效期", `${runtime.expiry_urgent_days} 天`),
    runtimeItem("会话上限", `${runtime.session_max_entries} 个`),
    runtimeItem("审计文件", runtime.audit_path),
    runtimeItem("知识目录", runtime.knowledge_path)
  );
}

function toolType(name) {
  if (["query_stock", "stock_alert", "search_knowledge"].includes(name)) return ["只读", "green"];
  return ["受控写入", "orange"];
}

function renderTools() {
  const body = $("tools-body");
  body.replaceChildren();
  $("tool-count").textContent = `${overview.tools.length} 个工具`;
  overview.tools.forEach((tool) => {
    const tr = el("tr");
    tr.append(el("td", "tool-name", tool.name));
    const [typeLabel, tone] = toolType(tool.name);
    const typeCell = el("td");
    typeCell.append(tag(typeLabel, tone));
    tr.append(typeCell);
    tr.append(el("td", "", tool.description));
    tr.append(el("td", "", tool.required.length ? tool.required.join(", ") : "无"));
    body.append(tr);
  });
}

function renderKnowledge() {
  const summary = overview.summary;
  $("knowledge-status").textContent = summary.knowledge_chunks
    ? `${summary.knowledge_documents} 篇 / ${summary.knowledge_chunks} 块`
    : "未加载";
  const list = $("knowledge-sources");
  list.replaceChildren();
  overview.knowledge_sources.forEach((source) => {
    list.append(el("li", "", source));
  });
}

function renderAll() {
  renderSummary();
  renderArchitecture();
  renderAgents();
  renderSkills();
  renderBoundaries();
  renderRoles();
  renderRuntime();
  renderTools();
  renderKnowledge();
  $("footer-note").textContent =
    `${overview.project.name} · ${overview.project.architecture} · 模型：${overview.summary.model}`;
}

async function loadIdentity() {
  const user = await api("/auth/me");
  $("user-name").textContent = user.display_name;
  $("role-tag").textContent = user.role_display_name;
  $("role-tag").classList.toggle("supervisor", Boolean(user.can_approve));
  $("avatar-fallback").textContent = (user.display_name || "员").slice(0, 1);
  if (user.avatar_url) {
    const avatar = $("user-avatar");
    avatar.src = user.avatar_url;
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
    overview = await api("/system/overview");
    overview.knowledge_sources = overview.knowledge_sources || [];
    renderAll();
  } catch (error) {
    showError(error.message || "系统信息加载失败");
  }
});
